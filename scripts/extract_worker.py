#!/usr/bin/env python3
"""Per-page doc-builder MDX extraction worker.

Runs in the upstream documentation environment (doc-builder + target library)
using the exact pinned doc-builder conversion/autodoc implementation. The
cache layer around it records per-page source and symbol dependencies so most
preparation runs avoid re-processing unrelated API pages.
"""
from __future__ import annotations

import argparse, hashlib, importlib, inspect, json, os, re, sys, time
from pathlib import Path

# doc-builder must be imported after mock deps have been configured.
from doc_builder.mock_imports import get_registry_mock_deps, mock_deps
from doc_builder.utils import read_doc_config


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs-dir", required=True)
    ap.add_argument("--package", required=True)
    ap.add_argument("--repo-name", required=True)
    ap.add_argument("--repo-owner", default="huggingface")
    ap.add_argument("--version", default="main")
    ap.add_argument("--language", default="en")
    ap.add_argument("--is-python", action="store_true")
    ap.add_argument("--state", required=True)
    ap.add_argument("--raw-dir", required=True)
    ap.add_argument("--mdx-dir", required=True)
    ap.add_argument("--workspace", default="")
    ap.add_argument("--fingerprint", default="")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--dirty-json", default="[]", help="JSON list of source relative paths to extract")
    ap.add_argument("--removed-json", default="[]", help="JSON list of output rels to drop")
    ap.add_argument("--links-changed-json", default="[]")
    return ap.parse_args()


def load_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def main():
    a = parse_args()
    t0 = time.perf_counter()
    docs_dir = Path(a.docs_dir).resolve()
    raw_dir = Path(a.raw_dir); mdx_dir = Path(a.mdx_dir)
    raw_dir.mkdir(parents=True, exist_ok=True); mdx_dir.mkdir(parents=True, exist_ok=True)
    state = load_json(a.state, {})
    state_pages = state.get("pages") or {}
    old_mapping = state.get("anchors_mapping") or {}
    workspace = Path(a.workspace).resolve() if a.workspace else None

    if a.is_python:
        registry = get_registry_mock_deps(a.package)
        if registry:
            mock_deps(registry)
    read_doc_config(docs_dir)
    external_mod = importlib.import_module("doc_builder.external")
    orig_get_objects_map = external_mod.get_objects_map
    ext_cache_dir = Path("upstream") / "external-objects-inv"
    def frozen_objects_map(package_name, version="main", language="en", repo_owner="huggingface", repo_name=None):
        fp = ext_cache_dir / f"{package_name}.json"
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
        return orig_get_objects_map(package_name, version=version, language=language, repo_owner=repo_owner, repo_name=repo_name)
    external_mod.get_objects_map = frozen_objects_map
    external_mod.EXTERNAL_DOC_OBJECTS_CACHE.clear()
    package = importlib.import_module(a.package) if a.is_python else None

    from doc_builder.build_doc import resolve_open_in_colab, resolve_autodoc
    from doc_builder.convert_md_to_mdx import convert_md_to_mdx
    from doc_builder.convert_rst_to_mdx import convert_rst_to_mdx
    autodoc_mod = importlib.import_module("doc_builder.autodoc")
    build_doc_mod = importlib.import_module("doc_builder.build_doc")

    # Track every source file touched while extracting a page.
    recorded_sources = set()
    orig_get_source_path = autodoc_mod.get_source_path

    def tracked_get_source_path(object_name, package_obj):
        try:
            p = orig_get_source_path(object_name, package_obj)
            if p:
                recorded_sources.add(str(p))
            try:
                obj = autodoc_mod.find_object_in_package(object_name, package_obj)
                modname = getattr(obj, "__module__", None)
                if modname:
                    mod = sys.modules.get(modname)
                    if mod is None:
                        mod = importlib.import_module(modname)
                    mf = getattr(mod, "__file__", None)
                    if mf:
                        recorded_sources.add(str(mf))
            except Exception:
                pass
            return p
        except Exception:
            return orig_get_source_path(object_name, package_obj)

    autodoc_mod.get_source_path = tracked_get_source_path
    build_doc_mod.get_source_path = tracked_get_source_path

    page_info_base = {
        "version": a.version,
        "version_tag": a.version,
        "language": a.language,
        "package_name": a.package,
        "repo_owner": a.repo_owner,
        "repo_name": a.repo_name,
        "emit_warning": False,
    }

    # toctree newlocal renames (mirrors doc-builder's toctree_renamings)
    rename_map = {}
    toc_path = docs_dir / "_toctree.yml"
    if toc_path.exists():
        try:
            import yaml
            toc = yaml.safe_load(toc_path.read_text()) or []
            stack = [toc]
            while stack:
                cur = stack.pop()
                if isinstance(cur, dict):
                    if "newlocal" in cur and "local" in cur:
                        rename_map[cur["local"]] = cur["newlocal"]
                    stack.extend(cur.values())
                elif isinstance(cur, list):
                    stack.extend(cur)
        except Exception:
            pass

    def source_rel_for(p: Path) -> str:
        return p.relative_to(docs_dir).as_posix()

    def output_rel_for(src_rel: str) -> str:
        base = str(Path(src_rel).with_suffix(""))
        return rename_map.get(base, base)

    def source_dependency_key(p: str) -> str:
        p = str(p)
        if workspace:
            try:
                rp = Path(p).resolve()
                return rp.relative_to(workspace).as_posix()
            except Exception:
                pass
        return p

    def extract_page(src_rel: str):
        file = docs_dir / src_rel
        out_rel = output_rel_for(src_rel)
        recorded_sources.clear()
        page_info = dict(page_info_base)
        page_info["path"] = file
        page_info["page"] = file.with_suffix(".html").relative_to(docs_dir).as_posix()
        content = file.read_text(encoding="utf-8-sig")
        if file.suffix in (".md", ".mdx"):
            content = convert_md_to_mdx(content, page_info)
            content = resolve_open_in_colab(content, page_info)
            content, new_anchors, source_files, errors = resolve_autodoc(
                content, package, return_anchors=True, page_info=page_info, version_tag_suffix="src/"
            )
        elif file.suffix == ".rst":
            content = convert_rst_to_mdx(content, page_info)
            content = resolve_open_in_colab(content, page_info)
            content, new_anchors, source_files, errors = resolve_autodoc(
                content, package, return_anchors=True, page_info=page_info, version_tag_suffix="src/"
            )
        else:
            raise RuntimeError(f"unsupported page suffix {src_rel}")
        if errors:
            raise RuntimeError(f"autodoc errors in {src_rel}: {errors}")
        anchors = []
        for anchor in (new_anchors or []):
            if isinstance(anchor, tuple):
                anchors.append(list(anchor))
            else:
                anchors.append(str(anchor))
        # Source dependencies: intercepted get_source_path + documented source links.
        deps = set()
        for p in recorded_sources:
            deps.add(source_dependency_key(p))
        if source_files:
            deps.add(source_dependency_key(source_files))
        for m in re.finditer(r"https://github\.com/[^/\s)]+/[^/\s)]+/blob/[^/\s)]+/([A-Za-z0-9_./\-]+\.[A-Za-z0-9]+)(?:#L\d+)?", content):
            rp = m.group(1)
            if workspace and (workspace / rp).exists():
                deps.add(rp)
        dep_hashes = {}
        if workspace:
            for dep in sorted(deps):
                dp = Path(dep)
                fp = dp if dp.is_absolute() else workspace / dp
                try:
                    if fp.is_file():
                        dep_hashes[dep] = sha256_file(fp)
                except Exception:
                    pass
        raw_hash = sha256_bytes(content.encode("utf-8"))
        raw_path = raw_dir / (out_rel + ".mdx")
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(content, encoding="utf-8")
        return out_rel, {
            "doc_rel": src_rel,
            "doc_hash": sha256_file(file),
            "raw_hash": raw_hash,
            "anchors": anchors,
            "source_files": dep_hashes,
            "is_fence": bool(re.search(r"\[`[^`]+`\]", content)),
        }

    removed = set(json.loads(a.removed_json))
    dirty = list(json.loads(a.dirty_json))
    if a.full:
        # discover all source pages
        dirty = sorted(p.relative_to(docs_dir).as_posix() for p in docs_dir.rglob("*")
                       if p.is_file() and p.suffix in (".md", ".mdx", ".rst"))
        state_pages = {}
        old_mapping = {}
    # incremental anchor mapping: keep old page anchors for unchanged pages
    new_pages = dict(state_pages)
    for rel in removed:
        new_pages.pop(rel, None)
    extracted = []
    for src_rel in dirty:
        out_rel, meta = extract_page(src_rel)
        new_pages[out_rel] = meta
        extracted.append(out_rel)

    # Update anchor mapping
    mapping = {}
    for out_rel, meta in sorted(new_pages.items()):
        for anchor in meta.get("anchors") or []:
            if isinstance(anchor, list) and anchor:
                head = anchor[0]
                for alias in anchor[1:]:
                    if alias not in mapping:
                        mapping[alias] = f"{out_rel}#{head}"
                mapping[head] = out_rel
            else:
                mapping[str(anchor)] = out_rel

    mapping_changed = mapping != old_mapping
    # Decide which pages need link resolution from their raw MDX.
    resolve_rels = set(extracted)
    if mapping_changed:
        resolve_rels.update(rel for rel, meta in new_pages.items() if meta.get("is_fence"))
    # Also pages explicitly flagged by prepare (e.g. raw cache written by repair)
    resolve_rels.update(json.loads(a.links_changed_json))

    resolved_count = 0
    unresolved_pages = []
    if a.is_python:
        for out_rel in sorted(resolve_rels):
            meta = new_pages.get(out_rel)
            if not meta:
                continue
            raw_path = raw_dir / (out_rel + ".mdx")
            if not raw_path.exists():
                unresolved_pages.append(out_rel)
                continue
            raw = raw_path.read_text(encoding="utf-8")
            resolved = autodoc_mod.resolve_links_in_text(raw, package, mapping, page_info_base)
            out_path = mdx_dir / (out_rel + ".mdx")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            changed = (not out_path.exists()) or out_path.read_text(encoding="utf-8") != resolved
            if changed or out_rel in extracted:
                out_path.write_text(resolved, encoding="utf-8")
            meta["mdx_hash"] = sha256_bytes(resolved.encode("utf-8"))
            resolved_count += 1
    else:
        for out_rel in sorted(resolve_rels):
            meta = new_pages.get(out_rel)
            if not meta:
                continue
            raw_path = raw_dir / (out_rel + ".mdx")
            if not raw_path.exists():
                unresolved_pages.append(out_rel)
                continue
            raw = raw_path.read_text(encoding="utf-8")
            out_path = mdx_dir / (out_rel + ".mdx")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if (not out_path.exists()) or out_path.read_text(encoding="utf-8") != raw:
                out_path.write_text(raw, encoding="utf-8")
            meta["mdx_hash"] = meta.get("raw_hash")
            resolved_count += 1

    # prune removed outputs
    for rel in removed:
        for d in (raw_dir, mdx_dir):
            p = d / (rel + ".mdx")
            if p.exists():
                p.unlink()

    new_state = {
        "fingerprint": a.fingerprint,
        "docs_dir": str(docs_dir),
        "package": a.package,
        "language": a.language,
        "version": a.version,
        "pages": {k: new_pages[k] for k in sorted(new_pages)},
        "anchors_mapping": mapping,
    }
    Path(a.state).parent.mkdir(parents=True, exist_ok=True)
    Path(a.state).write_text(json.dumps(new_state, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    summary = {
        "full": a.full,
        "extracted": len(extracted),
        "extracted_pages": extracted,
        "resolved": resolved_count,
        "removed": len(removed),
        "mapping_changed": mapping_changed,
        "pages": len(new_pages),
        "seconds": round(time.perf_counter() - t0, 3),
        "unresolved_pages": unresolved_pages,
    }
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
