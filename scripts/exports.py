#!/usr/bin/env python3
"""Incremental Markdown, llms.txt, sitemap and structured API export stage."""
from __future__ import annotations
import hashlib, json, os, re, shutil, time
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg
import html_to_md

GEN = cfg.GENERATED
PUBLIC = cfg.PUBLIC
STATE_PATH = GEN / "exports" / "state.json"


def write_if(path: Path, data, binary=False) -> bool:
    if isinstance(data, str):
        data = data.encode("utf-8")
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


def sha_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


def md_pointer(coll, lang):
    base = cfg.BASE.rstrip("/")
    site_pkg = coll["site_package"]
    return (f"> Agents: fetch {cfg.SITE_ORIGIN}{base}/llms.txt for the collection index. "
            f"Per-collection feeds: {cfg.SITE_ORIGIN}{base}/docs/{site_pkg}/{coll['version']}/{lang}/llms.txt "
            f"(append .md to any page URL for Markdown).\n\n")


def export_pages(manifest, state, force=False):
    t0 = time.perf_counter()
    pages = manifest.get("pages") or {}
    coll_by_key = {c["key"]: c for c in cfg.COLLECTIONS}
    old_exports = state.get("pages") or {}
    new_exports = {}
    written = 0
    checked = 0
    for name, pm in sorted(pages.items()):
        coll = coll_by_key.get(pm.get("collection"))
        if not coll:
            continue
        meta_path = GEN / "meta" / (name + ".json")
        body_path = GEN / "bodies" / (name + ".html")
        if not meta_path.exists() or not body_path.exists():
            continue
        meta_hash = pm.get("meta_hash", "")
        old = old_exports.get(name)
        if old and old.get("meta_hash") == meta_hash and old.get("converter_fp") == manifest.get("converter_fp") \
           and all((PUBLIC / p).exists() for p in old.get("paths", [])) and not force:
            new_exports[name] = old
            checked += 1
            continue
        meta = load_json(meta_path, {})
        body = body_path.read_text(encoding="utf-8")
        md = html_to_md.html_to_markdown(body)
        prefix = md_pointer(coll, pm.get("lang", "en"))
        if body.lstrip().startswith("# "):
            # place agent pointer before the first heading
            md_out = prefix + md
        else:
            md_out = prefix + md
        rel = pm.get("rel") or meta.get("name") or ""
        lang = pm.get("lang", "en")
        base_dir = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang
        paths = []
        p1 = base_dir / (rel + ".md")
        write_if(p1, md_out)
        paths.append(str(p1.relative_to(PUBLIC)))
        if rel == "index" or rel.endswith("/index"):
            parent = base_dir / (rel[:-len("/index")] if rel.endswith("/index") else "")
            alt = parent.parent / (parent.name + ".md") if str(parent) != str(base_dir) else base_dir.parent / (base_dir.name + ".md")
            # simpler: for docs/.../<lang>/index -> docs/.../<lang>.md
            if rel == "index":
                alt = base_dir.parent / (base_dir.name + ".md")
            else:
                alt = base_dir / (rel[:-len("/index")] + ".md")
            write_if(alt, md_out)
            paths.append(str(alt.relative_to(PUBLIC)))
        new_exports[name] = {"meta_hash": meta_hash, "converter_fp": manifest.get("converter_fp"), "paths": paths}
        written += 1
    # remove deleted pages' markdown
    removed = 0
    for name, old in old_exports.items():
        if name not in new_exports and name not in pages:
            for relp in old.get("paths", []):
                p = PUBLIC / relp
                if p.exists():
                    p.unlink(); removed += 1
    return {"seconds": round(time.perf_counter() - t0, 3), "written": written, "checked": checked,
            "removed": removed, "state": new_exports}


def build_llms(manifest, force=False):
    t0 = time.perf_counter()
    pages = manifest.get("pages") or {}
    coll_by_key = {c["key"]: c for c in cfg.COLLECTIONS}
    grouped = {}
    for name, pm in pages.items():
        grouped.setdefault((pm.get("collection"), pm.get("lang")), []).append((name, pm))
    root_lines = ["# Hugging Face documentation · Nift migration experiment", "",
                  "Unofficial Nift migration experiment. Upstream sources: huggingface/transformers, huggingface/hub-docs, huggingface/huggingface_hub, huggingface/diffusers and huggingface/datasets at pinned commits.", "",
                  "## Collections", ""]
    changed = 0
    total_full_bytes = 0
    for coll in cfg.COLLECTIONS:
        key = coll["key"]
        for lang in coll["languages"]:
            items = grouped.get((key, lang), [])
            if not items:
                continue
            # order according to nav file where available
            nav = load_json(GEN / "nav" / f"{key}-{lang}.json", {})
            by_name = {name: (name, pm) for name, pm in items}
            base_url = cfg.BASE.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{lang}/"
            lines = [f"# {coll['title']} documentation ({lang}) · Nift migration experiment", "",
                     f"Unofficial Nift migration experiment. Upstream: https://github.com/{coll['repo']} @ {coll['commit']}.", ""]
            ordered_names = []
            for it in nav.get("order") or []:
                nm = cfg.tracked_name(coll, lang, it.get("rel", ""))
                if nm in by_name and nm not in ordered_names:
                    ordered_names.append(nm)
            for nm, pm in sorted(items):
                if nm not in ordered_names:
                    ordered_names.append(nm)
            current_group = None
            for nm in ordered_names:
                nm_, pm = by_name[nm]
                # find group heading from nav items preceding the link
                lines.append(f"- [{pm.get('title','')}]({pm.get('href','')}.md): {(pm.get('description') or '').strip()}")
            txt = "\n".join(lines) + "\n"
            changed += int(write_if(PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang / "llms.txt", txt))
            # full
            full_parts = [txt, "\n---\n\n"]
            for nm in ordered_names:
                coll2 = coll_by_key.get(key)
                pm = pages[nm]
                rel = pm.get("rel", "")
                md_path = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang / (rel + ".md")
                if md_path.exists():
                    full_parts.append(md_path.read_text(encoding="utf-8").replace(md_pointer(coll, lang), ""))
                    full_parts.append("\n\n---\n\n")
            full_txt = "".join(full_parts)
            full_bytes = len(full_txt.encode("utf-8"))
            total_full_bytes += full_bytes
            base_dir = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang
            llms_dir = base_dir / "llms-full"
            if full_bytes <= 2_500_000:
                if llms_dir.exists():
                    shutil.rmtree(llms_dir)
                changed += int(write_if(base_dir / "llms-full.txt", full_txt))
            else:
                # split by top-level nav groups
                parts = []
                chunk = []
                chunk_idx = 1
                limit = 1_500_000
                def flush():
                    nonlocal chunk, chunk_idx
                    if not chunk: return
                    pdir = base_dir / "llms-full"
                    pname = f"section-{chunk_idx:02d}.txt"
                    write_if(pdir / pname, "\n\n".join(chunk) + "\n")
                    parts.append((pname, len("\n\n".join(chunk))))
                    chunk = []; chunk_idx += 1
                for nm in ordered_names:
                    pm = pages[nm]
                    rel = pm.get("rel", "")
                    md_path = base_dir / (rel + ".md")
                    if not md_path.exists(): continue
                    text = "# " + pm.get("title", "") + "\n\n" + md_path.read_text(encoding="utf-8").replace(md_pointer(coll, lang), "")
                    if sum(len(x) for x in chunk) + len(text) > limit and chunk:
                        flush()
                    chunk.append(text)
                flush()
                idx = [f"# {coll['title']} full documentation ({lang})" , ""]
                keep = {pname for pname, _ in parts}
                if llms_dir.exists():
                    for old_f in llms_dir.glob("section-*.txt"):
                        if old_f.name not in keep:
                            old_f.unlink()
                for pname, sz in parts:
                    idx.append(f"- [{pname}](llms-full/{pname}) ({sz} bytes)")
                changed += int(write_if(base_dir / "llms-full.txt", "\n".join(idx) + "\n"))
            root_lines.append(f"- [{coll['title']} ({lang})]({base_url}llms.txt) — {len(items)} pages")
    root_txt = "\n".join(root_lines) + "\n"
    changed += int(write_if(PUBLIC / "llms.txt", root_txt))
    return {"seconds": round(time.perf_counter() - t0, 3), "changed": changed, "bytes": total_full_bytes}


def build_sitemap(manifest):
    t0 = time.perf_counter()
    urls = [cfg.SITE_ORIGIN.rstrip("/") + cfg.BASE.rstrip("/") + "/"]
    for name, pm in sorted((manifest.get("pages") or {}).items()):
        href = pm.get("href")
        if href:
            urls.append(cfg.SITE_ORIGIN.rstrip("/") + href)
    from xml.sax.saxutils import escape
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        xml.append(f"<url><loc>{escape(u)}</loc></url>")
    xml.append("</urlset>")
    changed = write_if(PUBLIC / "sitemap.xml", "\n".join(xml) + "\n")
    return {"seconds": round(time.perf_counter() - t0, 3), "urls": len(urls), "changed": changed}


def build_api(manifest, force=False):
    t0 = time.perf_counter()
    pages = manifest.get("pages") or {}
    by_group = {}
    for name, pm in pages.items():
        key = pm.get("collection"); lang = pm.get("lang")
        by_group.setdefault((key, lang), []).append((name, pm))
    changed = 0
    manifest_api = []
    for coll in cfg.COLLECTIONS:
        key = coll["key"]
        for lang in coll["languages"]:
            items = by_group.get((key, lang), [])
            if not items:
                continue
            out_pages = []
            sym_index = {}
            count = 0
            for name, pm in sorted(items):
                meta_path = GEN / "meta" / (name + ".json")
                meta = load_json(meta_path, {})
                syms = meta.get("symbols") or []
                if not syms:
                    continue
                page_syms = []
                for s in syms:
                    count += 1
                    sig_params = [f"{p.get('name','')}{p.get('val','')}" for p in (s.get("parameters") or [])]
                    entry = {
                        "name": s.get("name", ""), "anchor": s.get("anchor", ""), "kind": s.get("kind", "function"),
                        "signature": f"{s.get('name','')}({', '.join(sig_params)})" if s.get("kind") != "property" else s.get("name", ""),
                        "parameters": s.get("parameters") or [],
                        "parameter_descriptions": s.get("parameter_descriptions") or [],
                        "return_type": s.get("return_type", ""), "raises": s.get("raises", ""),
                        "source": s.get("source"), "url": (pm.get("href") or "") + "#" + quote_anchor(s.get("anchor", "")),
                    }
                    page_syms.append(entry)
                    sym_index[s.get("name", "")] = {"page": pm.get("route"), "anchor": s.get("anchor", ""), "kind": s.get("kind", "function")}
                out_pages.append({"route": pm.get("route"), "url": pm.get("href"), "title": pm.get("title"),
                                  "symbols": page_syms})
            payload = {"version": 1, "collection": key, "language": lang, "page_count": len(out_pages),
                       "symbol_count": count, "pages": out_pages, "symbols": sym_index}
            out_path = PUBLIC / "api" / f"{key}-{lang}.json"
            changed += int(write_if(out_path, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))))
            manifest_api.append({"collection": key, "language": lang, "url": f"/api/{key}-{lang}.json",
                                 "pages": len(out_pages), "symbols": count})
    changed += int(write_if(PUBLIC / "api" / "index.json", json.dumps({"version": 1, "indexes": manifest_api}, ensure_ascii=False, separators=(",", ":"))))
    return {"seconds": round(time.perf_counter() - t0, 3), "changed": changed, "indexes": manifest_api}


def quote_anchor(a: str) -> str:
    from urllib.parse import quote
    return quote(a, safe="._-~")


def run(force=False):
    t0 = time.perf_counter()
    manifest = load_json(GEN / "state" / "manifest.json", {})
    state = load_json(STATE_PATH, {})
    res = {}
    ep = export_pages(manifest, state, force=force)
    res["pages"] = {k: ep[k] for k in ("seconds", "written", "checked", "removed")}
    state["pages"] = ep["state"]
    state["converter_fp"] = manifest.get("converter_fp")
    write_if(STATE_PATH, json.dumps(state, ensure_ascii=False, separators=(",", ":")))
    res["llms"] = build_llms(manifest, force=force)
    res["sitemap"] = build_sitemap(manifest)
    res["api"] = build_api(manifest, force=force)
    res["seconds"] = round(time.perf_counter() - t0, 3)
    return res


if __name__ == "__main__":
    force = "--force" in sys.argv
    print(json.dumps(run(force=force), indent=2))
