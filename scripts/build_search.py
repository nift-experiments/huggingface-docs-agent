#!/usr/bin/env python3
"""Build compact static search indexes from prepared page records."""
from __future__ import annotations
import json, os, time
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

GEN = cfg.GENERATED
PUBLIC = cfg.PUBLIC
RECORDS = GEN / "search" / "records"
STATE = GEN / "search" / "state.json"


def write_if(path: Path, text: str) -> bool:
    data = text.encode("utf-8")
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


def build(force=False, groups=None, report=True):
    t0 = time.perf_counter()
    out_dir = PUBLIC / "search"
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    hashes = state.get("hashes") or {}
    only = set(groups) if groups is not None else None
    total_bytes = 0
    counts = {}
    changed_files = 0
    manifest_collections = []
    for coll in cfg.COLLECTIONS:
        entry = {"key": coll["key"], "title": coll["title"], "version": coll["version"],
                 "site_package": coll["site_package"], "languages": []}
        for lang in coll["languages"]:
            gkey = f"{coll['key']}-{lang}"
            src = RECORDS / f"{gkey}.json"
            out_path = out_dir / f"{gkey}.json"
            records = {}
            if src.exists():
                try:
                    records = json.loads(src.read_text(encoding="utf-8"))
                except Exception:
                    records = {}
            recs = []
            for name in sorted(records):
                r = records[name]
                recs.append([r.get("t", ""), r.get("u", ""), r.get("h") or [], r.get("a") or [], r.get("x", "")])
            payload = {"version": 1, "collection": coll["key"], "language": lang,
                       "title": coll["title"], "records": recs}
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            digest = __import__("hashlib").sha256(text.encode()).hexdigest()
            skip = (not force) and only is not None and gkey not in only and out_path.exists()
            if only is not None and gkey not in only:
                skip = out_path.exists()
            if skip and hashes.get(gkey) == digest:
                counts[gkey] = len(recs)
            else:
                if not (skip and out_path.exists()):
                    if hashes.get(gkey) != digest or not out_path.exists() or force:
                        if write_if(out_path, text):
                            changed_files += 1
                        hashes[gkey] = digest
                counts[gkey] = len(recs)
            total_bytes += out_path.stat().st_size if out_path.exists() else 0
            entry["languages"].append({
                "lang": lang, "label": cfg.LANG_LABELS.get(lang, lang),
                "count": counts[gkey], "url": f"/search/{gkey}.json",
                "bytes": out_path.stat().st_size if out_path.exists() else 0,
            })
        manifest_collections.append(entry)
    manifest = {"version": 1, "collections": manifest_collections}
    mtext = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    if write_if(out_dir / "manifest.json", mtext):
        changed_files += 1
    write_if(STATE, json.dumps({"hashes": hashes}, separators=(",", ":")))
    result = {"seconds": round(time.perf_counter() - t0, 3), "counts": counts,
              "bytes": total_bytes, "changed_files": changed_files, "skipped": not changed_files and not force}
    if report:
        (GEN / "search-report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    force = "--force" in sys.argv
    groups = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--groups=")]
    print(json.dumps(build(force=force, groups=groups or None), indent=2))
