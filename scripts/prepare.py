#!/usr/bin/env python3
"""Incremental preparation for the Hugging Face documentation Nift migrations.

Pipeline:
  1. cached, dependency-indexed doc-builder MDX extraction (scripts/extract_worker.py)
  2. MDX -> static HTML body conversion (scripts/mdconvert.py)
  3. navigation, route contexts, Nift tracked registry and search records
"""
from __future__ import annotations

import argparse, ast, concurrent.futures, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

mc = None


def get_mc():
    global mc
    if mc is None:
        import mdconvert as _mc
        mc = _mc
    return mc

GEN = cfg.GENERATED
STATE = GEN / "state"
ROUTES_DIR = GEN / "data" / "routes"
BODIES_DIR = GEN / "bodies"
META_DIR = GEN / "meta"
NAV_DIR = GEN / "nav"
SEARCH_RECORDS = GEN / "search" / "records"
PUBLIC_NAV_DIR = cfg.PUBLIC / "nav"
TRACKED = ROOT / ".nift" / "tracked.json"
MANIFEST_PATH = STATE / "manifest.json"
MANIFEST_VERSION = 4
CTX_VERSION = 2
SEARCH_SHARDS = 8


def sha256_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def search_shard_index(name: str, count: int = SEARCH_SHARDS) -> int:
    return int(hashlib.md5(name.encode("utf-8")).hexdigest()[:8], 16) % count


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_STAT_HASH_CACHE: dict = {}
_VERIFY_HASHES = False


def quick_sha256_file(p: Path) -> str:
    if _VERIFY_HASHES:
        return sha256_file(p)
    try:
        key = str(p)
        st = os.stat(key)
        old = _STAT_HASH_CACHE.get(key)
        if old and old[0] == st.st_size and old[1] == st.st_mtime_ns:
            return old[2]
        h = sha256_file(Path(key))
        _STAT_HASH_CACHE[key] = [st.st_size, st.st_mtime_ns, h]
        return h
    except OSError:
        return sha256_file(p)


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


FEATURE_METHODS = {
    "docstring": ("render_docstring", "_render_param_section", "_render_params_sig"),
    "tip": ("render_tip_component",),
    "code": ("render_fence", "render_plain_code"),
    "links": ("resolve_url", "rewrite_urls"),
}


def converter_fingerprints() -> dict:
    """Compute a stable base fingerprint plus feature-scoped fingerprints.

    Mapped component methods are excluded from the base so a change confined to
    one component only re-converts pages that use that feature. Any other code
    change in mdconvert.py updates the base fingerprint and conservatively
    invalidates all converted pages.
    """
    src = (ROOT / "scripts" / "mdconvert.py").read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src)
    methods = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "Converter":
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef):
                    methods[fn.name] = (fn.lineno, fn.end_lineno)
    mapped_lines = set()
    method_source = {}
    for fn_name, (lo, hi) in methods.items():
        method_source[fn_name] = "\n".join(lines[lo - 1:hi])
    features = {}
    for feat, names in FEATURE_METHODS.items():
        h = hashlib.sha256()
        for name in names:
            if name in method_source:
                mapped = methods[name]
                for i in range(mapped[0] - 1, mapped[1]):
                    mapped_lines.add(i)
                h.update(name.encode() + b"\0" + method_source[name].encode() + b"\0")
        features[feat] = h.hexdigest()[:20]
    h = hashlib.sha256()
    h.update(b"hf-docs-converter-v2\0")
    for i, line in enumerate(lines):
        if i not in mapped_lines:
            h.update(line.encode() + b"\n")
    for rel in ("scripts/siteconfig.py", "requirements.txt"):
        fp = ROOT / rel
        if fp.is_file():
            h.update(rel.encode() + b"\0" + fp.read_bytes() + b"\0")
    h.update(cfg.BASE.encode() + b"\0" + cfg.VARIANT.encode() + b"\0")
    try:
        from importlib import metadata
        for dist in ("markdown", "pymdown-extensions", "Pygments", "PyYAML", "beautifulsoup4", "lxml"):
            try:
                v = metadata.version(dist)
            except Exception:
                v = "MISSING"
            h.update(dist.encode() + b"=" + v.encode() + b"\0")
    except Exception:
        pass
    base = h.hexdigest()[:20]
    combined = hashlib.sha256((base + "|" + "|".join(f"{k}:{v}" for k, v in sorted(features.items()))).encode()).hexdigest()[:20]
    return {"base": base, "features": features, "combined": combined}


def converter_fingerprint() -> str:
    return converter_fingerprints()["combined"]


FEATURE_PATTERNS = {
    "docstring": lambda t: "<Docstring" in t,
    "tip": lambda t: "<Tip" in t or bool(re.search(r"(?m)^>\s*\[!(?:NOTE|TIP|IMPORTANT|WARNING|CAUTION)", t)),
    "code": lambda t: "```" in t or "~~~" in t,
    "links": lambda t: "](" in t or "href=" in t or "src=" in t,
}


def mdx_features(text: str) -> list[str]:
    return [name for name, fn in FEATURE_PATTERNS.items() if fn(text)]


def feature_fp(features: list[str], fps: dict) -> str:
    parts = [fps["base"]] + [f"{f}:{fps['features'].get(f, '')}" for f in sorted(features)]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:20]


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
                    deps[key] = quick_sha256_file(p)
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
                h = quick_sha256_file(fp)
                _FILE_HASH_CACHE[key] = h
                out[rel] = h
        except Exception:
            pass
    return out


def _daemon_endpoint(python) -> tuple[str, str]:
    key = hashlib.sha1((str(ROOT) + "|" + str(python)).encode()).hexdigest()[:12]
    sock = f"/tmp/hf-extract-{key}.sock"
    return sock, sock + ".pid"


def _stop_daemon(python):
    sock, pidp = _daemon_endpoint(python)
    try:
        pid = int(Path(pidp).read_text().strip())
        os.kill(pid, 15)
        for _ in range(50):
            try:
                os.kill(pid, 0)
                time.sleep(0.02)
            except OSError:
                break
    except Exception:
        pass
    for p in (sock, pidp):
        try:
            Path(p).unlink()
        except OSError:
            pass


def _daemon_request(python, package, is_python, args, restart=False):
    sock_path, pidp = _daemon_endpoint(python)
    if restart:
        _stop_daemon(python)
    import socket as _socket
    def connect():
        s = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        s.settimeout(120)
        s.connect(sock_path)
        return s
    conn = None
    try:
        conn = connect()
    except OSError:
        log = open(str(sock_path) + ".log", "ab")
        cmd = [str(python), str(ROOT / "scripts" / "extract_daemon.py"),
               "--socket", sock_path, "--package", package, "--cwd", str(ROOT)]
        if is_python:
            cmd.append("--is-python")
        subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        for _ in range(600):
            try:
                conn = connect()
                break
            except OSError:
                if Path(pidp).exists():
                    try:
                        pid = int(Path(pidp).read_text().strip())
                        os.kill(pid, 0)
                    except OSError:
                        pass
                time.sleep(0.1)
    if conn is None:
        return None
    try:
        msg = json.dumps({"args": args}) + "\n"
        conn.sendall(msg.encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.split(b"\n", 1)[0].decode("utf-8")) if buf else None
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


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
    old_by_doc_meta = {meta.get("doc_rel"): meta for meta in old_pages.values() if isinstance(meta, dict)}
    current = {}
    for p in source_files:
        rel = p.relative_to(docs_dir).as_posix()
        h = quick_sha256_file(p)
        old_meta = old_by_doc_meta.get(rel)
        extra = old_meta.get("extra_deps") or {} if (old_meta and old_meta.get("doc_hash") == h) else include_deps(p, docs_dir)
        current[rel] = {"file": p, "hash": h, "extra": extra}

    full = force or not state or state.get("fingerprint") != fp
    source_changed = False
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
                    dirty.append(rel); source_changed = True; continue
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
        resp = None
        try:
            resp = _daemon_request(str(python), coll["package"], coll["is_python"], args[2:], restart=(full or source_changed))
        except Exception:
            resp = None
        if resp is None:
            proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
            rc = proc.returncode
            out_text = proc.stdout + proc.stderr
        else:
            rc = resp.get("returncode", 1)
            out_text = (resp.get("stdout") or "") + (resp.get("stderr") or "")
        if rc != 0:
            sys.stderr.write(out_text[-5000:] + "\n")
            raise SystemExit(f"extraction failed for {key}/{lang}")
        try:
            summary = json.loads(out_text.strip().splitlines()[-1])
        except Exception:
            summary = {"stdout": out_text[-500:]}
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


REDIRECT_MAPS: dict = {}
REDIRECT_MAPS_EN: dict = {}


def load_redirect_map(docs_dir: Path) -> dict:
    p = docs_dir / "_redirects.yml"
    if not p.is_file():
        return {}
    try:
        import yaml
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict):
            return {str(k).strip().lstrip("/"): str(v).strip().lstrip("/") if not str(v).strip().startswith("#") else str(v).strip() for k, v in data.items() if isinstance(k, (str, int)) and isinstance(v, str)}
    except Exception:
        pass
    return {}


ROUTE_SET: set[str] = set()


def _init_routes(routes):
    ROUTE_SET.clear()
    ROUTE_SET.update(routes)


def convert_page(coll, lang, out_rel, pages_meta, mdx_path: Path, meta_path: Path, body_path: Path):
    mc = get_mc()
    mdx_text = mdx_path.read_text(encoding="utf-8")
    route = cfg.route_for_page(coll, lang, out_rel)
    ctx = mc.PageContext(route=route, base=cfg.BASE.rstrip("/"), package=coll["site_package"],
                         version=coll["version"], language=lang, variant=cfg.VARIANT, route_set=set(ROUTE_SET) or None,
                         redirects=REDIRECT_MAPS.get((coll["key"], lang), {}),
                         redirects_en=REDIRECT_MAPS_EN.get((coll["key"], lang), {}))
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
        "nav_file": nav_file, "nav_url": base.rstrip("/") + f"/nav/{coll['key']}-{lang}.json", "prev": prev_link, "next": next_link,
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
    return meta.get("title", ""), len(meta.get("symbols") or []), mdx_features(mdx_text)


FAST_INDEX_PATH = STATE / "prepare-index.json"


def _fast_signature(fps: dict) -> str:
    h = hashlib.sha256()
    h.update(f"prepare-fast-v3|{MANIFEST_VERSION}|{fps['combined']}|{cfg.BASE}|{cfg.VARIANT}\0".encode())
    for rel in ("scripts/prepare.py", "scripts/extract_worker.py", "scripts/siteconfig.py",
                "scripts/mdconvert.py", "requirements.txt", ".nift/config.json"):
        fp = ROOT / rel
        if fp.is_file():
            h.update(rel.encode() + b"\0" + fp.read_bytes() + b"\0")
    return h.hexdigest()[:24]


def _docs_paths_for(coll, lang) -> list[str]:
    out = []
    d = cfg.docs_dir(coll, lang)
    if d.exists():
        for p in d.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix.lower() in (
                ".md", ".mdx", ".rst", ".yml", ".yaml", ".py", ".json", ".txt", ".html"):
                out.append(str(p))
    return sorted(out)


def _docs_input_paths() -> set[str]:
    out = set()
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            out.update(_docs_paths_for(coll, lang))
    return out


def _group_input_paths(coll, lang) -> list[str]:
    d = cfg.docs_dir(coll, lang)
    paths = set(_docs_paths_for(coll, lang))
    state = load_json(GEN / "cache" / "state" / f"{coll['key']}-{lang}.json", {})
    for meta in (state.get("pages") or {}).values():
        for dep in (meta.get("source_files") or {}):
            p = Path(dep)
            if not p.is_absolute():
                p = cfg.src_workspace(coll) / p
            try:
                if p.is_file():
                    paths.add(str(p))
            except OSError:
                pass
        for dep in (meta.get("extra_deps") or {}):
            p = Path(dep)
            if not p.is_absolute():
                p = d / p
            try:
                if p.is_file():
                    paths.add(str(p))
            except OSError:
                pass
    extdir = ROOT / "upstream" / "external-objects-inv"
    if extdir.exists():
        for p in extdir.glob("*.json"):
            paths.add(str(p))
    return sorted(paths)


def _collect_input_stats(old_files=None):
    old_files = old_files or {}
    files = {}
    groups = {}
    def add(p: Path):
        try:
            if not p.is_file():
                return
            key = str(p)
            st = os.stat(key)
            old = old_files.get(key)
            if old and old[0] == st.st_size and old[1] == st.st_mtime_ns:
                h = old[2]
            else:
                h = sha256_file(Path(key))
            files[key] = [st.st_size, st.st_mtime_ns, h]
        except OSError:
            pass
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            key = f"{coll['key']}-{lang}"
            paths = _group_input_paths(coll, lang)
            for path in paths:
                add(Path(path))
            groups[key] = {"paths": paths, "extract_fp": extraction_fingerprint(coll, lang),
                           "docs": _docs_paths_for(coll, lang)}
    for rel in ("scripts/prepare.py", "scripts/extract_worker.py", "scripts/siteconfig.py",
                "scripts/mdconvert.py", "requirements.txt", ".nift/config.json",
                "public/assets/site.css", "public/assets/site.js", "public/assets/favicon.svg"):
        add(ROOT / rel)
    extdir = ROOT / "upstream" / "external-objects-inv"
    if extdir.exists():
        for p in extdir.glob("*.json"):
            add(p)
    return files, groups


def _expected_outputs(manifest: dict) -> list[str]:
    outs = [GEN / "state" / "manifest.json", TRACKED, GEN / "site" / "site.json",
            GEN / "site" / "assets.json", ROUTES_DIR / "index.json"]
    for name in manifest.get("pages") or {}:
        outs += [BODIES_DIR / (name + ".html"), META_DIR / (name + ".json"), ROUTES_DIR / (name + ".json")]
    for kl in manifest.get("nav_hashes") or {}:
        outs.append(NAV_DIR / (kl + ".json"))
        outs.append(PUBLIC_NAV_DIR / (kl + ".json"))
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            outs.append(GEN / "cache" / "state" / f"{coll['key']}-{lang}.json")
    if SEARCH_RECORDS.exists():
        outs.extend(SEARCH_RECORDS.rglob("*.json"))
    return [str(p.relative_to(ROOT)) for p in outs if str(p).startswith(str(ROOT))]


def _save_fast_index(fps: dict, manifest: dict):
    old_idx = load_json(FAST_INDEX_PATH, None)
    old_files = (old_idx or {}).get("files") or {}
    stats, groups = _collect_input_stats(old_files)
    idx = {
        "signature": _fast_signature(fps),
        "docs_files": sorted(_docs_input_paths()),
        "files": stats,
        "groups": groups,
        "outputs": _expected_outputs(manifest),
        "pages_total": len(manifest.get("pages") or {}),
        "collections_total": {k: len(v) for k, v in (manifest.get("collection_pages") or {}).items()},
    }
    save_json(FAST_INDEX_PATH, idx)


def _unchanged_groups(old_idx) -> set[tuple[str, str]]:
    unchanged = set()
    if not old_idx:
        return unchanged
    groups = old_idx.get("groups") or {}
    files = old_idx.get("files") or {}
    if not groups:
        return unchanged
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            kl = f"{coll['key']}-{lang}"
            g = groups.get(kl)
            if not g:
                continue
            if _docs_paths_for(coll, lang) != (g.get("docs") or []):
                continue
            if extraction_fingerprint(coll, lang) != g.get("extract_fp"):
                continue
            ok = True
            for path in g.get("paths") or []:
                ent = files.get(path)
                if not ent:
                    ok = False; break
                try:
                    st = os.stat(path)
                except OSError:
                    ok = False; break
                if st.st_size != ent[0] or st.st_mtime_ns != ent[1]:
                    ok = False; break
            if ok:
                unchanged.add((coll["key"], lang))
    return unchanged


def _try_fast_noop(args, fps: dict, report_path: Path):
    if args.force or args.full_extract or args.only:
        return None
    idx = load_json(FAST_INDEX_PATH, None)
    if not idx or idx.get("signature") != _fast_signature(fps):
        return None
    stored = idx.get("files") or {}
    if sorted(_docs_input_paths()) != (idx.get("docs_files") or []):
        return None
    verify_hashes = bool(getattr(args, "verify_hashes", False))
    for path, ent in stored.items():
        try:
            st = os.stat(path)
        except OSError:
            return None
        if st.st_size != ent[0] or st.st_mtime_ns != ent[1]:
            return None
        if verify_hashes and sha256_file(Path(path)) != ent[2]:
            return None
    for rel in idx.get("outputs") or []:
        if not (ROOT / rel).exists():
            return None
    report = {
        "collection": {}, "pages_converted": 0, "extraction_seconds": 0.0,
        "conversion_seconds": 0.0, "nav_seconds": 0.0, "context_seconds": 0.0,
        "search_record_seconds": 0.0, "tracked_changed": False,
        "removed_pages": [], "new_pages": [], "changed_pages": [],
        "total_seconds": 0.0, "pages_total": idx.get("pages_total", 0),
        "search_updates": {}, "collections_total": idx.get("collections_total", {}),
        "fast_noop": True,
    }
    save_json(report_path, report)
    print(json.dumps({k: report.get(k) for k in ("pages_converted", "extraction_seconds", "conversion_seconds",
                                              "nav_seconds", "context_seconds", "total_seconds", "pages_total", "tracked_changed")}))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="all")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--full-extract", action="store_true")
    ap.add_argument("--profile", action="store_true")
    ap.add_argument("--report", default=str(STATE / "prepare-report.json"))
    ap.add_argument("--only", default="", help="collection[:lang] debug subset")
    ap.add_argument("--workers", type=int, default=0, help="parallel conversion workers (0=auto)")
    ap.add_argument("--verify-hashes", action="store_true", help="verify full content hashes during fast no-op check")
    args = ap.parse_args()
    t_all = time.perf_counter()
    global _VERIFY_HASHES
    _VERIFY_HASHES = bool(args.verify_hashes or args.full_extract)
    old_fast_idx = load_json(FAST_INDEX_PATH, None)
    _STAT_HASH_CACHE.clear()
    if old_fast_idx:
        _STAT_HASH_CACHE.update(old_fast_idx.get("files") or {})
    fps = converter_fingerprints()
    conv_fp = fps["combined"]
    report_path = Path(args.report)
    if _try_fast_noop(args, fps, report_path):
        return
    unchanged_groups = _unchanged_groups(old_fast_idx) if not (args.force or args.full_extract or args.only or args.verify_hashes) else set()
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
            if (coll["key"], lang) in unchanged_groups:
                st_path = GEN / "cache" / "state" / f"{coll['key']}-{lang}.json"
                st = load_json(st_path, {})
                ex = {"pages": st.get("pages") or {}, "anchors_mapping": st.get("anchors_mapping") or {},
                      "seconds": 0.0, "called": False, "summary": {}, "removed": [], "dirty_source": []}
            else:
                ex = ensure_extraction(coll, lang, manifest, force=args.full_extract)
            extracted[(coll["key"], lang)] = (coll, lang, ex)
            report["extraction_seconds"] += ex["seconds"]
            report["collection"][f"{coll['key']}/{lang}"] = {
                "pages": len(ex["pages"]), "extraction_seconds": ex["seconds"],
                "called": ex["called"], "summary": ex["summary"],
            }

    all_page_keys = {}
    route_set = set()
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            ex = extracted.get((coll["key"], lang))
            rels = set(ex[2]["pages"]) if ex else set(manifest["collection_pages"].get(f"{coll['key']}-{lang}", {}))
            for rel in rels:
                route_set.add(cfg.route_for_page(coll, lang, rel))
    ROUTE_SET.clear(); ROUTE_SET.update(route_set)
    REDIRECT_MAPS.clear(); REDIRECT_MAPS_EN.clear()
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            REDIRECT_MAPS[(coll["key"], lang)] = load_redirect_map(cfg.docs_dir(coll, lang))
            if lang != "en":
                REDIRECT_MAPS_EN[(coll["key"], lang)] = load_redirect_map(cfg.docs_dir(coll, "en"))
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
            mdx_hash = pmeta.get("mdx_hash") or sha256_file(mdx_path)
            name = cfg.tracked_name(coll, lang, out_rel)
            body_path = BODIES_DIR / (name + ".html")
            meta_path = META_DIR / (name + ".json")
            old_m = pages_manifest.get(name)
            old_features = (old_m or {}).get("features") or []
            old_feature_hashes = (old_m or {}).get("feature_hashes") or {}
            feature_changed = old_m is None or "features" not in old_m or any(
                fps["features"].get(f, "") != old_feature_hashes.get(f, "") for f in old_features)
            need_convert = (args.force or not old_m or old_m.get("mdx_hash") != mdx_hash
                            or old_m.get("conv_base") != fps["base"] or feature_changed
                            or not body_path.exists() or not meta_path.exists())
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

    changed_names = set()
    removed_by_kl = {}
    for (key, lang), (coll, pages, removed, old_for_set, page_infos) in prep_by_kl.items():
        page_summary = dict(old_for_set)
        for (out_rel, pmeta, name, mdx_path, meta_path, body_path, mdx_hash, old_m, need_convert) in page_infos:
            if need_convert:
                title, sym_count, features = conv_results.get((key, lang, out_rel), ("", 0, []))
                feature_hashes = {f: fps["features"].get(f, "") for f in features}
                pages_manifest[name] = {
                    **(old_m or {}), "name": name, "collection": key, "lang": lang, "rel": out_rel,
                    "mdx_hash": mdx_hash, "conv_base": fps["base"], "features": features,
                    "feature_hashes": feature_hashes, "feature_fp": feature_fp(features, fps),
                    "meta_hash": sha256_file(meta_path), "title": title,
                }
                report["pages_converted"] += 1
                if not old_m:
                    report["new_pages"].append(name)
                else:
                    report["changed_pages"].append(name)
                page_summary[out_rel] = {"title": title, "symbols": sym_count}
                changed_names.add(name)
            elif out_rel not in page_summary:
                pm = pages_manifest.get(name) or {}
                page_summary[out_rel] = {"title": pm.get("title", ""), "symbols": 0}
        removed_names = []
        for rel in removed:
            name = cfg.tracked_name(coll, lang, rel)
            removed_names.append(name)
            report["removed_pages"].append(name)
            for p in (BODIES_DIR / (name + ".html"), META_DIR / (name + ".json"), ROUTES_DIR / (name + ".json")):
                if p.exists():
                    p.unlink()
            pages_manifest.pop(name, None)
            page_summary.pop(rel, None)
        removed_by_kl[(key, lang)] = removed_names
        manifest["collection_pages"][f"{key}-{lang}"] = {
            rel: page_summary.get(rel, {"title": "", "symbols": 0}) for rel in sorted(pages)
        }
    report["conversion_seconds"] = round(time.perf_counter() - t_conv, 3)

    t_nav = time.perf_counter()
    orders = {}
    nav_changed_keys = set()
    nav_sources = manifest.setdefault("nav_sources", {})
    for (key, lang), (coll, _lang, ex) in extracted.items():
        pages = ex["pages"]
        nkey = f"{key}-{lang}"
        nav_path = NAV_DIR / f"{nkey}.json"
        toc_path = cfg.docs_dir(coll, lang) / "_toctree.yml"
        toc_hash = sha256_file(toc_path) if toc_path.is_file() else ""
        page_set_hash = sha256_text("\n".join(sorted(pages)))
        src_sig = [toc_hash, page_set_hash]
        nav = None
        if nav_sources.get(nkey) == src_sig and nav_path.exists():
            nav = load_json(nav_path, None)
            if nav is None:
                nav_sources.pop(nkey, None)
        changed = False
        if nav is None:
            nav, order = parse_nav(coll, lang, pages)
            changed = save_json(nav_path, nav)
            nav_sources[nkey] = src_sig
        else:
            order = nav.get("order") or []
        pub_nav = PUBLIC_NAV_DIR / f"{nkey}.json"
        nav_bytes = json.dumps(nav, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        write_bytes_if_changed(pub_nav, nav_bytes)
        orders[(key, lang)] = order
        nav_hash = sha256_bytes(nav_bytes)
        if changed or manifest["nav_hashes"].get(nkey) != nav_hash:
            nav_changed_keys.add((key, lang))
        manifest["nav_hashes"][nkey] = nav_hash
    report["nav_seconds"] = round(time.perf_counter() - t_nav, 3)

    page_rels_by_key_lang = {kl: set(ex["pages"]) for kl, (c, l, ex) in extracted.items()}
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
        nav_file = f"generated/nav/{key}-{lang}.json"
        shard_dir = SEARCH_RECORDS / f"{key}-{lang}"
        loaded_shards = {}
        dirty_shards = set()
        def get_shard(si):
            if si not in loaded_shards:
                loaded_shards[si] = load_json(shard_dir / f"shard-{si}.json", {})
            return loaded_shards[si]
        updated_count = 0
        for out_rel in sorted(ex["pages"].keys()):
            name = cfg.tracked_name(coll, lang, out_rel)
            pm = pages_manifest.get(name) or {}
            ctx_path = ROUTES_DIR / (name + ".json")
            meta_path = META_DIR / (name + ".json")
            body_path = BODIES_DIR / (name + ".html")
            i = idx.get(out_rel)
            prev_link = None; next_link = None
            if i is not None:
                if i > 0:
                    o = order[i - 1]
                    prev_link = {"title": o["title"], "href": o["href"]}
                if i + 1 < len(order):
                    o = order[i + 1]
                    next_link = {"title": o["title"], "href": o["href"]}
            lang_presence = [out_rel in page_rels_by_key_lang.get((key, l), set()) for l in coll["languages"]]
            need_ctx = (
                name in changed_names or not pm or pm.get("ctx_version") != CTX_VERSION
                or not ctx_path.exists() or not body_path.exists()
                or pm.get("ctx_prev") != prev_link or pm.get("ctx_next") != next_link
                or pm.get("ctx_lang_presence") != lang_presence
            )
            if need_ctx:
                meta = load_json(meta_path, None)
                if meta is None:
                    raise SystemExit(f"missing meta for {name}")
                pages_all = {l: page_rels_by_key_lang.get((key, l), set()) for l in coll["languages"]}
                ctx_data = page_context(coll, lang, out_rel, meta, pages_all, nav_file, prev_link, next_link, coll["languages"], cfg.COLLECTIONS, base)
                body_text = body_path.read_text(encoding="utf-8")
                if cfg.VARIANT == "agent":
                    body_text = re.sub(r">\s+<", "><", body_text).strip()
                ctx_data["body"] = body_text
                ctx_hash = sha256_text(json.dumps(ctx_data, ensure_ascii=False, separators=(",", ":")))
                save_json(ctx_path, ctx_data)
                pm.update({
                    "collection": key, "lang": lang, "rel": out_rel, "title": meta["title"],
                    "description": meta.get("description", ""), "href": ctx_data["href"],
                    "route": ctx_data["route"], "site_package": coll["site_package"],
                    "version": coll["version"], "context_hash": ctx_hash,
                    "ctx_version": CTX_VERSION, "ctx_prev": prev_link, "ctx_next": next_link,
                    "ctx_lang_presence": lang_presence,
                })
                pages_manifest[name] = pm
                rec = {
                    "t": meta["title"], "u": ctx_data["href"], "c": coll["key"], "l": lang,
                    "h": [h["text"] for h in (meta.get("toc") or [])],
                    "a": [s["name"] for s in (meta.get("symbols") or [])],
                    "x": meta.get("plain_text", ""),
                }
                rec_hash = sha256_text(json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
                if pm.get("search_hash") != rec_hash:
                    si = search_shard_index(name)
                    recs = get_shard(si)
                    recs[name] = rec
                    pm["search_hash"] = rec_hash
                    dirty_shards.add(si)
                    updated_count += 1
            new_tracked_entries[name] = {"name": name, "title": pm.get("title", ""), "template": cfg.PAGE_TEMPLATE}
        for removed_name in removed_by_kl.get((key, lang), []):
            si = search_shard_index(removed_name)
            fp = shard_dir / f"shard-{si}.json"
            if fp.exists() or si in loaded_shards:
                recs = get_shard(si)
                if removed_name in recs:
                    recs.pop(removed_name, None)
                    dirty_shards.add(si)
        for si in dirty_shards:
            fp = shard_dir / f"shard-{si}.json"
            recs = loaded_shards.get(si) or {}
            if recs:
                save_json(fp, recs)
            elif fp.exists():
                fp.unlink()
        if updated_count:
            search_updates[f"{key}-{lang}"] = updated_count
    report["context_seconds"] = round(time.perf_counter() - t_ctx, 3)

    write_site_assets()
    tracked_entries = list(new_tracked_entries.values())
    if args.only:
        old_tracked = load_json(TRACKED, {}).get("tracked", [])
        keep = [e for e in old_tracked if e["name"] != "index" and not any(e["name"].startswith(cfg.tracked_name(c, l, "").rsplit("/", 1)[0] + "/") for c in cfg.COLLECTIONS for l in c["languages"] if (args.only in (c["key"], f"{c['key']}:{l}")))]
        tracked_entries = keep + tracked_entries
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
    save_json(report_path, report)
    _save_fast_index(fps, manifest)
    if args.profile or True:
        print(json.dumps({k: report.get(k) for k in ("pages_converted", "extraction_seconds", "conversion_seconds", "nav_seconds", "context_seconds", "total_seconds", "pages_total", "tracked_changed")}))


if __name__ == "__main__":
    main()
