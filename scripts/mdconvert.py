#!/usr/bin/env python3
"""Convert doc-builder generated MDX pages into static HTML contexts.

Retains upstream Markdown/MDX and autodoc-generated content while replacing the
SvelteKit component renderer with a deterministic Python/Pygments renderer.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
import textwrap
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit, unquote

import markdown
from bs4 import BeautifulSoup, NavigableString, Tag
import yaml
from pygments import highlight as pygments_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, TextLexer
from pygments.util import ClassNotFound

# ---------------------------------------------------------------------------
# Constants

HTML_TAGS = {
    "a","abbr","address","area","article","aside","audio","b","base","bdi","bdo",
    "blockquote","body","br","button","canvas","caption","cite","code","col","colgroup",
    "data","datalist","dd","del","details","dfn","dialog","div","dl","dt","em","embed",
    "fieldset","figcaption","figure","footer","form","h1","h2","h3","h4","h5","h6",
    "head","header","hgroup","hr","html","i","iframe","img","input","ins","kbd","label",
    "legend","li","link","main","map","mark","menu","meta","meter","nav","noscript",
    "object","ol","optgroup","option","output","p","picture","pre","progress","q","rp",
    "rt","ruby","s","samp","script","search","section","select","slot","small","source",
    "span","strong","style","sub","summary","sup","table","tbody","td","template",
    "textarea","tfoot","th","thead","time","title","tr","track","u","ul","var","video",
    "wbr","svg","path","rect","circle","line","polyline","polygon","g","defs","use",
    "symbol","text","tspan","lineargradient","stop","clippath","mask","filter","feblend",
    "feoffset","fegaussianblur","foreignobject","center","font","nobr",
}

FENCE_RE = re.compile(r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})([^\n]*)\r?\n(.*?)^[ \t]*\1[ \t]*$")
INLINE_CODE_RE = re.compile(r"(`+)([^`\n]|[^`\n].*?[^`\n])\1")
SCRIPT_RE = re.compile(r"(?is)<script\b.*?</script>")
SVELTE_HEAD_RE = re.compile(r"(?is)<svelte:head>.*?</svelte:head>")
HEADING_LINE_RE = re.compile(r"^( {0,3})(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$", re.M)

COMPONENT_NAMES = {
    "Docstring","ExampleCodeBlock","Tip","Added","Changed","Deprecated","hfoptions",
    "hfoption","frameworkcontent","pt","tf","jax","inferencesnippet","python","js","curl",
    "Youtube","PipelineTag","DocNotebookDropdown","CopyLLMTxtMenu","EditOnGithub",
    "InferenceSnippet","InferenceApi","AgentPrompt","Question","Markdown","CodeBlock",
    "CodeBlockFw","Heading","MermaidChart","CourseFloatingBanner","TokenizersLanguageContent",
    "FrameworkContent","HfOptions","HfOption","FrameworkSwitchCourse","PipelineIcon",
}

MD_EXTENSIONS = [
    "markdown.extensions.extra",
    "markdown.extensions.admonition",
    "markdown.extensions.attr_list",
    "markdown.extensions.sane_lists",
    "markdown.extensions.smarty",
    "pymdownx.superfences",
    "pymdownx.highlight",
    "pymdownx.inlinehilite",
    "pymdownx.details",
    "pymdownx.tasklist",
    "pymdownx.tilde",
    "pymdownx.caret",
    "pymdownx.mark",
    "pymdownx.emoji",
]
MD_CONFIG = {
    "pymdownx.highlight": {
        "css_class": "highlight", "guess_lang": False, "linenums": False,
        "use_pygments": True, "pygments_lang_class": True,
    },
    "pymdownx.tasklist": {"custom_checkbox": True},
    "pymdownx.smarty": {},
}


_MARKDOWN_SINGLETON = None


def _new_markdown():
    global _MARKDOWN_SINGLETON
    if _MARKDOWN_SINGLETON is None:
        _MARKDOWN_SINGLETON = markdown.Markdown(
            extensions=MD_EXTENSIONS,
            extension_configs={
                **MD_CONFIG,
                "pymdownx.superfences": {"preserve_tabs": True, "custom_fences": []},
            },
            output_format="html5",
        )
    return _MARKDOWN_SINGLETON


def esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def slugify(text: str) -> str:
    # Mirrors doc-builder kit Heading logic: lowercase, whitespace => '-',
    # keep unicode letters/numbers and hyphens only.
    text = text.strip().lower()
    out = []
    for ch in text:
        if ch.isspace():
            out.append("-")
        elif ch == "-":
            out.append(ch)
        else:
            cat = unicodedata.category(ch)
            if cat[0] in ("L", "N"):
                out.append(ch)
    s = "".join(out)
    return s or "section"


def plain_text(html_text: str) -> str:
    return BeautifulSoup(html_text or "", "html.parser").get_text(" ", strip=True)


def protect_fences(text: str, tok) -> str:
    """Replace fenced code blocks with tokens using indentation-aware matching."""
    lines = text.splitlines(keepends=True)
    spans = []
    i = 0
    pos = 0
    while i < len(lines):
        line = lines[i]
        ln = line.rstrip("\r\n")
        m = re.match(r"^( {0,3})(`{3,}|~{3,})(.*)$", ln)
        if not m:
            pos += len(line)
            i += 1
            continue
        indent = len(m.group(1)); marker = m.group(2)
        start = pos
        j = i + 1
        p = pos + len(line)
        closed = False
        while j < len(lines):
            nxt = lines[j]
            nln = nxt.rstrip("\r\n")
            m2 = re.match(r"^([ \t]*)(`{3,}|~{3,})[ \t]*$", nln)
            if m2 and m2.group(2)[0] == marker[0] and len(m2.group(2)) >= len(marker) and len(m2.group(1)) <= indent + 3:
                p += len(nxt)
                spans.append((start, p))
                i = j + 1
                pos = p
                closed = True
                break
            p += len(nxt)
            j += 1
        if not closed:
            pos += len(line)
            i += 1
    if not spans:
        return text
    out = []
    last = 0
    for a, b in spans:
        out.append(text[last:a])
        out.append(tok(text[a:b]))
        last = b
    out.append(text[last:])
    return "".join(out)


def parse_balanced(text: str, start: int) -> tuple[str, int] | None:
    """Return substring inside balanced {...} starting at text[start]=='{' and pos after closing."""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0; in_str = False; quote = ""; esc_next = False
    i = start
    while i < len(text):
        c = text[i]
        if in_str:
            if esc_next:
                esc_next = False
            elif c == "\\":
                esc_next = True
            elif c == quote:
                in_str = False
        else:
            if c in ('"', "'", "`"):
                in_str = True; quote = c
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start + 1:i], i + 1
        i += 1
    return None


def attr_js(attrs: str, key: str, default=None):
    m = re.search(rf"\b{re.escape(key)}\s*=", attrs)
    if not m:
        return default
    i = m.end()
    while i < len(attrs) and attrs[i].isspace():
        i += 1
    if i >= len(attrs):
        return default
    if attrs[i] == "{":
        r = parse_balanced(attrs, i)
        if not r:
            return default
        raw = r[0].strip()
        try:
            return json.loads(raw)
        except Exception:
            if raw in ("true", "false"):
                return raw == "true"
            return raw.strip('"')
    if attrs[i] in ('"', "'"):
        q = attrs[i]; j = i + 1
        while j < len(attrs):
            if attrs[j] == q and attrs[j - 1] != "\\":
                break
            j += 1
        return attrs[i + 1:j]
    return default


@dataclass
class PageContext:
    route: str                # e.g. /docs/transformers/main/en/quicktour (no base)
    base: str = ""            # site base prefix, e.g. '' or '/huggingface-docs'
    package: str = ""
    version: str = ""
    language: str = "en"
    route_set: set[str] | None = None
    redirects: dict = field(default_factory=dict)
    redirects_en: dict = field(default_factory=dict)
    asset_exists: Any = None
    variant: str = "faithful"
    headings: list[dict] = field(default_factory=list)
    symbols: list[dict] = field(default_factory=list)
    counters: dict = field(default_factory=dict)
    placeholders: dict = field(default_factory=dict)
    protected: dict = field(default_factory=dict)
    anchors: dict = field(default_factory=dict)
    has_mermaid: bool = False
    has_math: bool = False

    def token(self, kind: str) -> str:
        n = self.counters.get(kind, 0)
        self.counters[kind] = n + 1
        return f"NIFT{kind}{n:06d}Z"


def strip_autodoc_wrappers(text: str) -> str:
    """Remove doc-builder's autodoc <div class="docstring border-l-2 ..."> wrappers.

    They exist only for the Svelte component layout; leaving them as raw HTML
    blocks would prevent Markdown inside them (object descriptions/examples)
    from being parsed.
    """
    open_re = re.compile(r'<div class="docstring border-l-2[^"]*">')
    tag_re = re.compile(r'<div\b|</div>', re.I)
    out = []
    pos = 0
    while True:
        m = open_re.search(text, pos)
        if not m:
            out.append(text[pos:]); break
        out.append(text[pos:m.start()])
        # find matching closing </div> counting nested divs
        depth = 1
        end = None
        for t in tag_re.finditer(text, m.end()):
            if t.group(0).lower() == "</div>":
                depth -= 1
                if depth == 0:
                    end = t; break
            else:
                depth += 1
        if end is None:
            out.append(text[m.start():]); break
        out.append("\n\n" + text[m.end():end.start()] + "\n\n")
        pos = end.end()
    return "".join(out)



def balance_unclosed_hfoptions(text: str) -> str:
    """Close doc-builder hfoptions/hfoption tabs left unclosed before headings.

    A handful of upstream pages omit closing tags (or close them late); browsers
    and Svelte recover differently. Closing at the next Markdown heading keeps
    the tab component scoped to its intended section rather than swallowing the
    remainder of the page.
    """
    if (len(re.findall(r"<hfoptions\b", text)) == text.count("</hfoptions>")
            and len(re.findall(r"<hfoption\b", text)) == text.count("</hfoption>")):
        return text
    lines = text.splitlines(keepends=True)
    out = []
    fence = None
    open_opts = 0
    open_opt = 0
    for line in lines:
        s = line.lstrip()
        fm = re.match(r"^(`{3,}|~{3,})", s)
        if fm and (fence is None or s.startswith(fence)):
            if fence is None:
                fence = fm.group(1)
            elif s.startswith(fence):
                fence = None
            out.append(line)
            continue
        if fence is None:
            if re.match(r"^#{1,6}\s", s):
                if open_opt:
                    out.append("</hfoption>\n" * open_opt)
                    open_opt = 0
                if open_opts:
                    out.append("</hfoptions>\n" * open_opts)
                    open_opts = 0
            open_opts = max(0, open_opts + len(re.findall(r"<hfoptions\b", line)) - len(re.findall(r"</hfoptions>", line)))
            open_opt = max(0, open_opt + len(re.findall(r"<hfoption\b", line)) - len(re.findall(r"</hfoption>", line)))
        out.append(line)
    if open_opt:
        out.append("</hfoption>\n" * open_opt)
    if open_opts:
        out.append("</hfoptions>\n" * open_opts)
    return "".join(out)


def balance_unclosed_divs(text: str) -> str:
    """Auto-close unbalanced top-level div blocks before Markdown headings.

    A few upstream pages contain a raw HTML block with an unclosed outer div
    (browsers auto-close it). Left untouched, Markdown would treat the rest of
    the page as raw HTML. Only trigger when a div stack is open at a blank line
    followed by a Markdown heading.
    """
    lines = text.splitlines(keepends=True)
    out = []
    depth = 0
    for i, line in enumerate(lines):
        sline = line.strip()
        if sline.startswith("<div") or sline.startswith("<DIV"):
            depth += len(re.findall(r"<div\b", line, re.I))
            depth -= len(re.findall(r"</div>", line, re.I))
            out.append(line)
            continue
        if sline == "" and depth > 0:
            # inspect next non-empty line
            j = i + 1
            while j < len(lines) and lines[j].strip() == "":
                j += 1
            if j < len(lines) and re.match(r"^#{1,6}\s", lines[j].lstrip()):
                out.append("</div>" * depth + line)
                depth = 0
                continue
            out.append(line)
            continue
        if depth > 0:
            depth += len(re.findall(r"<div\b", line, re.I))
            depth -= len(re.findall(r"</div>", line, re.I))
            if depth < 0:
                depth = 0
        out.append(line)
    return "".join(out)



def sanitize_div_tags(html_text: str) -> str:
    """Remove stray unmatched closing div tags and close any left-open divs."""
    out = []
    last = 0
    depth = 0
    for m in re.finditer(r"<div\b[^>]*>|</div\s*>", html_text, re.I):
        out.append(html_text[last:m.start()])
        tok = m.group(0)
        if tok.startswith("</"):
            if depth > 0:
                depth -= 1
                out.append(tok)
        else:
            depth += 1
            out.append(tok)
        last = m.end()
    out.append(html_text[last:])
    if depth > 0:
        out.append("</div>" * depth)
    return "".join(out)


class Converter:
    def __init__(self, ctx: PageContext, md=None):
        self.ctx = ctx
        self._placeholder_html: dict[str, str] = {}
        self._placeholder_block: dict[str, bool] = {}
        self._anchor_map: dict[str, str] = {}
        self._proto_map: dict[str, str] = {}
        self.symbols: list[dict] = []
        self._md = md if md is not None else _new_markdown()

    # ------------------------------------------------------------- protection
    def protect(self, text: str) -> str:
        """Hide code fences, inline code, script/head and math from the component scanner."""
        store = self._proto_map

        def tok(val: str) -> str:
            key = self.ctx.token("PROTO")
            store[key] = val
            return key

        text = SCRIPT_RE.sub(lambda m: tok(m.group(0)), text)
        text = SVELTE_HEAD_RE.sub(lambda m: tok(m.group(0)), text)
        # fenced code
        text = protect_fences(text, tok)
        # math (display then inline) before inline code? keep inline code first is fine,
        # but math may contain backticks; apply math before inline code.
        def math_html(tex, display):
            self.ctx.has_math = True
            key = self.ctx.token("MATH")
            cls = "math-display" if display else "math-inline"
            wrap = "div" if display else "span"
            store[key] = f'<{wrap} class="{cls}" data-tex="{esc(tex)}">{esc(tex)}</{wrap}>'
            return f" {key} "
        def math_tok(m, display):
            return math_html(m.group(1).strip(), display)
        text = re.sub(r"\n\$\$([\s\S]+?)\$\$", lambda m: math_tok(m, True), text)
        text = re.sub(r"\\\[([\s\S]+?)\\\]", lambda m: math_tok(m, True), text)
        text = re.sub(r"\\\(([\s\S]+?)\\\)", lambda m: math_tok(m, False), text)
        def inline_dollar(m):
            return m.group(1) + math_html(m.group(3).strip(), False) + m.group(5)
        text = re.sub(r"(\s)(\$)([^$\n`<>]+?)(\$)(\s)", inline_dollar, text)
        # inline code
        text = INLINE_CODE_RE.sub(lambda m: tok(m.group(0)), text)
        return text

    def restore_proto(self, text: str) -> str:
        # restore inline code before markdown; fenced code is rendered to HTML
        # now (Pygments/special fences) and substituted after markdown; math
        # placeholders stay as tokens and are substituted after markdown.
        for key, val in self._proto_map.items():
            if val.startswith('<div class="math-display"') or val.startswith('<span class="math-inline"'):
                continue
            fm = FENCE_RE.match(val)
            if fm:
                marker, info, code = fm.group(1), fm.group(2), fm.group(3)
                html_fence = self.render_fence(info, code)
                pkey = self.component_html("Fence", html_fence, True)
                text = text.replace(key, pkey)
            else:
                text = text.replace(key, val)
        return text

    def render_fence(self, info: str, code: str) -> str:
        info = (info or "").strip()
        lang = info.split()[0] if info else ""
        lang = lang.strip("`~")
        if lang.lower() == "mermaid":
            self.ctx.has_mermaid = True
            return f'<div class="mermaid-diagram"><pre class="mermaid">{html.escape(code)}</pre></div>'
        split = re.search(r"===\s*(PT-TF|STRINGAPI-READINSTRUCTION)-SPLIT\s*===", code)
        if split:
            kind = split.group(1)
            parts = re.split(r"\s*===\s*(?:PT-TF|STRINGAPI-READINSTRUCTION)-SPLIT\s*===\s*", code)
            if len(parts) >= 2:
                g1 = parts[0]; g2 = parts[1]
                if kind == "PT-TF":
                    names = [("pt", "PyTorch"), ("tf", "TensorFlow")]
                else:
                    names = [("stringapi", "String API"), ("readinstruction", "ReadInstruction")]
                blocks = []
                for i, (gid, label) in enumerate(names):
                    hidden = " hidden" if i else ""
                    blocks.append(f'<div class="split-code" data-split="{gid}"{hidden}><p class="split-label">{label}</p>{self.render_plain_code(lang, g1 if i == 0 else g2)}</div>')
                return '<div class="split-code-group">' + "".join(blocks) + '</div>'
        # doc-builder doctest behaviour: interactive prompts are kept, outputs removed
        if re.search(r"^(>>> |\.\.\. )", code, re.M):
            lines = []
            for line in code.split("\n"):
                if re.match(r"^(>>> |\.\.\. )", line):
                    lines.append(re.sub(r"^(>>> |\.\.\. )", "", line))
                elif line == "":
                    lines.append("")
            code = "\n".join(lines)
        return self.render_plain_code(lang, code)

    def render_plain_code(self, lang: str, code: str) -> str:
        try:
            lexer = get_lexer_by_name(lang) if lang else TextLexer()
        except ClassNotFound:
            try:
                lexer = get_lexer_by_name("text")
            except Exception:
                lexer = TextLexer()
        fmt = HtmlFormatter(nowrap=True, cssclass="")
        try:
            body = pygments_highlight(code, lexer, fmt)
        except Exception:
            body = html.escape(code)
        cls = f" language-{html.escape(lang)}" if lang else ""
        label = f'<span class="code-lang">{html.escape(lang)}</span>' if lang else '<span class="code-lang"></span>'
        return f'<div class="code-block{cls}"><div class="code-bar">{label}<button class="copy-code" type="button" data-copy-code>Copy</button></div><pre><code class="language-{html.escape(lang)}">{body}</code></pre></div>'

    def restore_all(self, html_text: str) -> str:
        placeholders = self._placeholder_html
        protos = self._proto_map
        if not placeholders and not protos:
            return html_text
        mapping = {}
        mapping.update(protos)
        mapping.update(placeholders)
        if placeholders:
            # Placeholders alone in a paragraph are block components; unwrap them.
            cpat = re.compile(r"<p>\s*(" + "|".join(re.escape(k) for k in placeholders) + r")\s*</p>") if len(placeholders) <= 512 else None
            if cpat is not None:
                html_text = cpat.sub(lambda m: m.group(1), html_text)
        pat = re.compile(r"NIFT(?:CMP|PROTO|MATH)\d{6}Z")
        for _ in range(3):
            new_text = pat.sub(lambda m: mapping.get(m.group(0), m.group(0)), html_text)
            if new_text == html_text:
                return html_text
            html_text = new_text
        return html_text

    # ------------------------------------------------------------- components
    def component_html(self, kind: str, html_text: str, block: bool = True) -> str:
        key = self.ctx.token("CMP")
        self._placeholder_html[key] = html_text
        self._placeholder_block[key] = block
        return key

    def render_fragment(self, md_text: str, *, collect_headings: bool = False) -> str:
        """Render a component's inner Markdown using shared parser and context."""
        md_text = textwrap.dedent(md_text)
        for key, val in self._proto_map.items():
            md_text = md_text.replace(key, val)
        sub = Converter(self.ctx, md=self._md)
        return sub.convert_body(md_text, fragment=True, collect_headings=collect_headings)

    def parse_components(self, text: str) -> str:
        """Replace recognized doc-builder components with HTML placeholders."""
        # Docstring first: its body contains inner section tags.
        doc_re = re.compile(r"<Docstring\s+((?:(?!>\n)[\s\S])*?)>\n([\s\S]*?)</Docstring>")
        def repl_doc(m):
            attrs = re.sub(r"0x[0-9a-fA-F]{6,}", "0x...", m.group(1))
            body = re.sub(r"0x[0-9a-fA-F]{6,}", "0x...", m.group(2))
            return self.component_html("Docstring", self.render_docstring(attrs, body), True)
        text = doc_re.sub(repl_doc, text)

        # ExampleCodeBlock
        ex_re = re.compile(r"<ExampleCodeBlock\s+([^>]*?)>([\s\S]*?)</ExampleCodeBlock>")
        def repl_ex(m):
            anchor = attr_js(m.group(1), "anchor", "") or ""
            inner = self.render_fragment(m.group(2))
            return self.component_html("Example", f'<div class="example-block" id="{esc(anchor)}">{inner}</div>', True)
        text = ex_re.sub(repl_ex, text)

        # Added / Changed / Deprecated (palindromic names; closing tag same)
        chg_re = re.compile(r"<(Added|Changed|Deprecated)\s+version=\"([^\"]+)\"\s*(/>|>([\s\S]*?)</\1>)")
        def repl_chg(m):
            kind, version, _, inner = m.group(1), m.group(2), m.group(3), m.group(4) or ""
            inner_html = self.render_fragment(inner) if inner.strip() else ""
            cls = "deprecated" if kind == "Deprecated" else kind.lower()
            label = {"Added": "Added", "Changed": "Changed", "Deprecated": "Deprecated"}[kind]
            return self.component_html("Change", f'<div class="callout {cls}"><p class="callout-title">{label} in {esc(version)}</p>{inner_html}</div>', True)
        text = chg_re.sub(repl_chg, text)

        # Tip
        tip_re = re.compile(r"<Tip(\s[^>]*)?>([\s\S]*?)</Tip>")
        text = tip_re.sub(lambda m: self.render_tip_component(m.group(1) or "", m.group(2)), text)

        # hfoptions / hfoption tabs
        opt_re = re.compile(r"<hfoptions\s+id=\"([^\"]+)\"\s*>\s*([\s\S]*?)</hfoptions>")
        def repl_opts(m):
            oid, body = m.group(1), m.group(2)
            options = []
            def opt_repl(om):
                label = om.group(1)
                options.append(label)
                inner = self.render_fragment(om.group(2))
                return f'<div class="hf-option" role="tabpanel" data-option="{esc(label)}" id="hfopt-{esc(oid)}-{len(options)}" hidden>{inner}</div>'
            body = re.sub(r"<hfoption\s+id=\"([^\"]+)\"\s*>\s*([\s\S]*?)</hfoption>", opt_repl, body)
            if not options:
                return body
            tabs = []
            for i, label in enumerate(options):
                tabs.append(f'<button type="button" class="hf-tab" role="tab" aria-selected="false" aria-controls="hfopt-{esc(oid)}-{i+1}" data-option="{esc(label)}">{esc(label)}</button>')
            # unhide first option
            body = body.replace(' hidden>', '>', 1)
            return self.component_html("HfOptions", f'<div class="hf-options" data-hf-options="{esc(oid)}"><div class="hf-tabs" role="tablist" aria-label="{esc(oid)}">{"".join(tabs)}</div>{body}</div>', True)
        text = opt_re.sub(repl_opts, text)
        def repl_orphan_opt(m):
            label, body = m.group(1), m.group(2)
            inner = self.render_fragment(body)
            return self.component_html("HfOption", f'<div class="hf-option-standalone" data-option="{esc(label)}"><p class="hf-option-label">{esc(label)}</p>{inner}</div>', True)
        text = re.sub(r"<hfoption\s+id=\"([^\"]+)\"\s*>([\s\S]*?)</hfoption>", repl_orphan_opt, text)
        text = re.sub(r"<hfoption\b[^>]*?/>", "", text)

        # frameworkcontent / pt / tf / jax (also inference snippet variants)
        fw_re = re.compile(r"<frameworkcontent\s*>([\s\S]*?)</frameworkcontent>")
        def repl_fw(m):
            body = m.group(1)
            blocks = []
            for name, label in (("pt","PyTorch"),("tf","TensorFlow"),("jax","JAX")):
                fm = re.search(rf"<{name}\s*>([\s\S]*?)</{name}>", body)
                if fm:
                    inner = self.render_fragment(fm.group(1))
                    blocks.append((name, label, inner))
            if not blocks:
                return body
            parts = []
            for i, (name, label, inner) in enumerate(blocks):
                hidden = " hidden" if i else ""
                parts.append(f'<div class="fw-block" data-framework="{name}"{hidden}><p class="fw-label">{label}</p>{inner}</div>')
            return self.component_html("Framework", '<div class="framework-content">' + "".join(parts) + '</div>', True)
        text = fw_re.sub(repl_fw, text)

        # InferenceSnippet / InferenceApi nested code tabs (if present before kit preprocess)
        inf_re = re.compile(r"<(inferencesnippet|InferenceApi)\s*>([\s\S]*?)</\1>")
        def repl_inf(m):
            body = m.group(2)
            blocks = []
            for name, label in (("python","Python"),("js","JavaScript"),("curl","cURL")):
                fm = re.search(rf"<{name}\s*>([\s\S]*?)</{name}>", body)
                if fm:
                    blocks.append((name, label, self.render_fragment(fm.group(1))))
            if not blocks:
                return ""
            parts = []
            for i, (name, label, inner) in enumerate(blocks):
                hidden = " hidden" if i else ""
                parts.append(f'<div class="lang-block" data-language="{name}"{hidden}><p class="lang-label">{label}</p>{inner}</div>')
            return self.component_html("Lang", '<div class="inference-snippet">' + "".join(parts) + '</div>', True)
        text = inf_re.sub(repl_inf, text)

        # Simple self-closing / inline components
        def repl_yt(m):
            vid = attr_js("id=" + "'" + m.group(1) + "'", "id", m.group(1)) if False else m.group(1)
            return self.component_html("Youtube", f'<div class="youtube"><iframe src="https://www.youtube-nocookie.com/embed/{esc(vid)}" title="YouTube video player" loading="lazy" allowfullscreen></iframe></div>', True)
        text = re.sub(r"<Youtube\s+id=\"([^\"]+)\"\s*/>", repl_yt, text)

        def repl_pipe(m):
            pipe = m.group(1)
            label = pipe.replace("-", " ").strip().capitalize()
            return self.component_html("Pipe", f'<span class="pipeline-tag" data-pipeline="{esc(pipe)}">{esc(pipe)}</span>', False)
        text = re.sub(r"<PipelineTag\s+pipeline=\"([^\"]+)\"\s*/>", repl_pipe, text)

        # DocNotebookDropdown (multiline attrs)
        dn_re = re.compile(r"<DocNotebookDropdown\b([\s\S]*?)/>")
        def repl_dn(m):
            attrs = m.group(1)
            opts = []
            for om in re.finditer(r"\{\s*label:\s*\"([^\"]+)\",\s*value:\s*\"([^\"]+)\"\s*\}", attrs):
                opts.append((om.group(1), om.group(2)))
            colab = [(l,v) for l,v in opts if "colab.research.google.com" in v]
            studio = [(l,v) for l,v in opts if "studiolab.sagemaker.aws" in v]
            def menu(label, items):
                if not items:
                    return ""
                if len(items) == 1:
                    l, v = items[0]
                    return f'<a class="notebook-link" href="{esc(v)}" rel="noopener" target="_blank">{esc(label)}</a>'
                links = "".join(f'<a href="{esc(v)}" rel="noopener" target="_blank">{esc(l)}</a>' for l,v in items)
                return f'<details class="notebook-menu"><summary>{esc(label)}</summary>{links}</details>'
            return self.component_html("Notebook", '<div class="notebook-dropdown">' + menu("Open in Colab", colab) + menu("Open in SageMaker Studio Lab", studio) + '</div>', True)
        text = dn_re.sub(repl_dn, text)

        # Copy menu: preserve an accessible "Copy page" control. JS loads the page markdown.
        text = re.sub(r"<CopyLLMTxtMenu\b[^>]*?>\s*</CopyLLMTxtMenu>|<CopyLLMTxtMenu\b[^>]*?/>",
                      lambda m: self.component_html("CopyMenu", '<div class="copy-menu"><button type="button" class="copy-page" data-copy-page>Copy page</button><a class="view-markdown" href="' + esc(self.markdown_href()) + '" data-markdown-link>Markdown</a></div>', False),
                      text)

        def repl_edit(m):
            src = m.group(1)
            return self.component_html("Edit", f'<p class="edit-on-github"><a href="{esc(src)}" rel="noopener" target="_blank">Update on GitHub</a></p>', True)
        text = re.sub(r"<EditOnGithub\s+source=\"([^\"]+)\"\s*/>", repl_edit, text)

        # Unsupported components that should not leak to the user: preserve children.
        for comp in ("AgentPrompt", "Question", "Markdown", "CourseFloatingBanner"):
            text = re.sub(rf"<{comp}(?:\s[^>]*)?>([\s\S]*?)</{comp}>",
                          lambda m: self.render_fragment(m.group(1)), text)
            text = re.sub(rf"<{comp}\b[^>]*?/>", "", text)
        return text

    def render_tip_component(self, attrs: str, inner_md: str) -> str:
        warn = "warning" in attrs and ("true" in attrs or "warning" in attrs)
        inner = self.render_fragment(inner_md)
        cls = "warning" if warn else "tip"
        label = "Warning" if warn else "Tip"
        return self.component_html("Tip", f'<blockquote class="callout {cls}"><p class="callout-title">{label}</p>{inner}</blockquote>', True)

    def markdown_href(self) -> str:
        return (self.ctx.route.rstrip("/") + ".md")

    # ------------------------------------------------------------- docstring
    def render_docstring(self, attrs: str, body: str) -> str:
        name = attr_js(attrs, "name", "") or ""
        anchor = attr_js(attrs, "anchor", "") or ""
        source = attr_js(attrs, "source", None)
        params = attr_js(attrs, "parameters", []) or []
        is_prop = bool(attr_js(attrs, "isGetSetDescriptor", False))
        sections = {}
        for tag, key in [("paramsdesc","params"),("rettype","rettype"),("retdesc","retdesc"),
                         ("yieldtype","yieldtype"),("yielddesc","yielddesc"),
                         ("raises","raisesdesc"),("raisederrors","raisederrorstype")]:
            m = re.search(rf"<{tag}>([\s\S]*?)</{tag}>", body)
            sections[key] = m.group(1) if m else None
        groups = []
        for gm in re.finditer(r"<paramsgroup>([\s\S]*?)</paramsgroup>", body):
            gb = gm.group(1)
            tm = re.search(r"<paramsgrouptitle>([\s\S]*?)</paramsgrouptitle>", gb)
            dm = re.search(r"<paramsgroupdesc>([\s\S]*?)</paramsgroupdesc>", gb)
            groups.append((tm.group(1).strip() if tm else "Parameters", dm.group(1) if dm else ""))

        details = []
        params_desc_all = []
        if sections.get("params") is not None and sections["params"].strip():
            phtml, pdesc = self._render_param_section(anchor, sections["params"])
            details.append(phtml)
            params_desc_all.extend(pdesc)
        for title, content in groups:
            if content.strip():
                ghtml, gdesc = self._render_param_section(anchor, content)
                details.append(f'<div class="doc-group"><h5 class="doc-sec-title">{esc(title)}</h5>' + ghtml + '</div>')
                params_desc_all.extend(gdesc)
        if sections.get("rettype") or sections.get("retdesc"):
            rt = self.render_fragment(sections.get("rettype") or "")
            rd = self.render_fragment(sections.get("retdesc") or "")
            rt = re.sub(r"^\s*<p>|</p>\s*$", "", rt)
            details.append(f'<div class="doc-returns" id="{esc(anchor)}.returns"><h5 class="doc-sec-title">Returns</h5><p class="doc-return-type">{rt}</p>{rd}</div>')
        if sections.get("yieldtype") or sections.get("yielddesc"):
            yt = self.render_fragment(sections.get("yieldtype") or "")
            yd = self.render_fragment(sections.get("yielddesc") or "")
            yt = re.sub(r"^\s*<p>|</p>\s*$", "", yt)
            details.append(f'<div class="doc-returns" id="{esc(anchor)}.yields"><h5 class="doc-sec-title">Yields</h5><p class="doc-return-type">{yt}</p>{yd}</div>')
        if sections.get("raisederrorstype") or sections.get("raisesdesc"):
            et = self.render_fragment(sections.get("raisederrorstype") or "")
            ed = self.render_fragment(sections.get("raisesdesc") or "")
            et = re.sub(r"^\s*<p>|</p>\s*$", "", et)
            details.append(f'<div class="doc-raises" id="{esc(anchor)}.raises"><h5 class="doc-sec-title">Raises</h5>{("<p class=\"doc-raise-type\">"+et+"</p>") if et.strip() else ""}{ed}</div>')

        documented = {p["name"] for p in params_desc_all if p.get("name")}
        # Signature
        is_class = name.startswith("class ")
        if is_prop:
            sig_html = f'<div class="doc-signature property"><span class="badge">property</span> {esc(name)}</div>'
        elif is_class:
            cls_name = name[len("class "):]
            sig_html = f'<div class="doc-signature class"><span class="badge">class</span> {esc(cls_name)}'
            if params:
                sig_html += "(" + self._render_params_sig(anchor, params, documented) + ")"
            sig_html += "</div>"
        else:
            sig_html = f'<div class="doc-signature function"><span class="badge">function</span> {esc(name)}'
            if params or not is_prop:
                sig_html += "(" + self._render_params_sig(anchor, params, documented) + ")"
            rt = sections.get("rettype")
            if rt and rt.strip():
                rthtml = self.render_fragment(rt)
                rthtml = re.sub(r"^\s*<p>|</p>\s*$", "", rthtml)
                sig_html += f' <span class="sig-arrow">→</span> <span class="sig-return"><a href="#{esc(anchor)}.returns" class="sig-link">{rthtml}</a></span>'
            sig_html += "</div>"
        src_html = f' <a class="source-link" href="{esc(source)}" rel="noopener" target="_blank">&lt;source&gt;</a>' if source else ""
        head = f'<div class="doc-head"><h4 class="doc-title" id="{esc(anchor)}"><a href="#{esc(anchor)}" class="doc-anchor">{esc(name)}</a>{src_html}</h4>{sig_html}</div>'
        sym = {
            "name": name, "anchor": anchor, "source": source, "is_class": is_class,
            "is_property": is_prop, "parameters": params,
            "parameter_descriptions": params_desc_all,
            "return_type": plain_text(self.render_fragment(sections.get("rettype") or "")),
            "raises": plain_text(self.render_fragment(sections.get("raisederrorstype") or "")),
        }
        self.symbols.append(sym)
        return f'<div class="docstring" data-anchor="{esc(anchor)}">{head}<div class="doc-details">{"".join(details)}</div></div>'

    def _render_params_sig(self, anchor: str, params: list[dict], documented: set | None = None) -> str:
        parts = []
        documented = documented or set()
        for p in params:
            pname = p.get("name", "")
            val = p.get("val", "")
            body = f"{esc(pname)}{esc(val)}"
            if pname and pname in documented:
                href = f"#{anchor}.{pname}"
                parts.append(f'<a class="sig-param" href="{esc(href)}">{body}</a>')
            else:
                parts.append(f'<span class="sig-param">{body}</span>')
        return ", ".join(parts)

    def _render_param_section(self, anchor: str, md_text: str) -> str:
        # Normalise doc-builder's two-space parameter bullet continuation so
        # Python-Markdown parses the whole list (including nested bullets) once.
        lines = md_text.splitlines()
        norm = []
        first = True
        for line in lines:
            if re.match(r"^-\s+\*\*", line):
                if not first and norm and norm[-1].strip():
                    norm.append("")
                first = False
                norm.append(line)
            elif line.startswith("  "):
                norm.append("  " + line)
            else:
                norm.append(line)
        rendered = self.render_fragment("\n".join(norm))
        soup = BeautifulSoup(rendered, "html.parser")
        top_uls = [c for c in soup.contents if isinstance(c, Tag) and c.name == "ul"]
        raw_params = []
        if top_uls:
            for ul in top_uls:
                for li in ul.find_all("li", recursive=False):
                    strong = li.find("strong")
                    if strong is not None and li.get_text("", strip=True).startswith(strong.get_text("", strip=True)):
                        pname = strong.get_text("", strip=True)
                        strong.extract()
                        inner = "".join(str(x) for x in li.contents).strip()
                        inner = re.sub(r"^<p>\s+", "<p>", inner)
                        inner = re.sub(r"(?m)^ {4}", "", inner)
                        raw_params.append({"name": pname, "inner": inner})
                    elif raw_params:
                        raw_params[-1]["inner"] += "\n" + "".join(str(x) for x in li.contents).strip()
                    else:
                        raw_params.append({"name": "", "inner": "".join(str(x) for x in li.contents).strip()})
        tails_html = "".join(str(c) for c in soup.contents if c not in top_uls).strip()
        if not raw_params or not any(p["name"] for p in raw_params):
            return f'<div class="doc-params">{rendered}</div>', []
        out = ['<div class="doc-params"><p class="doc-sec-title">Parameters</p><ul class="param-list">']
        params_out = []
        for p in raw_params:
            if not p["name"]:
                out.append(f'<li class="param-item">{p["inner"]}</li>')
                continue
            pname = p["name"]; inner = p["inner"]
            pa = f"{anchor}.{pname}"
            params_out.append({"name": pname, "anchor": pa, "description": plain_text(inner)})
            out.append(f'<li class="param-item" id="{esc(pa)}"><a class="param-anchor" href="#{esc(pa)}" aria-label="Permalink"></a><code class="param-name">{esc(pname)}</code><div class="param-desc">{inner}</div></li>')
        out.append("</ul></div>")
        if tails_html:
            out.append(f'<div class="doc-params-tail">{tails_html}</div>')
        return "".join(out), params_out

    # ------------------------------------------------------------- main
    def convert_body(self, mdx_text: str, *, fragment: bool = False, collect_headings: bool = True) -> str:
        text = mdx_text
        if not fragment:
            text = SCRIPT_RE.sub("", text)
            text = SVELTE_HEAD_RE.sub("", text)
            text = text.replace("<!--HF DOCBUILD BODY START-->", "").replace("<!--HF DOCBUILD BODY END-->", "")
            text = text.replace("HF_DOC_BODY_START", "").replace("HF_DOC_BODY_END", "")
        # Some upstream docstrings put closing HTML tags directly after a fence line,
        # or leave a stray empty <p> after a closing table tag.
        text = re.sub(r"(?m)^([ \t]{0,3}(?:`{3,}|~{3,}))((?:<\/[A-Za-z][^>\n]*>)+)[ \t]*$", r"\1\n\2", text)
        text = re.sub(r"</table>\s*<p>(?=\s*\n\s*\n)", "</table>", text)
        text = re.sub(r"\]\(\s*see\s+(https?://)", r"](\1", text)
        text = re.sub(r"<div\b([^>]*?)\s*/>", r"<div\1></div>", text)
        text = self.protect(text)
        # Remove HTML comments (outside code fences) including malformed
        # comment markers in upstream source; comments are not visible content.
        text = re.sub(r"<!--[\s\S]*?-->", "", text)
        text = balance_unclosed_divs(text)
        text = balance_unclosed_hfoptions(text)
        # Autodoc wraps each documented object in a div that would stop
        # Markdown inside it from being parsed; remove only the wrapper.
        text = strip_autodoc_wrappers(text)
        text = self.parse_components(text)
        # Markdown needs a blank line before a heading after a table/HTML block.
        text = re.sub(r"(?<![\n])\n(?=#{1,6}[ \t])", "\n\n", text)
        # headings: extract explicit [[anchor]] and insert marker tokens
        def heading_repl(m):
            indent, hashes, content = m.group(1), m.group(2), m.group(3)
            anchor = None
            am = re.search(r"\s*\[\[([^\]\n]+)\]\]\s*$", content)
            if am:
                anchor = am.group(1).strip()
                content = content[:am.start()].rstrip()
            # Also support doc-builder explicit `[ anchor ]` suffix with spaces.
            if anchor is None:
                bm = re.search(r"\s*\[([^\]\n]+)\]\s*$", content)
                if bm and not content[bm.start():].lstrip().startswith("["):
                    # only treat as anchor when it looks like a dotted identifier and is preceded by space
                    cand = bm.group(1).strip()
                    if re.match(r"^[A-Za-z_][\\w.\\-]*$", cand) and " " not in cand:
                        anchor = cand; content = content[:bm.start()].rstrip()
            if anchor is not None:
                tok = self.ctx.token("ANCHOR")
                self._anchor_map[tok] = anchor
                content = content + f" {tok}"
            return f"{indent}{hashes} {content}"
        text = HEADING_LINE_RE.sub(heading_repl, text)
        # escape unknown HTML tags outside protected tokens
        text = self.escape_unknown_tags(text)
        # restore prototypes (code fences, inline code, script removed)
        text = self.restore_proto(text)
        # Python-Markdown render
        self._md.reset()
        html_out = self._md.convert(text)
        # restore component/math placeholders and prototypes
        html_out = self.restore_all(html_out)
        html_out = sanitize_div_tags(html_out)
        # postprocess DOM
        html_out, headings = self.postprocess(html_out)
        if collect_headings:
            self.ctx.headings = headings
        return html_out

    def escape_unknown_tags(self, text: str) -> str:
        # Protect tokens (start with NIFT...Z) from match by requiring tag starts with letter, tokens also letters...
        # Instead scan tags and check exact context: our placeholder tokens have no '<', so unaffected.
        out = []
        i = 0
        n = len(text)
        while i < n:
            j = text.find("<", i)
            if j == -1:
                out.append(text[i:]); break
            out.append(text[i:j])
            # closing tag
            m = re.match(r"</([A-Za-z][\w-]*)\s*>", text[j:])
            m2 = re.match(r"<([A-Za-z][\w-]*)(?=[\s/>])", text[j:])
            if m:
                name = m.group(1)
                if name.lower() in HTML_TAGS or name in COMPONENT_NAMES:
                    out.append(m.group(0))
                else:
                    out.append("&lt;" + m.group(0)[1:])
                i = j + len(m.group(0)); continue
            if m2:
                name = m2.group(1)
                # find end of tag considering quotes
                k = j + 1; inq = ""
                while k < n:
                    c = text[k]
                    if inq:
                        if c == inq and text[k-1] != "\\":
                            inq = ""
                    else:
                        if c in ('"', "'"):
                            inq = c
                        elif c == ">":
                            break
                    k += 1
                whole = text[j:k+1] if k < n else text[j:]
                if name.lower() in HTML_TAGS or name in COMPONENT_NAMES:
                    out.append(whole)
                else:
                    # escape the leading < only; keep body text
                    out.append("&lt;" + whole[1:])
                i = k + 1 if k < n else n; continue
            out.append("<")
            i = j + 1
        return "".join(out)

    # ------------------------------------------------------------- postprocess
    def postprocess(self, html_out: str) -> tuple[str, list[dict]]:
        soup = BeautifulSoup(f"<div id='__root'>{html_out}</div>", "html.parser")
        root = soup.find(id="__root")
        headings = []
        # heading ids and anchor links
        for h in root.find_all(["h1","h2","h3","h4","h5","h6"]):
            if h.find_parent(class_="docstring") is not None:
                continue
            if "doc-sec-title" in (h.get("class") or []) or "doc-title" in (h.get("class") or []):
                continue
            depth = int(h.name[1])
            txt = h.get_text(" ", strip=True)
            anchor = None
            # find anchor token in text nodes
            for node in list(h.find_all(string=True)):
                s = str(node)
                m = re.search(r"NIFTANCHOR\d{6}Z", s)
                if m:
                    tok = m.group(0)
                    anchor = self._anchor_map.get(tok, tok)
                    node.replace_with(s.replace(tok, "").strip() + (" " if s.endswith(" ") else ""))
            if anchor is None:
                anchor = slugify(h.get_text(" ", strip=True))
            if not anchor:
                anchor = slugify(h.get_text(" ", strip=True))
            h["id"] = anchor
            # add subtle anchor link (empty text, styled via CSS/aria)
            a = soup.new_tag("a", href=f"#{anchor}")
            a["class"] = "header-link"
            a["aria-label"] = "Permalink to this heading"
            h.append(a)
            headings.append({"depth": depth, "id": anchor, "text": plain_text(h.decode_contents())})
        # GitHub-style alert blockquotes
        for bq in root.find_all("blockquote"):
            p = bq.find("p", recursive=False)
            if not p:
                continue
            txt = p.get_text("", strip=True)
            m = re.match(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION|AgentPrompt)\]\s*", txt, re.I)
            if m:
                kind = m.group(1).lower()
                # strip marker from first text
                full = p.decode_contents()
                full2 = re.sub(r"^\s*\[![A-Za-z]+\]\s*", "", full, count=1)
                frag = BeautifulSoup(full2, "html.parser")
                p.clear()
                for node in list(frag.contents):
                    p.append(node)
                existing = bq.get("class") or []
                bq["class"] = existing + ["callout", kind]
                if kind != "agentprompt":
                    lab = soup.new_tag("p"); lab["class"] = "callout-title"; lab.string = m.group(1).capitalize()
                    bq.insert(0, lab)
        # unwrap doc-builder's generated docstring border wrapper
        for d in list(root.find_all("div", class_="docstring")):
            cls = " ".join(d.get("class") or [])
            if "border-l-2" in cls and d.find(class_="docstring"):
                d.unwrap()
        # rewrite links and images
        self.rewrite_urls(root, soup)
        # compress agent variant later in prepare (body minify), not here.
        body = root.decode_contents()
        return body, headings

    def resolve_url(self, value: str, current_route: str) -> str:
        if not value or value.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            return value
        sp = urlsplit(value)
        if sp.scheme in ("http", "https", "//"):
            return value
        # strip source extensions for relative markdown links
        path = sp.path
        for ext in (".mdx", ".md", ".rst"):
            if path.endswith(ext):
                path = path[:-len(ext)]
        if path.startswith("/"):
            resolved = path
        elif path == "":
            resolved = current_route
        else:
            base_dir = current_route.rsplit("/", 1)[0] + "/"
            resolved = urljoin(base_dir, path)
            resolved = re.sub(r"/\.\./", "/", resolved)
            # normalize using urlsplit path logic
            parts = []
            for seg in resolved.split("/"):
                if seg == "..":
                    if parts: parts.pop()
                elif seg and seg != ".":
                    parts.append(seg)
            resolved = "/" + "/".join(parts) + ("/" if path.endswith("/") else "")
        # collapse duplicate slashes
        resolved = re.sub(r"/{2,}", "/", resolved)
        # Normalize legacy Hugging Face docs paths (missing version/language) to the
        # pinned layout used by this migration, e.g. /docs/huggingface_hub/guides/x
        # -> /docs/huggingface_hub/main/en/guides/x.
        dm = re.match(r"^/docs/([A-Za-z0-9_]+)/?(.*)$", resolved)
        if dm and dm.group(1) in {"transformers", "hub", "huggingface_hub", "diffusers", "datasets"}:
            pkg = dm.group(1)
            segs = [s for s in dm.group(2).split("/") if s]
            if not segs or segs[0] != "main":
                segs = ["main", "en"] + segs
            elif len(segs) == 1 or segs[1] not in ("en", "ja", "ko", "pt", "zh"):
                segs = ["main", "en"] + segs[1:]
            trailing = resolved.endswith("/")
            if segs and segs[-1] == "index":
                segs = segs[:-1]
                trailing = True
            resolved = "/docs/" + pkg + "/" + "/".join(segs) + ("/" if trailing and segs else "")
        known_pkgs = {"transformers", "hub", "huggingface_hub", "diffusers", "datasets"}
        frag_override = None
        if resolved.endswith("]") and self.ctx.route_set:
            stripped = resolved[:-1]
            if any(c in self.ctx.route_set for c in (stripped, stripped.rstrip("/"), stripped.rstrip("/") + "/")):
                resolved = stripped
        # /docs links for unrelated Hugging Face projects are out of migration scope: point to upstream docs.
        ext_m = re.match(r"^/docs/([^/?#]+)/?", resolved)
        if ext_m and ext_m.group(1) not in known_pkgs:
            ext_url = "https://huggingface.co" + resolved
            if sp.query:
                ext_url += "?" + sp.query
            if sp.fragment:
                ext_url += "#" + sp.fragment
            return ext_url
        if self.ctx.route_set and resolved.startswith("/") and not resolved.endswith((".md", ".json")):
            def route_match(cand):
                for c in (cand, cand.rstrip("/"), cand.rstrip("/") + "/"):
                    if c in self.ctx.route_set:
                        return c
                return None
            def route_for_rel(relpath, lang2):
                rp = relpath.strip("/")
                if not rp:
                    return None
                cands = [f"/docs/{pkg}/{ver}/{lang2}/{rp}"]
                for suf in ("/overview", "/index"):
                    cands.append(f"/docs/{pkg}/{ver}/{lang2}/{rp}{suf}")
                for c in cands:
                    m = route_match(c)
                    if m:
                        return m
                return None
            m0 = route_match(resolved)
            if m0:
                resolved = m0
            else:
                dm2 = re.match(r"^/docs/([^/]+)/([^/]+)/([^/]+)/?(.*)$", resolved)
                if dm2:
                    pkg, ver, lang, rel = dm2.groups()
                    rel_clean = rel.strip("/")
                    # 1. upstream _redirects.yml mappings (language-specific then English)
                    found = False
                    for rmap, use_lang in ((self.ctx.redirects, lang), (self.ctx.redirects_en, "en")):
                        val = None
                        if rmap:
                            val = rmap.get(rel_clean) or rmap.get(rel_clean.rstrip("/"))
                        if val:
                            tpath, _, tfrag = str(val).partition("#")
                            if tpath.startswith("/docs/"):
                                tm = re.match(r"^/docs/([^/]+)/?(.*)$", tpath)
                                if tm:
                                    tpkg, trest = tm.groups()
                                    tsegs = [s for s in trest.split("/") if s]
                                    if not tsegs or tsegs[0] != "main":
                                        tsegs = ["main", "en"] + tsegs
                                    elif len(tsegs) == 1 or tsegs[1] not in ("en", "ja", "ko", "pt", "zh"):
                                        tsegs = ["main", "en"] + tsegs[1:]
                                    if tsegs and tsegs[-1] == "index":
                                        tsegs = tsegs[:-1]
                                    abs_cand = "/docs/" + tpkg + "/" + "/".join(tsegs)
                                    dest = route_match(abs_cand) or route_match(abs_cand + "/overview")
                                else:
                                    dest = None
                            else:
                                dest = route_for_rel(tpath.strip("/"), use_lang)
                            if dest:
                                resolved = dest
                                if tfrag:
                                    frag_override = tfrag
                                found = True
                                break
                    # 2. directory overview/index and English fallback
                    if not found and lang != "en":
                        dest = route_for_rel(rel_clean, "en")
                        if dest:
                            resolved = dest; found = True
                    if not found:
                        # legacy directory-style route -> /overview
                        for lang2 in ([lang, "en"] if lang != "en" else [lang]):
                            dest = route_for_rel(rel_clean + "/overview", lang2)
                            if dest:
                                resolved = dest; found = True; break
                    # 3. unique basename fallback within collection/language
                    if not found:
                        tail = rel_clean.rsplit("/", 1)[-1]
                        for lang2 in ([lang, "en"] if lang != "en" else [lang]):
                            prefix = f"/docs/{pkg}/{ver}/{lang2}/"
                            matches = [r for r in self.ctx.route_set
                                       if r.startswith(prefix) and (r == prefix + tail or r.endswith("/" + tail))
                                       and not r.endswith(("/overview", "/index"))]
                            if matches:
                                resolved = min(matches, key=lambda x: (x.count("/"), x))
                                found = True
                                break
        # root-relative links stay root-relative; add configured base only for /docs routes when requested
        out = urlsplit(resolved)
        # ensure query/fragment preserved
        query = sp.query; frag = frag_override if frag_override is not None else sp.fragment
        # handle absolute /docs paths with base
        base = self.ctx.base.rstrip("/")
        if base and resolved.startswith("/docs/") and not resolved.startswith(base + "/"):
            resolved = base + resolved
        return urlunsplit(("", "", resolved, query, frag)) if (query or frag) else resolved

    def rewrite_urls(self, root: Tag, soup: BeautifulSoup):
        route = self.ctx.route
        # markdown .md links on copy menu should use base
        for a in root.find_all("a"):
            href = a.get("href")
            if href is None: continue
            if href.endswith(".md") and "data-markdown-link" in a.attrs:
                a["href"] = self.ctx.base.rstrip("/") + (href if href.startswith("/") else "/" + href)
                continue
            a["href"] = self.resolve_url(href, route)
        for el in root.find_all(src=True):
            src = el.get("src")
            if src is None: continue
            if src.startswith(("http://","https://","//","data:")): continue
            el["src"] = self.resolve_url(src, route)
        for el in root.find_all("source"):
            src = el.get("srcset")
            if src and not src.startswith(("http://","https://","//","data:")):
                # resolve each candidate first token
                el["srcset"] = src
