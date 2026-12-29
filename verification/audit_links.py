#!/usr/bin/env python3
"""Independently classify remaining broken paths/fragments vs upstream MDX sources."""
from __future__ import annotations
import argparse, json, re, sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, unquote, urljoin
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg


def norm_route(p: Path, base: Path) -> str:
    rel = p.relative_to(base).as_posix()
    url = "/" + rel[:-5]
    if url == "/index":
        return "/"
    if url.endswith("/index"):
        url = url[:-6]
    return url


def collect_mdx_sources():
    by_route = {}
    cache = cfg.GENERATED / "cache" / "mdx"
    by_key = {c["key"]: c for c in cfg.COLLECTIONS}
    for p in cache.rglob("*.mdx"):
        parts = p.relative_to(cache).parts
        if len(parts) < 4:
            continue
        key, lang = parts[0], parts[1]
        coll = by_key.get(key)
        if not coll:
            continue
        rel = "/".join(parts[2:])[:-4]
        try:
            route = cfg.route_for_page(coll, lang, rel)
        except Exception:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        links = set()
        for m in re.finditer(r"\]\(([^)\s]+)|href=\"([^\"]+)\"", txt):
            u = m.group(1) or m.group(2) or ""
            sp = urlsplit(u)
            if not sp.path:
                if sp.fragment:
                    links.add("#" + sp.fragment)
                continue
            if sp.path.startswith(("http://", "https://", "//", "mailto:", "tel:", "javascript:", "data:")):
                continue
            path = sp.path
            if not path.startswith("/"):
                path = urlsplit(urljoin("http://x" + route, path)).path
            for ext in (".mdx", ".md", ".html"):
                if path.endswith(ext):
                    path = path[:-len(ext)]
                    break
            links.add(path)
            if sp.fragment:
                links.add(path + "#" + sp.fragment)
        by_route[route] = links
    return by_route


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "verification" / "link-audit.json"))
    args = ap.parse_args()
    pub = cfg.PUBLIC
    built = {norm_route(p, pub): p for p in pub.rglob("*.html")}
    ids_cache = {}

    def ids_for(route):
        if route not in ids_cache:
            p = built.get(route)
            if not p:
                ids_cache[route] = set()
                return ids_cache[route]
            s = BeautifulSoup(p.read_text(encoding="utf-8", errors="replace"), "html.parser")
            ids_cache[route] = {x.get("id") for x in s.find_all(id=True)} | {x.get("name") for x in s.find_all(attrs={"name": True})}
        return ids_cache[route]

    def target_for(path):
        q = unquote(path)
        clean = q.lstrip("/")
        if not clean:
            return ("/", built.get("/"))
        cands = [pub / clean / "index.html"] if q.endswith("/") else [pub / (clean + ".html"), pub / clean / "index.html", pub / clean]
        for c in cands:
            if c.is_file():
                rel = c.relative_to(pub).as_posix()
                u = "/" + rel[:-5]
                if u == "/index":
                    u = "/"
                elif u.endswith("/index"):
                    u = u[:-6]
                return (u, c)
        return (None, None)

    redirects = {}
    try:
        redirects = json.loads((pub / "redirects.json").read_text(encoding="utf-8"))
    except Exception:
        pass
    mdx_sources = collect_mdx_sources()
    broken = Counter()
    frags = Counter()
    samples_b = {}
    samples_f = {}

    for url, p in built.items():
        soup = BeautifulSoup(p.read_text(encoding="utf-8", errors="replace"), "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith(("http://", "https://", "//", "mailto:", "tel:", "javascript:", "data:")):
                continue
            sp = urlsplit(href)
            path = sp.path
            if not path:
                if sp.fragment and unquote(sp.fragment) not in ids_for(url):
                    k = (url, "", sp.fragment)
                    frags[k] += 1
                    samples_f.setdefault(k, href)
                continue
            if not path.startswith("/"):
                base = url.rsplit("/", 1)[0]
                parts = []
                for seg in (base + "/" + path).split("/"):
                    if seg == "..":
                        if parts:
                            parts.pop()
                    elif seg and seg != ".":
                        parts.append(seg)
                path = "/" + "/".join(parts)
            t, _ = target_for(path)
            if t is None and path in redirects:
                rp = urlsplit(redirects[path])
                t, _ = target_for(rp.path)
                if t is None or (rp.fragment and unquote(rp.fragment) not in ids_for(t)):
                    k = (url, path, rp.fragment)
                    frags[k] += 1
                    samples_f.setdefault(k, href)
                continue
            if t is None:
                broken[path] += 1
                samples_b.setdefault(path, (url, href))
            elif sp.fragment and unquote(sp.fragment) not in ids_for(t):
                k = (url, path, sp.fragment)
                frags[k] += 1
                samples_f.setdefault(k, href)

    def lang_of(route):
        parts = route.strip("/").split("/")
        return parts[3] if len(parts) >= 4 and parts[0] == "docs" else "en"

    def en_equiv(route):
        parts = route.strip("/").split("/")
        if len(parts) >= 5 and parts[0] == "docs" and parts[3] != "en":
            parts[3] = "en"
            return "/" + "/".join(parts)
        return route

    by_pkg = {c["site_package"]: c for c in cfg.COLLECTIONS}
    def upstream_page_exists(path):
        m = re.match(r"^/docs/([^/]+)/([^/]+)/([^/]+)/?(.*)$", path)
        if not m:
            return False
        pkg, ver, lang, rel = m.groups()
        coll = by_pkg.get(pkg)
        if not coll:
            return False
        d = cfg.docs_dir(coll, lang)
        rel = rel.strip("/")
        if not rel:
            return False
        for cand in (d / (rel + ".md"), d / rel / "index.md", d / (rel + ".mdx")):
            if cand.is_file():
                return True
        return False

    def classify_broken(url, path):
        if not upstream_page_exists(path):
            if lang_of(path) != "en" and upstream_page_exists(en_equiv(path)):
                return "missing_translation_target"
            return "upstream_link_to_missing_page"
        if path not in built:
            return "our_route_missing"
        if path in mdx_sources.get(url, set()):
            return "upstream_source_link_to_missing_page"
        return "generated_or_template_link_to_missing_page"

    def classify_frag(url, path, frag):
        src_links = mdx_sources.get(url, set())
        if path == "":
            if ("#" + frag) in src_links:
                return "upstream_source_same_page_anchor"
            return "docstring_or_template_same_page_anchor"
        if lang_of(path) != "en":
            ep = en_equiv(path)
            if ep in built and frag and frag in ids_for(ep):
                return "upstream_translation_anchor_mismatch"
        if (path + "#" + frag) in src_links or path in src_links or ("#" + frag) in src_links:
            return "upstream_source_stale_anchor"
        return "generated_or_template_anchor"

    bc = Counter()
    fc = Counter()
    b_items = []
    for path, n in broken.most_common():
        sample_url = samples_b[path][0]
        cat = classify_broken(sample_url, path)
        bc[cat] += n
        b_items.append({"target": path, "count": n, "category": cat, "sample_from": sample_url})
    f_items = []
    for (url, path, frag), n in frags.most_common():
        cat = classify_frag(url, path, frag)
        fc[cat] += n
        f_items.append({"page": url, "target": ((path + "#") if path else "#") + frag,
                        "count": n, "category": cat, "href": samples_f[(url, path, frag)]})
    report = {
        "variant": cfg.VARIANT,
        "broken_paths": {"occurrences": sum(broken.values()), "unique": len(broken),
                         "by_category": dict(bc), "items": b_items},
        "missing_fragments": {"occurrences": sum(frags.values()), "unique": len(frags),
                              "by_category": dict(fc), "items": f_items},
    }
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["broken_paths"]["by_category"], indent=2))
    print(json.dumps(report["missing_fragments"]["by_category"], indent=2))
    print("remaining broken unique:", len(broken), "fragments unique:", len(frags))


if __name__ == "__main__":
    main()
