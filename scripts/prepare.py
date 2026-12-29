#!/usr/bin/env python3
"""Incremental preparation for the Hugging Face documentation Nift migrations.

Pipeline:
  1. cached, dependency-indexed doc-builder MDX extraction (scripts/extract_worker.py)
  2. MDX -> static HTML body conversion (scripts/mdconvert.py)
  3. navigation, route contexts, Nift tracked registry and search records
"""
from __future__ import annotations

import argparse, concurrent.futures, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg
import mdconvert as mc

GEN = cfg.GENERATED
STATE = GEN / "state"
ROUTES_DIR = GEN / "data" / "routes"
BODIES_DIR = GEN / "bodies"
META_DIR = GEN / "meta"
NAV_DIR = GEN / "nav"
SEARCH_RECORDS = GEN / "search" / "records"
TRACKED = ROOT / ".nift" / "tracked.json"
MANIFEST_PATH = STATE / "manifest.json"
MANIFEST_VERSION = 3


def sha256_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, obj) -> bool:
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return write_bytes_if_changed(path, data)


def write_bytes_if_changed(path: Path, data: bytes) -> bool:
    if path.exists():
        try:
            if path.read_bytes() == data:
                return False
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return True


def write_if_changed(path: Path, text: str) -> bool:
    return write_bytes_if_changed(path, text.encode("utf-8"))


def converter_fingerprint() -> str:
    h = hashlib.sha256()
    h.update(b"hf-docs-converter-v1\0")
    for rel in ("scripts/mdconvert.py", "scripts/siteconfig.py", "requirements.txt"):
        fp = ROOT / rel
        if fp.is_file():
            h.update(rel.encode() + b"\0" + fp.read_bytes() + b"\0")
    h.update(cfg.BASE.encode() + b"\0" + cfg.VARIANT.encode() + b"\0")
    try:
        from importlib import metadata
        for dist in ("markdown", "pymdown-extensions", "Pygments", "PyYAML", "beautifulsoup4", "lxml"):
            try: v = metadata.version(dist)
            except Exception: v = "MISSING"
            h.update(dist.encode() + b"=" + v.encode() + b"\0")
    except Exception:
        pass
    return h.hexdigest()[:20]


def extraction_fingerprint(coll, lang) -> str:
    h = hashlib.sha256()
    h.update(f"hf-docs-extract-v1|{cfg.DOC_BUILDER_COMMIT}|{coll['key']}|{coll['commit']}|{coll['version']}|{lang}\0".encode())
    for rel in ("scripts/extract_worker.py", "scripts/siteconfig.py"):
        p = ROOT / rel
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()[:20]


def include_deps(page_file: Path, docs_dir: Path) -> dict[str, str]:
    try:
        text = page_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return {}
    deps = {}
    for m in re.finditer(r"<(?:include|literalinclude)>([\s\S]*?)</(?:include|literalinclude)>", text):
        raw = m.group(1).strip()
        try:
            info = json.loads(raw)
            rel = info.get("path")
            if rel:
                p = (page_file.parent / rel).resolve()
                try:
                    key = p.relative_to(docs_dir.resolve()).as_posix()
                except Exception:
                    key = str(p)
                if p.is_file():
                    deps[key] = sha256_file(p)
        except Exception:
            pass
    return deps


_FILE_HASH_CACHE: dict[str, str] = {}


def file_hashes_under(root: Path, rels) -> dict[str, str]:
    out = {}
    for rel in rels:
        p = Path(rel)
        fp = p if p.is_absolute() else root / p
        key = str(fp)
        if key in _FILE_HASH_CACHE:
            out[rel] = _FILE_HASH_CACHE[key]
            continue
        try:
            if fp.is_file():
                h = sha256_file(fp)
                _FILE_HASH_CACHE[key] = h
                out[rel] = h
        except Exception:
            pass
    return out


def ensure_extraction(coll, lang, manifest, force=False, report=None):
    key = coll["key"]
    docs_dir = cfg.docs_dir(coll, lang)
    state_path = GEN / "cache" / "state" / f"{key}-{lang}.json"
    raw_dir = GEN / "cache" / "raw" / key / lang
    mdx_dir = GEN / "cache" / "mdx" / key / lang
    worker = ROOT / "scripts" / "extract_worker.py"
    python = cfg.env_python(coll)
    workspace = cfg.src_workspace(coll)
    fp = extraction_fingerprint(coll, lang)
    state = load_json(state_path, None)
    old_pages = (state or {}).get("pages") or {}

    source_files = sorted(p for p in docs_dir.rglob("*") if p.is_file() and p.suffix in (".md", ".mdx", ".rst"))
    current = {}
    for p in source_files:
        rel = p.relative_to(docs_dir).as_posix()
        current[rel] = {"file": p, "hash": sha256_file(p), "extra": include_deps(p, docs_dir)}

    full = force or not state or state.get("fingerprint") != fp
    dirty = []
    removed = []
    if not full:
        old_by_doc = {meta.get("doc_rel"): rel for rel, meta in old_pages.items() if isinstance(meta, dict)}
        for rel, info in current.items():
            old_rel = old_by_doc.get(rel)
            meta = old_pages.get(old_rel) if old_rel else None
            if not meta:
                dirty.append(rel); continue
            if meta.get("doc_hash") != info["hash"]:
                dirty.append(rel); continue
            if (meta.get("extra_deps") or {}) != info["extra"]:
                dirty.append(rel); continue
            srcs = meta.get("source_files") or {}
            if srcs:
                now = file_hashes_under(workspace, srcs.keys())
                if now != srcs:
                    dirty.append(rel); continue
        current_doc_rels = set(current)
        for old_rel, meta in old_pages.items():
            if meta.get("doc_rel") not in current_doc_rels:
                removed.append(old_rel)
        # also detect pages whose output rel changed (renames)
        for rel, info in list(current.items()):
            if rel in dirty:
                continue

    t0 = time.perf_counter()
    summary = {"full": full, "extracted": 0, "resolved": 0, "removed": len(removed), "pages": len(old_pages)}
    called = False
    if full or dirty or removed:
        called = True
        args = [
            str(python), str(worker),
            "--docs-dir", str(docs_dir),
            "--package", coll["package"],
            "--repo-name", coll["src_repo"],
            "--version", coll["version"],
            "--language", lang,
            "--state", str(state_path),
            "--raw-dir", str(raw_dir),
            "--mdx-dir", str(mdx_dir),
            "--workspace", str(workspace),
            "--fingerprint", fp,
            "--dirty-json", json.dumps(dirty),
            "--removed-json", json.dumps(removed),
        ]
        if coll["is_python"]:
            args.append("--is-python")
        if full:
            args.append("--full")
        proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout[-2000:] + "\n" + proc.stderr[-4000:] + "\n")
            raise SystemExit(f"extraction failed for {key}/{lang}")
        try:
            summary = json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:
            summary = {"stdout": proc.stdout[-500:]}
        state = load_json(state_path, {})
        pages = state.get("pages") or {}
        # store extra dependency hashes for changed pages
        old_by_doc = {meta.get("doc_rel"): rel for rel, meta in (state.get("pages") or {}).items()}
        changed = False
        for rel, info in current.items():
            out_rel = old_by_doc.get(rel)
            # output rel mapping: use worker mapping if present; fallback doc_rel minus suffix
            if not out_rel:
                out_rel = os.path.splitext(rel)[0]
            meta = pages.get(out_rel)
            if meta and meta.get("extra_deps") != info["extra"]:
                meta["extra_deps"] = info["extra"]
                changed = True
        if changed:
            state_path.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    secs = round(time.perf_counter() - t0, 3)
    state = load_json(state_path, {})
    return {
        "pages": state.get("pages") or {},
        "anchors_mapping": state.get("anchors_mapping") or {},
        "seconds": secs if called else 0.0,
        "called": called,
        "summary": summary,
        "removed": removed,
        "dirty_source": dirty,
    }


def parse_nav(coll, lang, pages: dict):
    docs_dir = cfg.docs_dir(coll, lang)
    toc_path = docs_dir / "_toctree.yml"
    toc = []
    if toc_path.exists():
        import yaml
        try:
            toc = yaml.safe_load(toc_path.read_text(encoding="utf-8")) or []
        except Exception:
            toc = []
    # map source writable rel (without suffix) to output rel
    src_to_out = {}
    for out_rel, meta in pages.items():
        doc_rel = meta.get("doc_rel", "")
        src_to_out[os.path.splitext(doc_rel)[0]] = out_rel
    base_url = cfg.BASE.rstrip("/")
    items = []
    order = []
    seen = set()

    def emit_link(local, title, depth):
        out_rel = src_to_out.get(str(local))
        if out_rel is None:
            return
        if out_rel in seen:
            return
        seen.add(out_rel)
        href = base_url + cfg.route_for_page(coll, lang, out_rel)
        items.append({"kind": "link", "title": title or out_rel.rsplit("/", 1)[-1], "href": href, "depth": depth, "rel": out_rel})
        order.append({"rel": out_rel, "title": title or out_rel.rsplit("/", 1)[-1], "href": href})

    def walk(entries, depth):
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            local = entry.get("local")
            title = entry.get("title") or ""
            sections = entry.get("sections")
            if local:
                emit_link(local, title, depth)
            if entry.get("local_fw"):
                for fw, loc in entry["local_fw"].items():
                    emit_link(loc, title, depth)
            if sections:
                if not local:
                    items.append({"kind": "group", "title": title, "depth": depth, "collapsed": bool(entry.get("isExpanded") is False)})
                    walk(sections, depth + 1)
                else:
                    walk(sections, depth + 1)
            elif not local and title:
                items.append({"kind": "group", "title": title, "depth": depth})
    walk(toc, 0)
    nav = {"collection": coll["key"], "title": coll["title"], "version": coll["version"],
           "language": lang, "items": items, "order": order}
    return nav, order


def strip_html_tags(s: str) -> str:
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", s or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def description_from_mdx(mdx_text: str) -> str:
    m = re.search(r"withDescription\(metadata,\s*(\"(?:\\.|[^\"\\])*\")\)", mdx_text)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass
    # fallback: first paragraph after H1, plain text
    txt = re.sub(r"(?s)<script.*?</script>", "", mdx_text)
    txt = re.sub(r"(?s)<svelte:head>.*?</svelte:head>", "", txt)
    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
    lines = txt.splitlines()
    started = False; out = []
    for line in lines:
        if line.startswith("# "):
            started = True; continue
        if started:
            if line.startswith("#") and out:
                break
            if line.strip():
                out.append(line.strip())
            if len(" ".join(out)) > 180:
                break
    return re.sub(r"[`*_\[\]<>{}+#]", "", " ".join(out)).strip()[:300]


ROUTE_SET: set[str] = set()


def _init_routes(routes):
    ROUTE_SET.clear()
    ROUTE_SET.update(routes)


def convert_page(coll, lang, out_rel, pages_meta, mdx_path: Path, meta_path: Path, body_path: Path):
    mdx_text = mdx_path.read_text(encoding="utf-8")
    route = cfg.route_for_page(coll, lang, out_rel)
    ctx = mc.PageContext(route=route, base=cfg.BASE.rstrip("/"), package=coll["site_package"],
                         version=coll["version"], language=lang, variant=cfg.VARIANT, route_set=set(ROUTE_SET) or None)
    conv = mc.Converter(ctx)
    body = conv.convert_body(mdx_text)
    headings = ctx.headings
    title = ""
    for h in headings:
        if h["depth"] == 1:
            title = h["text"].strip(); break
    if not title:
        title = pages_meta.get("title") or out_rel.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").title()
    desc = description_from_mdx(mdx_text)
    toc = [{"depth": h["depth"], "id": h["id"], "text": h["text"]} for h in headings if 2 <= h["depth"] <= 4]
    symbols = []
    for s in conv.symbols:
        params = []
        for p in s.get("parameters") or []:
            params.append({"name": p.get("name", ""), "val": p.get("val", "")})
        symbols.append({
            "name": s.get("name", ""), "anchor": s.get("anchor", ""),
            "source": s.get("source"), "kind": "class" if s.get("is_class") else ("property" if s.get("is_property") else "function"),
            "parameters": params, "parameter_descriptions": s.get("parameter_descriptions") or [],
            "return_type": s.get("return_type", ""), "raises": s.get("raises", ""),
        })
    plain = strip_html_tags(body)
    layout = "api" if (symbols or any(seg in out_rel.split("/") for seg in ("package_reference", "model_doc", "main_classes", "api"))) else "docs"
    doc_repo_path = coll["docs_rel"].format(lang=lang) if "{lang}" in coll["docs_rel"] else coll["docs_rel"]
    source_rel = pages_meta.get("doc_rel", "")
    source_url = f"https://github.com/{coll['repo']}/blob/{coll['commit']}/{doc_repo_path}/{source_rel}"
    meta = {
        "name": out_rel, "collection": coll["key"], "site_package": coll["site_package"],
        "version": coll["version"], "lang": lang, "title": title, "description": desc,
        "headings": headings, "toc": toc, "symbols": symbols, "layout": layout,
        "has_mermaid": ctx.has_mermaid, "has_math": ctx.has_math,
        "source_rel": source_rel, "source_url": source_url,
        "plain_text": plain[:60000],
    }
    write_if_changed(body_path, body)
    save_json(meta_path, meta)
    return meta, body, mdx_text


def page_context(coll, lang, out_rel, meta, pages_all, nav_file, prev_link, next_link, languages, collections, base):
    route = cfg.route_for_page(coll, lang, out_rel)
    href = base.rstrip("/") + route
    name = cfg.tracked_name(coll, lang, out_rel)
    ui = cfg.UI.get(lang, cfg.UI["en"])
    canonical = cfg.SITE_ORIGIN.rstrip("/") + href
    # language alternates / selector
    lang_links = []
    for l in coll["languages"]:
        if l == lang:
            href_l = href
        elif out_rel in pages_all.get(l, {}):
            href_l = base.rstrip("/") + cfg.route_for_page(coll, l, out_rel)
        else:
            href_l = base.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{l}/"
        lang_links.append({"lang": l, "label": cfg.LANG_LABELS.get(l, l), "href": href_l, "current": l == lang})
    col_links = []
    for c in collections:
        if c["key"] == coll["key"]:
            continue
        col_links.append({"key": c["key"], "title": c["title"], "href": base.rstrip("/") + f"/docs/{c['site_package']}/{c['version']}/en/"})
    return {
        "name": name, "page": name, "collection": coll["key"], "collection_title": coll["title"],
        "site_package": coll["site_package"], "version": coll["version"], "lang": lang,
        "title": meta["title"], "description": meta.get("description", ""),
        "route": route, "href": href, "canonical": canonical,
        "layout": meta.get("layout", "docs"), "toc": meta.get("toc") or [],
        "symbol_count": len(meta.get("symbols") or []),
        "body_file": f"generated/bodies/{name}.html",
        "meta_file": f"generated/meta/{name}.json",
        "nav_file": nav_file, "prev": prev_link, "next": next_link,
        "languages": lang_links, "other_collections": col_links,
        "home_href": base.rstrip("/") + "/",
        "has_mermaid": bool(meta.get("has_mermaid")), "has_math": bool(meta.get("has_math")),
        "ui": ui, "variant": cfg.VARIANT, "collection_root": base.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{lang}/",
        "source_url": meta.get("source_url", ""), "base": base,
        "site_title": cfg.SITE_TITLE, "site_subtitle": cfg.SITE_SUBTITLE,
        "origin": cfg.SITE_ORIGIN, "rel": meta.get("name", ""),
        "repo": coll["repo"], "repo_url": "https://github.com/" + coll["repo"],
        "license": coll["license"], "version": coll["version"],
    }


def make_home_context(manifest, base):
    cards = []
    for c in cfg.COLLECTIONS:
        langs = c["languages"]
        count = 0
        syms = 0
        for l in langs:
            pages = manifest.get("collection_pages", {}).get(f"{c['key']}-{l}", {})
            count += len(pages)
            syms += sum(p.get("symbols", 0) for p in pages.values())
        cards.append({
            "key": c["key"], "title": c["title"], "repo": c["repo"], "commit": c["commit"],
            "license": c["license"], "pages": count, "symbols": syms,
            "href": base.rstrip("/") + f"/docs/{c['site_package']}/{c['version']}/{langs[0]}/",
            "languages": [{"label": cfg.LANG_LABELS.get(l, l), "href": base.rstrip("/") + f"/docs/{c['site_package']}/{c['version']}/{l}/", "lang": l} for l in langs],
        })
    return {
        "name": "index", "page": "index", "title": cfg.SITE_TITLE, "description": "Unofficial Nift migration experiment for Hugging Face documentation.",
        "href": base.rstrip("/") + "/", "canonical": cfg.SITE_ORIGIN.rstrip("/") + base.rstrip("/") + "/",
        "cards": cards, "ui": cfg.UI["en"], "base": base, "variant": cfg.VARIANT,
        "site_title": cfg.SITE_TITLE, "site_subtitle": cfg.SITE_SUBTITLE,
        "origin": cfg.SITE_ORIGIN, "source_url": "https://github.com/huggingface/doc-builder",
        "total_pages": sum(c["pages"] for c in cards), "total_symbols": sum(c["symbols"] for c in cards),
    }


def write_site_assets():
    assets_dir = cfg.ROOT / "public" / "assets"
    def url(rel, vendor=False):
        p = assets_dir / ("vendor/" + rel if vendor else rel)
        prefix = cfg.BASE.rstrip("/") + ("/assets/vendor/" if vendor else "/assets/")
        if not p.is_file():
            return prefix + rel
        v = sha256_file(p)[:10]
        return prefix + rel + "?v=" + v
    assets = {
        "css_url": url("site.css"),
        "js_url": url("site.js"),
        "katex_css_url": url("katex.min.css", True),
        "katex_js_url": url("katex.min.js", True),
        "mermaid_js_url": url("mermaid.min.js", True),
    }
    site = {
        "title": cfg.SITE_TITLE, "subtitle": cfg.SITE_SUBTITLE,
        "base": cfg.BASE, "origin": cfg.SITE_ORIGIN,
        "nift_version": cfg.NIFT_VERSION, "doc_builder_commit": cfg.DOC_BUILDER_COMMIT,
        "variant": cfg.VARIANT,
    }
    save_json(GEN / "site" / "site.json", site)
    save_json(GEN / "site" / "assets.json", assets)


def _convert_task(task):
    coll, lang, out_rel, pmeta, mdx_path, meta_path, body_path = task
    meta, body, mdx_text = convert_page(coll, lang, out_rel, pmeta, mdx_path, meta_path, body_path)
    return meta.get("title", ""), len(meta.get("symbols") or [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--full-extract", action="store_true")
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--report", default=str(STATE / "prepare-report.json"))
    ap.add_argument("--only", default="", help="collection[:lang] debug subset")
    ap.add_argument("--workers", type=int, default=0, help="parallel conversion workers (0=auto)")
    args = ap.parse_args()
    t_all = time.perf_counter()
    conv_fp = converter_fingerprint()
    manifest = load_json(MANIFEST_PATH, {})
    if manifest.get("version") != MANIFEST_VERSION:
        manifest = {"version": MANIFEST_VERSION, "pages": {}, "collection_pages": {}, "nav_hashes": {}, "converter_fp": conv_fp}
    manifest.setdefault("pages", {})
    manifest.setdefault("collection_pages", {})
    manifest.setdefault("nav_hashes", {})
    pages_manifest = manifest["pages"]
    base = cfg.BASE

    report = {
        "collection": {}, "pages_converted": 0, "extraction_seconds": 0.0,
        "conversion_seconds": 0.0, "nav_seconds": 0.0, "context_seconds": 0.0,
        "search_record_seconds": 0.0, "tracked_changed": False,
        "removed_pages": [], "new_pages": [], "changed_pages": [],
    }
    extracted = {}
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            if args.only:
                if args.only not in (coll["key"], f"{coll['key']}:{lang}"):
                    continue
            ex = ensure_extraction(coll, lang, manifest, force=args.full_extract)
            extracted[(coll["key"], lang)] = (coll, lang, ex)
            report["extraction_seconds"] += ex["seconds"]
            report["collection"][f"{coll['key']}/{lang}"] = {
                "pages": len(ex["pages"]), "extraction_seconds": ex["seconds"],
                "called": ex["called"], "summary": ex["summary"],
            }

    # current page metadata (we may only update found pages)
    # 1. convert changed/new pages (parallel over independent pages)
    all_page_keys = {}  # (key, lang) -> set(out_rel)
    route_set = set()
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            ex = extracted.get((coll["key"], lang))
            rels = set(ex[2]["pages"]) if ex else set(manifest["collection_pages"].get(f"{coll['key']}-{lang}", {}))
            for rel in rels:
                route_set.add(cfg.route_for_page(coll, lang, rel))
    ROUTE_SET.clear(); ROUTE_SET.update(route_set)
    page_meta_cache = {}
    t_conv = time.perf_counter()
    conv_tasks = []
    prep_by_kl = {}
    for (key, lang), (coll, _lang, ex) in extracted.items():
        pages = ex["pages"]
        all_page_keys[(key, lang)] = set(pages)
        removed = []
        old_for_set = manifest["collection_pages"].get(f"{key}-{lang}", {})
        for old_rel in list(old_for_set):
            if old_rel not in pages:
                removed.append(old_rel)
        page_infos = []
        for out_rel, pmeta in sorted(pages.items()):
            mdx_path = GEN / "cache" / "mdx" / key / lang / (out_rel + ".mdx")
            if not mdx_path.exists():
                raise SystemExit(f"missing cached MDX: {mdx_path}")
            mdx_hash = sha256_file(mdx_path)
            name = cfg.tracked_name(coll, lang, out_rel)
            body_path = BODIES_DIR / (name + ".html")
            meta_path = META_DIR / (name + ".json")
            old_m = pages_manifest.get(name)
            need_convert = args.force or not old_m or old_m.get("mdx_hash") != mdx_hash \
                or old_m.get("converter_fp") != conv_fp or not body_path.exists() or not meta_path.exists()
            page_infos.append((out_rel, pmeta, name, mdx_path, meta_path, body_path, mdx_hash, old_m, need_convert))
            if need_convert:
                conv_tasks.append((coll, lang, out_rel, pmeta, mdx_path, meta_path, body_path))
        prep_by_kl[(key, lang)] = (coll, pages, removed, old_for_set, page_infos)

    conv_results = {}
    if conv_tasks:
        workers = args.workers if args.workers else max(1, min(8, os.cpu_count() or 1))
        if workers <= 1 or len(conv_tasks) == 1:
            for task in conv_tasks:
                conv_results[(task[0]["key"], task[1], task[2])] = _convert_task(task)
        else:
            with concurrent.futures.ProcessPoolExecutor(max_workers=workers, initializer=_init_routes, initargs=(route_set,)) as pool:
                for task, res in zip(conv_tasks, pool.map(_convert_task, conv_tasks, chunksize=2)):
                    conv_results[(task[0]["key"], task[1], task[2])] = res

    for (key, lang), (coll, pages, removed, old_for_set, page_infos) in prep_by_kl.items():
        page_summary = {}
        for (out_rel, pmeta, name, mdx_path, meta_path, body_path, mdx_hash, old_m, need_convert) in page_infos:
            if need_convert:
                title, sym_count = conv_results.get((key, lang, out_rel), ("", 0))
                pages_manifest[name] = {
                    **(old_m or {}), "name": name, "collection": key, "lang": lang, "rel": out_rel,
                    "mdx_hash": mdx_hash, "converter_fp": conv_fp, "meta_hash": sha256_file(meta_path),
                    "title": title,
                }
                report["pages_converted"] += 1
                if not old_m:
                    report["new_pages"].append(name)
                else:
                    report["changed_pages"].append(name)
                page_summary[out_rel] = {"title": title, "symbols": sym_count}
            else:
                meta = load_json(meta_path, None)
                if meta is None:
                    meta, body, mdx_text = convert_page(coll, lang, out_rel, pmeta, mdx_path, meta_path, body_path)
                    pages_manifest[name].update({"mdx_hash": mdx_hash, "converter_fp": conv_fp,
                                                 "meta_hash": sha256_file(meta_path), "title": meta["title"]})
                    report["pages_converted"] += 1
                page_meta_cache[(key, lang, out_rel)] = meta
                page_summary[out_rel] = {"title": meta.get("title", ""), "symbols": len(meta.get("symbols") or [])}
        # remove deleted page artifacts
        for rel in removed:
            name = cfg.tracked_name(coll, lang, rel)
            report["removed_pages"].append(name)
            for p in (BODIES_DIR / (name + ".html"), META_DIR / (name + ".json"), ROUTES_DIR / (name + ".json")):
                if p.exists():
                    p.unlink()
            pages_manifest.pop(name, None)
            old_for_set.pop(rel, None)
            old_records = load_json(SEARCH_RECORDS / f"{key}-{lang}.json", {})
            if old_records.pop(name, None) is not None:
                save_json(SEARCH_RECORDS / f"{key}-{lang}.json", old_records)
        manifest["collection_pages"][f"{key}-{lang}"] = {
            rel: page_summary.get(rel, {"title": "", "symbols": 0}) for rel in sorted(pages)
        }
    report["conversion_seconds"] = round(time.perf_counter() - t_conv, 3)

    # 2. navigation and contexts (all collections that were processed)
    t_nav = time.perf_counter()
    nav_changed_keys = set()
    orders = {}
    for (key, lang), (coll, _lang, ex) in extracted.items():
        pages = ex["pages"]
        nav, order = parse_nav(coll, lang, pages)
        nav_path = NAV_DIR / f"{key}-{lang}.json"
        changed = save_json(nav_path, nav)
        nkey = f"{key}-{lang}"
        orders[(key, lang)] = order
        if changed or manifest["nav_hashes"].get(nkey) is None:
            nav_changed_keys.add((key, lang))
        manifest["nav_hashes"][nkey] = sha256_text(json.dumps(nav, ensure_ascii=False, separators=(",", ":")))
    report["nav_seconds"] = round(time.perf_counter() - t_nav, 3)

    # Build maps for prev/next and languages across processed collections
    page_rels_by_key_lang = {kl: set(ex["pages"]) for kl, (c, l, ex) in extracted.items()}
    # include all existing collection pages for language selectors when subset run
    for cl in manifest["collection_pages"]:
        if "-" in cl:
            k, l = cl.rsplit("-", 1)
            if (k, l) not in page_rels_by_key_lang:
                page_rels_by_key_lang[(k, l)] = set(manifest["collection_pages"][cl])

    t_ctx = time.perf_counter()
    new_tracked_entries = {}
    search_updates = {}
    for (key, lang), (coll, _lang, ex) in extracted.items():
        order = orders.get((key, lang)) or []
        idx = {item["rel"]: i for i, item in enumerate(order)}
        order_hrefs = {item["rel"]: item["href"] for item in order}
        nav_file = f"generated/nav/{key}-{lang}.json"
        records_path = SEARCH_RECORDS / f"{key}-{lang}.json"
        records = load_json(records_path, {})
        for out_rel, pmeta in sorted(ex["pages"].items()):
            name = cfg.tracked_name(coll, lang, out_rel)
            meta = page_meta_cache.get((key, lang, out_rel))
            meta_path = META_DIR / (name + ".json")
            if meta is None:
                meta = load_json(meta_path, None)
            if meta is None:
                raise SystemExit(f"missing meta for {name}")
            i = idx.get(out_rel)
            prev_link = None; next_link = None
            if i is not None:
                if i > 0:
                    o = order[i - 1]
                    prev_link = {"title": o["title"], "href": o["href"]}
                if i + 1 < len(order):
                    o = order[i + 1]
                    next_link = {"title": o["title"], "href": o["href"]}
            pages_all = {l: page_rels_by_key_lang.get((key, l), set()) for l in coll["languages"]}
            ctx_data = page_context(coll, lang, out_rel, meta, pages_all, nav_file, prev_link, next_link, coll["languages"], cfg.COLLECTIONS, base)
            body_text = (BODIES_DIR / (name + ".html")).read_text(encoding="utf-8")
            if cfg.VARIANT == "agent":
                body_text = re.sub(r">\s+<", "><", body_text).strip()
            ctx_data["body"] = body_text
            ctx_path = ROUTES_DIR / (name + ".json")
            old_ctx = load_json(ctx_path, None)
            ctx_hash = sha256_text(json.dumps(ctx_data, ensure_ascii=False, separators=(",", ":")))
            ctx_changed = old_ctx != ctx_data
            if ctx_changed:
                save_json(ctx_path, ctx_data)
            pm = pages_manifest.get(name, {})
            pm.update({"collection": key, "lang": lang, "rel": out_rel, "title": meta["title"],
                       "description": meta.get("description", ""), "href": ctx_data["href"],
                       "route": ctx_data["route"], "site_package": coll["site_package"],
                       "version": coll["version"]})
            if pm.get("context_hash") != ctx_hash:
                pm["context_hash"] = ctx_hash
            pages_manifest[name] = pm
            # tracked entry title (may change if nav changed title? use meta title)
            new_tracked_entries[name] = {"name": name, "title": meta["title"], "template": cfg.PAGE_TEMPLATE}
            # search record
            rec = {
                "t": meta["title"], "u": ctx_data["href"], "c": coll["key"], "l": lang,
                "h": [h["text"] for h in (meta.get("toc") or [])],
                "a": [s["name"] for s in (meta.get("symbols") or [])],
                "x": meta.get("plain_text", ""),
            }
            old_rec = records.get(name)
            rec_hash = sha256_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
            if old_rec is None or pm.get("search_hash") != rec_hash or pm.get("meta_hash") != sha256_file(meta_path):
                records[name] = rec
                pm["search_hash"] = rec_hash
                pages_manifest[name] = pm
                search_updates.setdefault(f"{key}-{lang}", 0)
                search_updates[f"{key}-{lang}"] += 1
        if records:
            save_json(records_path, records)
    report["context_seconds"] = round(time.perf_counter() - t_ctx, 3)

    write_site_assets()
    # 3. regenerate tracked.json (merge only processed collections if --only; else complete)
    tracked_entries = list(new_tracked_entries.values())
    if args.only:
        old_tracked = load_json(TRACKED, {}).get("tracked", [])
        keep = [e for e in old_tracked if e["name"] != "index" and not any(e["name"].startswith(cfg.tracked_name(c, l, "").rsplit("/", 1)[0] + "/") for c in cfg.COLLECTIONS for l in c["languages"] if (args.only in (c["key"], f"{c['key']}:{l}")))]
        tracked_entries = keep + tracked_entries
    # home page context/tracked
    home_ctx = make_home_context(manifest, base)
    save_json(ROUTES_DIR / "index.json", home_ctx)
    tracked_entries.append({"name": "index", "title": cfg.SITE_TITLE, "template": cfg.HOME_TEMPLATE})
    tracked_entries.sort(key=lambda e: e["name"])
    track_obj = {"tracked": tracked_entries}
    old_tracked_obj = load_json(TRACKED, {})
    if old_tracked_obj != track_obj:
        save_json(TRACKED, track_obj)
        report["tracked_changed"] = True

    manifest["converter_fp"] = conv_fp
    manifest["base"] = base
    save_json(MANIFEST_PATH, manifest)
    report["total_seconds"] = round(time.perf_counter() - t_all, 3)
    report["pages_total"] = len(pages_manifest)
    report["search_updates"] = search_updates
    report["collections_total"] = {k: len(v) for k, v in manifest.get("collection_pages", {}).items()}
    save_json(Path(args.report), report)
    if args.profile or True:
        print(json.dumps({k: report[k] for k in ("pages_converted", "extraction_seconds", "conversion_seconds", "nav_seconds", "context_seconds", "total_seconds", "pages_total")}))


if __name__ == "__main__":
    main()
