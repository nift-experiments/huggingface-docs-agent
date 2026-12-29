#!/usr/bin/env python3
"""Incremental Markdown, llms.txt, sitemap and structured API export stage."""
from __future__ import annotations
import concurrent.futures, hashlib, json, os, re, shutil, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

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


def quote_anchor(a: str) -> str:
    from urllib.parse import quote
    return quote(a, safe="._-~")


def md_pointer(coll, lang):
    base = cfg.BASE.rstrip("/")
    site_pkg = coll["site_package"]
    return (f"> Agents: fetch {cfg.SITE_ORIGIN}{base}/llms.txt for the collection index. "
            f"Per-collection feeds: {cfg.SITE_ORIGIN}{base}/docs/{site_pkg}/{coll['version']}/{lang}/llms.txt "
            f"(append .md to any page URL for Markdown).\n\n")


def _export_paths(coll, lang, rel):
    base_dir = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang
    out = [base_dir / (rel + ".md")]
    if rel == "index":
        out.append(base_dir.parent / (base_dir.name + ".md"))
    elif rel.endswith("/index"):
        out.append(base_dir / (rel[:-6] + ".md"))
    return out


def _export_task(task):
    from html_to_md import html_to_markdown
    body_path, out_paths, prefix = task
    body = Path(body_path).read_text(encoding="utf-8")
    md = html_to_markdown(body)
    md_out = prefix + md
    for p in out_paths:
        write_if(Path(p), md_out)
    return [p for p in out_paths]


def export_pages(manifest, state, force=False):
    t0 = time.perf_counter()
    pages = manifest.get("pages") or {}
    coll_by_key = {c["key"]: c for c in cfg.COLLECTIONS}
    old_exports = state.get("pages") or {}
    new_exports = {}
    tasks = []
    task_meta = []
    written = 0
    checked = 0
    for name, pm in sorted(pages.items()):
        coll = coll_by_key.get(pm.get("collection"))
        if not coll:
            continue
        meta_hash = pm.get("meta_hash", "")
        old = old_exports.get(name)
        if (old and old.get("meta_hash") == meta_hash and old.get("converter_fp") == manifest.get("converter_fp")
                and all((PUBLIC / p).exists() for p in old.get("paths", [])) and not force):
            new_exports[name] = old
            checked += 1
            continue
        rel = pm.get("rel") or name
        lang = pm.get("lang", "en")
        out_paths = [str(p) for p in _export_paths(coll, lang, rel)]
        paths_rel = [str(Path(p).relative_to(PUBLIC)) for p in out_paths]
        tasks.append((str(GEN / "bodies" / (name + ".html")), out_paths, md_pointer(coll, lang)))
        task_meta.append((name, meta_hash, paths_rel))
    if tasks:
        workers = max(1, min(8, os.cpu_count() or 1))
        if workers <= 1 or len(tasks) <= 2:
            results = [_export_task(t) for t in tasks]
        else:
            with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(_export_task, tasks, chunksize=8))
        for (name, meta_hash, paths_rel), res in zip(task_meta, results):
            new_exports[name] = {"meta_hash": meta_hash, "converter_fp": manifest.get("converter_fp"), "paths": paths_rel}
            written += 1
    removed = 0
    for name, old in old_exports.items():
        if name not in new_exports and name not in pages:
            for relp in old.get("paths", []):
                p = PUBLIC / relp
                if p.exists():
                    p.unlink(); removed += 1
    changed = written + removed
    return {"seconds": round(time.perf_counter() - t0, 3), "written": written, "checked": checked,
            "removed": removed, "changed": changed, "state": new_exports}


def _llms_group_sig(coll, lang, items, pages, nav_hash):
    base_url = cfg.BASE.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{lang}/"
    data = {
        "base_url": base_url, "title": coll["title"], "version": coll["version"], "nav": nav_hash,
        "pages": [[name, pm.get("meta_hash"), pm.get("title", ""), pm.get("description", ""),
                   pm.get("href", ""), pm.get("rel", "")] for name, pm in sorted(items)],
    }
    return sha_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def build_llms(manifest, state=None, force=False):
    t0 = time.perf_counter()
    old_state = ((state or {}).get("llms") or {}) if isinstance(state, dict) else {}
    pages = manifest.get("pages") or {}
    coll_by_key = {c["key"]: c for c in cfg.COLLECTIONS}
    grouped = {}
    for name, pm in pages.items():
        grouped.setdefault((pm.get("collection"), pm.get("lang")), []).append((name, pm))
    groups_meta = []
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            items = grouped.get((coll["key"], lang), [])
            if not items:
                continue
            gkey = f"{coll['key']}-{lang}"
            sig = _llms_group_sig(coll, lang, items, pages, (manifest.get("nav_hashes") or {}).get(gkey))
            groups_meta.append((coll, lang, gkey, items, sig))
    global_sig = sha_text(json.dumps([[g[2], g[4]] for g in groups_meta] + [[cfg.SITE_ORIGIN, cfg.BASE, cfg.COLLECTIONS, cfg.UI["en"]]], ensure_ascii=False, separators=(",", ":")))
    old_groups = old_state.get("groups") or {}
    old_paths = old_state.get("paths") or []
    if not force and old_state.get("signature") == global_sig and old_paths and all((PUBLIC / p).exists() for p in old_paths):
        return {"seconds": round(time.perf_counter() - t0, 3), "changed": 0, "bytes": old_state.get("bytes"), "skipped": True}
    root_lines = ["# Hugging Face documentation · Nift migration experiment", "",
                  "Unofficial Nift migration experiment. Upstream sources: huggingface/transformers, huggingface/hub-docs, huggingface/huggingface_hub, huggingface/diffusers and huggingface/datasets at pinned commits.", "",
                  "## Collections", ""]
    changed = 0
    total_full_bytes = 0
    new_groups = {}
    all_paths = []
    for coll, lang, gkey, items, sig in groups_meta:
        key = coll["key"]
        old_g = old_groups.get(gkey) or {}
        if (not force and old_g.get("signature") == sig and old_g.get("paths")
                and all((PUBLIC / p).exists() for p in old_g.get("paths", []))):
            new_groups[gkey] = old_g
            total_full_bytes += old_g.get("bytes", 0)
            for p in old_g.get("paths", []):
                if p not in all_paths:
                    all_paths.append(p)
            base_url = cfg.BASE.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{lang}/"
            root_lines.append(f"- [{coll['title']} ({lang})]({base_url}llms.txt) — {len(items)} pages")
            continue
        old_full_state = None
        base_url = cfg.BASE.rstrip("/") + f"/docs/{coll['site_package']}/{coll['version']}/{lang}/"
        nav = load_json(GEN / "nav" / f"{key}-{lang}.json", {})
        by_name = {name: (name, pm) for name, pm in items}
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
        for nm in ordered_names:
            nm_, pm = by_name[nm]
            lines.append(f"- [{pm.get('title','')}]({pm.get('href','')}.md): {(pm.get('description') or '').strip()}")
        txt = "\n".join(lines) + "\n"
        base_dir = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang
        paths = []
        p_out = base_dir / "llms.txt"
        if write_if(p_out, txt):
            changed += 1
        paths.append(str(p_out.relative_to(PUBLIC)))
        full_parts = [txt, "\n---\n\n"]
        for nm in ordered_names:
            pm = pages[nm]
            rel = pm.get("rel", "")
            md_path = base_dir / (rel + ".md")
            if md_path.exists():
                full_parts.append(md_path.read_text(encoding="utf-8").replace(md_pointer(coll, lang), ""))
                full_parts.append("\n\n---\n\n")
        full_txt = "".join(full_parts)
        full_bytes = len(full_txt.encode("utf-8"))
        total_full_bytes += full_bytes
        llms_dir = base_dir / "llms-full"
        if full_bytes <= 2_500_000:
            if llms_dir.exists():
                shutil.rmtree(llms_dir)
            p_full = base_dir / "llms-full.txt"
            if write_if(p_full, full_txt):
                changed += 1
            paths.append(str(p_full.relative_to(PUBLIC)))
        else:
            parts = []
            chunk = []
            chunk_idx = 1
            limit = 1_500_000
            def flush():
                nonlocal chunk, chunk_idx
                if not chunk:
                    return
                pdir = base_dir / "llms-full"
                pname = f"section-{chunk_idx:02d}.txt"
                write_if(pdir / pname, "\n\n".join(chunk) + "\n")
                paths.append(str((pdir / pname).relative_to(PUBLIC)))
                parts.append((pname, len("\n\n".join(chunk))))
                chunk = []; chunk_idx += 1
            for nm in ordered_names:
                pm = pages[nm]
                rel = pm.get("rel", "")
                md_path = base_dir / (rel + ".md")
                if not md_path.exists():
                    continue
                text = "# " + pm.get("title", "") + "\n\n" + md_path.read_text(encoding="utf-8").replace(md_pointer(coll, lang), "")
                if sum(len(x) for x in chunk) + len(text) > limit and chunk:
                    flush()
                chunk.append(text)
            flush()
            idx_lines = [f"# {coll['title']} full documentation ({lang})", ""]
            keep = {pname for pname, _ in parts}
            if llms_dir.exists():
                for old_f in llms_dir.glob("section-*.txt"):
                    if old_f.name not in keep:
                        old_f.unlink()
            for pname, sz in parts:
                idx_lines.append(f"- [{pname}](llms-full/{pname}) ({sz} bytes)")
            p_idx = base_dir / "llms-full.txt"
            if write_if(p_idx, "\n".join(idx_lines) + "\n"):
                changed += 1
            paths.append(str(p_idx.relative_to(PUBLIC)))
        for p in paths:
            if p not in all_paths:
                all_paths.append(p)
        new_groups[gkey] = {"signature": sig, "paths": paths, "bytes": full_bytes}
        root_lines.append(f"- [{coll['title']} ({lang})]({base_url}llms.txt) — {len(items)} pages")
    root_txt = "\n".join(root_lines) + "\n"
    root_path = PUBLIC / "llms.txt"
    if write_if(root_path, root_txt):
        changed += 1
    all_paths.append("llms.txt")
    new_state = {"signature": global_sig, "groups": new_groups, "paths": all_paths, "bytes": total_full_bytes}
    return {"seconds": round(time.perf_counter() - t0, 3), "changed": changed, "bytes": total_full_bytes, "state": new_state}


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


def _api_page_payload(key, lang, rel, pm, meta):
    page_syms = []
    sym_summary = {}
    for s in meta.get("symbols") or []:
        sig_params = [f"{p.get('name','')}{p.get('val','')}" for p in (s.get("parameters") or [])]
        anchor = s.get("anchor", "")
        entry = {
            "name": s.get("name", ""), "anchor": anchor, "kind": s.get("kind", "function"),
            "signature": f"{s.get('name','')}({', '.join(sig_params)})" if s.get("kind") != "property" else s.get("name", ""),
            "parameters": s.get("parameters") or [],
            "parameter_descriptions": s.get("parameter_descriptions") or [],
            "return_type": s.get("return_type", ""), "raises": s.get("raises", ""),
            "source": s.get("source"),
        }
        page_syms.append(entry)
        sym_summary[s.get("name", "")] = [anchor, s.get("kind", "function")]
    payload = {"version": 2, "collection": key, "language": lang, "route": pm.get("route"),
               "url": pm.get("href"), "title": pm.get("title"), "symbols": page_syms}
    return payload, sym_summary, len(page_syms)


def build_api(manifest, state=None, force=False):
    t0 = time.perf_counter()
    old_api = ((state or {}).get("api") or {}) if isinstance(state, dict) else {}
    old_pages = old_api.get("pages") or {}
    pages = manifest.get("pages") or {}
    by_group = {}
    for name, pm in pages.items():
        by_group.setdefault((pm.get("collection"), pm.get("lang")), []).append((name, pm))
    api_sig = sha_text(json.dumps([
        [name, pm.get("meta_hash"), pm.get("route"), pm.get("href"), pm.get("title"), pm.get("rel")]
        for name, pm in sorted(pages.items())
    ] + [cfg.BASE, cfg.VARIANT], ensure_ascii=False, separators=(",", ":")))
    if not force and old_api.get("signature") == api_sig:
        paths = old_api.get("paths") or []
        if paths and all((PUBLIC / p).exists() for p in paths):
            return {"seconds": round(time.perf_counter() - t0, 3), "changed": 0,
                    "indexes": old_api.get("indexes") or [], "skipped": True}
    new_pages_state = {}
    changed = 0
    # remove stale page API files for removed pages
    page_names = set(pages)
    for name, old in old_pages.items():
        if name not in page_names:
            relp = old.get("page_path")
            if relp and (PUBLIC / relp).exists():
                (PUBLIC / relp).unlink(); changed += 1
    for name, pm in sorted(pages.items()):
        key = pm.get("collection"); lang = pm.get("lang"); rel = pm.get("rel") or name
        meta_hash = pm.get("meta_hash", "")
        old = old_pages.get(name)
        if (not force and old and old.get("meta_hash") == meta_hash and old.get("page_path")
                and (PUBLIC / old["page_path"]).exists()):
            new_pages_state[name] = old
            continue
        meta = load_json(GEN / "meta" / (name + ".json"), {})
        payload, sym_summary, sym_count = _api_page_payload(key, lang, rel, pm, meta)
        if not sym_summary:
            if old and old.get("page_path") and (PUBLIC / old["page_path"]).exists():
                (PUBLIC / old["page_path"]).unlink(); changed += 1
            continue
        page_rel = f"api/{key}-{lang}/{rel}.json"
        if write_if(PUBLIC / page_rel, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))):
            changed += 1
        new_pages_state[name] = {
            "meta_hash": meta_hash, "collection": key, "language": lang, "rel": rel,
            "route": pm.get("route"), "url": pm.get("href"), "title": pm.get("title"),
            "symbol_count": sym_count, "symbols": sym_summary,
            "page_path": page_rel,
        }
    manifest_api = []
    all_paths = []
    indexes_state = {}
    for coll in cfg.COLLECTIONS:
        key = coll["key"]
        for lang in coll["languages"]:
            items = by_group.get((key, lang), [])
            if not items:
                continue
            gkey = f"{key}-{lang}"
            out_pages = []
            sym_index = {}
            count = 0
            for name, pm in sorted(items):
                st = new_pages_state.get(name)
                if not st:
                    continue
                count += st["symbol_count"]
                out_pages.append({
                    "route": st["route"], "url": st["url"], "title": st["title"],
                    "symbol_count": st["symbol_count"], "api": "/" + st["page_path"],
                })
                for sname, (anchor, kind) in (st.get("symbols") or {}).items():
                    sym_index[sname] = {
                        "page": st["route"], "anchor": anchor, "kind": kind,
                        "url": (st.get("url") or "") + "#" + quote_anchor(anchor),
                    }
            payload = {"version": 2, "collection": key, "language": lang,
                       "page_count": len(out_pages), "symbol_count": count,
                       "pages": out_pages, "symbols": sym_index}
            out_path = PUBLIC / "api" / f"{key}-{lang}.json"
            if write_if(out_path, json.dumps(payload, ensure_ascii=False, separators=(",", ":"))):
                changed += 1
            all_paths.append(str(out_path.relative_to(PUBLIC)))
            all_paths.extend(st["page_path"] for nm, st in new_pages_state.items()
                             if st.get("collection") == key and st.get("language") == lang)
            manifest_api.append({"collection": key, "language": lang, "url": f"/api/{key}-{lang}.json",
                                 "pages": len(out_pages), "symbols": count})
            indexes_state[gkey] = {"pages": len(out_pages), "symbols": count}
    index_path = PUBLIC / "api" / "index.json"
    if write_if(index_path, json.dumps({"version": 2, "indexes": manifest_api}, ensure_ascii=False, separators=(",", ":"))):
        changed += 1
    all_paths.append("api/index.json")
    api_state = {"signature": api_sig, "pages": new_pages_state, "paths": all_paths,
                 "indexes": manifest_api, "indexes_state": indexes_state}
    return {"seconds": round(time.perf_counter() - t0, 3), "changed": changed,
            "indexes": manifest_api, "state": api_state}


def _redirect_source_files():
    out = []
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            p = cfg.docs_dir(coll, lang) / "_redirects.yml"
            if p.is_file():
                out.append((coll, lang, p))
    return out


def build_redirects(manifest=None):
    pages = (manifest or {}).get("pages") or {}
    route_set = set()
    for pm in pages.values():
        r = pm.get("route") or ""
        if r:
            route_set.add(re.sub(r"/+", "/", r.rstrip("/") or "/"))
    raw = {}
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            p = cfg.docs_dir(coll, lang) / "_redirects.yml"
            data = {}
            if p.is_file():
                try:
                    import yaml
                    loaded = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                    if isinstance(loaded, dict):
                        data = {str(k).strip().lstrip("/"): str(v).strip() for k, v in loaded.items()
                                if isinstance(k, str) and isinstance(v, str)}
                except Exception:
                    data = {}
            raw[(coll["key"], lang)] = data
    langs = {"en", "ja", "ko", "pt", "zh"}
    def normalize_abs(path):
        m = re.match(r"^/docs/([^/]+)/?(.*)$", path)
        if not m:
            return path
        pkg, rest = m.groups()
        segs = [s for s in rest.split("/") if s]
        if not segs or segs[0] != "main":
            segs = ["main", "en"] + segs
        elif len(segs) == 1 or segs[1] not in langs:
            segs = ["main", "en"] + segs[1:]
        if segs and segs[-1] == "index":
            segs = segs[:-1]
        return "/docs/" + pkg + "/" + "/".join(segs)
    def resolve_path(path, depth=0):
        p = normalize_abs(path)
        cands = [p, p.rstrip("/") or "/"]
        for suf in ("/overview", "/index"):
            cands.append(normalize_abs(p.rstrip("/") + suf))
        for c in cands:
            c2 = re.sub(r"/+", "/", c.rstrip("/") or "/")
            if c2 in route_set:
                return c
        if depth < 2:
            m = re.match(r"^/docs/([^/]+)/([^/]+)/([^/]+)/?(.*)$", p)
            if m:
                pkg, ver, lang, rel = m.groups()
                coll = next((c for c in cfg.COLLECTIONS if c["site_package"] == pkg), None)
                if coll:
                    val = (raw.get((coll["key"], lang)) or {}).get(rel.strip("/"))
                    if not val and lang != "en":
                        val = (raw.get((coll["key"], "en")) or {}).get(rel.strip("/"))
                    if val:
                        if val.startswith("/docs/"):
                            nxt = val
                        else:
                            nxt = f"/docs/{pkg}/{ver}/{lang}/" + val.lstrip("/")
                        return resolve_path(nxt, depth + 1)
        return None
    entries = {}
    dropped = []
    base = cfg.BASE.rstrip("/")
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            prefix = f"{base}/docs/{coll['site_package']}/{coll['version']}/{lang}/"
            for old_rel, new_val in (raw.get((coll["key"], lang)) or {}).items():
                if "#" in old_rel:
                    continue
                tpath, sep, frag = new_val.partition("#")
                if tpath.startswith("/docs/"):
                    candidate = normalize_abs(tpath)
                else:
                    candidate = f"/docs/{coll['site_package']}/{coll['version']}/{lang}/" + tpath.strip("/")
                resolved = resolve_path(candidate)
                if not resolved:
                    dropped.append({"from": prefix + old_rel, "to": candidate})
                    continue
                target = base + resolved
                if sep and frag:
                    target += "#" + frag
                entries[prefix + old_rel] = target
    redirects_sig = sha_text(json.dumps(sorted((k, v) for k, v in entries.items()), ensure_ascii=False, separators=(",", ":")))
    paths = ["redirects.json", "_redirects"]
    write_if(PUBLIC / "redirects.json", json.dumps(entries, ensure_ascii=False, indent=2, sort_keys=True))
    lines = [f"{k} {v} 301" for k, v in sorted(entries.items())]
    write_if(PUBLIC / "_redirects", "\n".join(lines) + ("\n" if lines else ""))
    if dropped:
        write_if(GEN / "exports" / "redirects-dropped.json", json.dumps(dropped, ensure_ascii=False, indent=2))
    return {"seconds": 0.0, "count": len(entries), "paths": paths, "signature": redirects_sig, "dropped": len(dropped)}

def _run_signature(manifest):
    pages = manifest.get("pages") or {}
    payload = {
        "conv": manifest.get("converter_fp"), "base": cfg.BASE, "variant": cfg.VARIANT,
        "origin": cfg.SITE_ORIGIN, "nav": sorted((manifest.get("nav_hashes") or {}).items()),
        "pages": [[name, pm.get("meta_hash"), pm.get("title"), pm.get("description"), pm.get("href"),
                   pm.get("rel"), pm.get("collection"), pm.get("lang"), pm.get("route"),
                   pm.get("context_hash")]
                  for name, pm in sorted(pages.items())],
    }
    return sha_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def run(force=False):
    t0 = time.perf_counter()
    manifest = load_json(GEN / "state" / "manifest.json", {})
    state = load_json(STATE_PATH, {})
    red = build_redirects(manifest)
    sig_payload = _run_signature(manifest) + red["signature"]
    sig = sha_text(sig_payload)
    outputs = state.get("outputs") or []
    if not force and state.get("run_signature") == sig and outputs and all((PUBLIC / p).exists() for p in outputs):
        return {"seconds": round(time.perf_counter() - t0, 3), "skipped": True}
    res = {"redirects": {"count": red["count"], "paths": red["paths"], "dropped": red.get("dropped", 0)}}
    ep = export_pages(manifest, state, force=force)
    res["pages"] = {k: ep[k] for k in ("seconds", "written", "checked", "removed")}
    state["pages"] = ep["state"]
    state["converter_fp"] = manifest.get("converter_fp")
    llms = build_llms(manifest, state, force=force)
    if llms.get("state"):
        state["llms"] = llms.pop("state")
    res["llms"] = llms
    res["sitemap"] = build_sitemap(manifest)
    api = build_api(manifest, state, force=force)
    if api.get("state"):
        state["api"] = api.pop("state")
    res["api"] = api
    all_outputs = set()
    for epath in state.get("pages") or {}:
        for p in (state["pages"][epath].get("paths") or []):
            all_outputs.add(p)
    for p in (state.get("llms") or {}).get("paths") or []:
        all_outputs.add(p)
    for p in (state.get("api") or {}).get("paths") or []:
        all_outputs.add(p)
    all_outputs.add("sitemap.xml")
    for p in red["paths"]:
        all_outputs.add(p)
    state["outputs"] = sorted(all_outputs)
    state["run_signature"] = sig
    write_if(STATE_PATH, json.dumps(state, ensure_ascii=False, separators=(",", ":")))
    res["seconds"] = round(time.perf_counter() - t0, 3)
    return res


if __name__ == "__main__":
    force = "--force" in sys.argv
    print(json.dumps(run(force=force), indent=2))
