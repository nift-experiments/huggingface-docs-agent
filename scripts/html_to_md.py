#!/usr/bin/env python3
"""Small deterministic HTML -> Markdown converter for page exports."""
from __future__ import annotations
import re
from bs4 import BeautifulSoup, NavigableString, Tag


def slugify(text: str) -> str:
    # duplicated from mdconvert intentionally to keep export module standalone
    import unicodedata
    out = []
    for ch in text.strip().lower():
        if ch.isspace(): out.append("-")
        elif ch == "-": out.append(ch)
        elif unicodedata.category(ch)[0] in ("L", "N"): out.append(ch)
    return "".join(out) or "section"


def inline(node, *, skip_anchor_link=True) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""
    name = node.name
    if name in ("script", "style", "button"):
        return ""
    cls = node.get("class") or []
    if "header-link" in cls or "copy-menu" in cls or "notebook-dropdown" in cls:
        return ""
    if name == "code":
        return "`" + node.get_text("", strip=False).replace("`", "\\`") + "`"
    if name == "a":
        text = "".join(inline(c) for c in node.children).strip()
        href = node.get("href") or ""
        if not text:
            return ""
        return f"[{text}]({href})" if href else text
    if name == "img":
        return f"![{node.get('alt','')}]({node.get('src','')})"
    if name in ("strong", "b"):
        t = "".join(inline(c) for c in node.children).strip()
        return f"**{t}**" if t else ""
    if name in ("em", "i"):
        t = "".join(inline(c) for c in node.children).strip()
        return f"*{t}*" if t else ""
    if name == "br":
        return "  \n"
    if name == "sup":
        return "^" + "".join(inline(c) for c in node.children)
    if name == "sub":
        return "~" + "".join(inline(c) for c in node.children)
    if "math-inline" in cls:
        return "$" + (node.get("data-tex") or node.get_text()) + "$"
    if "math-display" in cls:
        return "\n\n$$\n" + (node.get("data-tex") or node.get_text()) + "\n$$\n\n"
    return "".join(inline(c) for c in node.children)


def convert_list(node, indent=0, ordered=False) -> str:
    out = []
    i = 1
    for li in node.find_all("li", recursive=False):
        # unwrap paragraph inside li
        txt = "".join(inline(c) for c in li.children).strip()
        # handle nested lists
        nested = ""
        for sub in li.find_all(["ul", "ol"], recursive=False):
            nested += "\n" + convert_list(sub, indent + 2, sub.name == "ol")
            sub.extract()
        bullet = f"{i}. " if ordered else "- "
        i += 1
        out.append((" " * indent) + bullet + txt.replace("\n", " ").strip() + nested)
    return "\n".join(out)


def convert(node, *, indent=0) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""
    name = node.name
    cls = node.get("class") or []
    if name in ("script", "style"):
        return ""
    if "copy-menu" in cls or "notebook-dropdown" in cls or "youtube" in cls or "edit-on-github" in cls:
        if "youtube" in cls:
            ifr = node.find("iframe")
        return ""
    if "code-block" in cls:
        code = node.find("code")
        pre = node.find("pre")
        lang = ""
        for c in (code.get("class") if code else []) or []:
            if c.startswith("language-"): lang = c[len("language-"):]
        text = (code or pre or node).get_text("", strip=False)
        return f"\n```{lang}\n{text.rstrip()}\n```\n\n"
    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        depth = int(name[1])
        for a in node.find_all("a", class_="header-link"): a.decompose()
        text = "".join(inline(c) for c in node.children).strip()
        hid = node.get("id") or slugify(text)
        suffix = "" if hid == slugify(text) else f"[[{hid}]]"
        return "\n" + "#" * depth + " " + text + suffix + "\n\n"
    if "docstring" in cls:
        return convert_docstring(node)
    if "hf-options" in cls:
        parts = []
        for opt in node.find_all(class_="hf-option"):
            label = opt.get("data-option") or ""
            inner = "".join(convert(c) for c in opt.children)
            parts.append(f"**Option: {label}**\n\n{inner.strip()}\n\n")
        return "\n" + "\n".join(parts)
    if "framework-content" in cls:
        parts = []
        for blk in node.find_all(class_="fw-block"):
            lab = blk.get("data-framework") or ""
            inner = "".join(convert(c) for c in blk.children if not (isinstance(c, Tag) and "fw-label" in (c.get("class") or [])))
            parts.append(f"**Framework: {lab}**\n\n{inner.strip()}\n\n")
        return "\n" + "\n".join(parts)
    if "split-code-group" in cls:
        parts = []
        for blk in node.find_all(class_="split-code"):
            lab = blk.find(class_="split-label")
            label = lab.get_text(" ", strip=True) if lab else ""
            inner = "".join(convert(c) for c in blk.children if c is not lab)
            parts.append(f"**{label}**\n\n{inner.strip()}\n\n")
        return "\n" + "\n".join(parts)
    if name == "blockquote" or "callout" in cls:
        inner = "".join(convert(c) for c in node.children).strip()
        kind = "NOTE"
        for k in ("tip", "warning", "important", "caution", "deprecated"):
            if k in cls:
                kind = k.upper(); break
        title = node.find(class_="callout-title")
        if title: title.decompose()
        inner = "".join(convert(c) for c in node.children).strip()
        lines = "\n".join("> " + l for l in inner.splitlines())
        return f"\n> [!{kind}]\n{lines}\n\n"
    if name in ("p",):
        t = "".join(inline(c) for c in node.children).strip()
        return f"\n{t}\n\n"
    if name in ("ul", "ol"):
        return "\n" + convert_list(node, indent, name == "ol") + "\n\n"
    if name == "table":
        return convert_table(node)
    if name == "pre":
        return "\n```\n" + node.get_text("", strip=False).rstrip() + "\n```\n\n"
    if name in ("div", "section", "article", "main", "Details") or name == "details":
        return "".join(convert(c) for c in node.children)
    if name in ("picture", "figure", "figcaption"):
        return "".join(inline(c) for c in node.children)
    return "".join(convert(c) for c in node.children)


def convert_table(table) -> str:
    rows = []
    for tr in table.find_all("tr"):
        cells = [re.sub(r"\s+", " ", "".join(inline(c) for c in cell.children)).replace("|", "\\|").strip()
                 for cell in tr.find_all(["th", "td"])]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for r in rows[1:]:
        out.append("| " + " | ".join(r) + " |")
    return "\n" + "\n".join(out) + "\n\n"


def convert_docstring(node) -> str:
    anchor = node.get("data-anchor") or ""
    title_el = node.find(class_="doc-title")
    sig_el = node.find(class_="doc-signature")
    source_el = node.find(class_="source-link")
    name = title_el.get_text(" ", strip=True) if title_el else anchor
    parts = [f"#### {name}[[{anchor}]]\n"]
    if sig_el:
        # badge text e.g. class/function excluded partly
        sig = sig_el.get_text("", strip=False).strip()
        sig = re.sub(r"^(class|function|property)\s*", "", sig)
        parts.append(f"```python\n{sig}\n```\n")
    if source_el and source_el.get("href"):
        parts.append(f"[Source]({source_el['href']})\n")
    # params
    params = node.find(class_="doc-params")
    if params:
        parts.append("**Parameters:**\n")
        for li in params.find_all("li", class_="param-item"):
            pn = li.find(class_="param-name")
            pd = li.find(class_="param-desc")
            pname = pn.get_text("", strip=True) if pn else ""
            pdesc = "".join(convert(c) for c in (pd.children if pd else [])).strip()
            parts.append(f"\n{pname}: {pdesc}\n")
        parts.append("\n")
    for grp in node.find_all(class_="doc-group"):
        tt = grp.find(class_="doc-sec-title")
        if tt: parts.append(f"**{tt.get_text(strip=True)}:**\n")
        for li in grp.find_all("li", class_="param-item"):
            pn = li.find(class_="param-name"); pd = li.find(class_="param-desc")
            parts.append(f"\n- {pn.get_text(strip=True) if pn else ''}: {''.join(convert(c) for c in (pd.children if pd else [])).strip()}\n")
    for ret in node.find_all(class_="doc-returns"):
        h = ret.find(class_="doc-sec-title")
        rt = ret.find(class_="doc-return-type")
        label = h.get_text(" ", strip=True) if h else "Returns"
        parts.append(f"\n**{label}:** {''.join(inline(c) for c in (rt.children if rt else [])).strip()}\n")
        for c in ret.children:
            if c is h or c is rt: continue
            parts.append(convert(c))
    for rai in node.find_all(class_="doc-raises"):
        h = rai.find(class_="doc-sec-title")
        label = h.get_text(" ", strip=True) if h else "Raises"
        rest = "".join(convert(c) for c in rai.children if c is not h).strip()
        parts.append(f"\n**{label}:** {rest}\n")
    return "\n" + "".join(parts) + "\n"


def html_to_markdown(body_html: str) -> str:
    soup = BeautifulSoup(body_html or "", "html.parser")
    md = "".join(convert(c) for c in soup.contents)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"
