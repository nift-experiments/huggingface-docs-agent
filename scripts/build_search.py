#!/usr/bin/env python3
"""Build sharded static search indexes (plain + gzip) from prepared page records."""
from __future__ import annotations
import gzip, hashlib, json, os, re, time
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

GEN = cfg.GENERATED
PUBLIC = cfg.PUBLIC
RECORDS = GEN / "search" / "records"
STATE = GEN / "search" / "state.json"
SHARD_RE = re.compile(r"^shard-(\d+)\.json$")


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


def build(force=False, groups=None, report=True):
    t0 = time.perf_counter()
    out_dir = PUBLIC / "search"
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {}
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    old_shards_state = state.get("shards") or {}
    only = set(groups) if groups is not None else None
    counts = {}
    total_bytes = 0
    total_gzip_bytes = 0
    changed_files = 0
    manifest_collections = []
    new_shards_state = {}
    for coll in cfg.COLLECTIONS:
        entry = {"key": coll["key"], "title": coll["title"], "version": coll["version"],
                 "site_package": coll["site_package"], "languages": []}
        for lang in coll["languages"]:
            gkey = f"{coll['key']}-{lang}"
            shard_dir = RECORDS / gkey
            shard_files = []
            if shard_dir.is_dir():
                for fp in shard_dir.iterdir():
                    m = SHARD_RE.match(fp.name)
                    if m:
                        shard_files.append((int(m.group(1)), fp))
            shard_files.sort()
            old_group_state = dict(old_shards_state.get(gkey) or {})
            skip_group = only is not None and gkey not in only
            shards_out = []
            group_count = 0
            group_plain = 0
            group_gzip = 0
            for si, src in shard_files:
                src_bytes = src.read_bytes()
                src_hash = hashlib.sha256(src_bytes).hexdigest()
                old = old_group_state.get(str(si)) or {}
                out_path = out_dir / f"{gkey}-{si}.json"
                gz_path = out_dir / f"{gkey}-{si}.json.gz"
                cached_ok = (not force and not skip_group and old.get("source_hash") == src_hash
                             and out_path.exists() and gz_path.exists())
                if cached_ok:
                    c = old.get("count", 0); plain_size = old.get("bytes", 0); gzip_size = old.get("gzip_bytes", 0)
                elif skip_group and out_path.exists() and gz_path.exists():
                    c = old.get("count", 0)
                    plain_size = old.get("bytes", out_path.stat().st_size)
                    gzip_size = old.get("gzip_bytes", gz_path.stat().st_size)
                else:
                    try:
                        records = json.loads(src_bytes.decode("utf-8"))
                    except Exception:
                        records = {}
                    recs = []
                    for name in sorted(records):
                        r = records[name]
                        recs.append([r.get("t", ""), r.get("u", ""), r.get("h") or [], r.get("a") or [], r.get("x", "")])
                    payload = {"version": 2, "collection": coll["key"], "language": lang,
                               "shard": si, "records": recs}
                    plain_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    gz_bytes = gzip.compress(plain_bytes, compresslevel=9, mtime=0)
                    if write_if(out_path, plain_bytes, binary=True):
                        changed_files += 1
                    if write_if(gz_path, gz_bytes, binary=True):
                        changed_files += 1
                    c = len(recs)
                    plain_size = len(plain_bytes)
                    gzip_size = len(gz_bytes)
                old_group_state[str(si)] = {"source_hash": src_hash, "count": c,
                                            "bytes": plain_size, "gzip_bytes": gzip_size}
                group_count += c; group_plain += plain_size; group_gzip += gzip_size
                shards_out.append({"i": si, "count": c,
                                   "url": f"/search/{gkey}-{si}.json.gz",
                                   "json_url": f"/search/{gkey}-{si}.json",
                                   "bytes": plain_size, "gzip_bytes": gzip_size})
            # prune stale shard outputs
            if not skip_group and not force:
                keep = {si for si, _ in shard_files}
                for old_si in list(old_group_state):
                    if int(old_si) not in keep and str(old_si) in old_group_state:
                        old_group_state.pop(str(old_si), None)
                for pattern in (f"{gkey}-*.json", f"{gkey}-*.json.gz"):
                    for old_fp in out_dir.glob(pattern):
                        m = re.match(re.escape(gkey) + r"-(\d+)\.json(?:\.gz)?$", old_fp.name)
                        if m and int(m.group(1)) not in keep:
                            try:
                                old_fp.unlink(); changed_files += 1
                            except OSError:
                                pass
            new_shards_state[gkey] = old_group_state
            counts[gkey] = group_count
            total_bytes += group_plain
            total_gzip_bytes += group_gzip
            entry["languages"].append({
                "key": gkey, "collection": coll["key"], "collection_title": coll["title"],
                "lang": lang, "label": cfg.LANG_LABELS.get(lang, lang),
                "count": group_count, "shards": shards_out,
                "bytes": group_plain, "gzip_bytes": group_gzip,
            })
        manifest_collections.append(entry)
    manifest = {"version": 2, "collections": manifest_collections}
    mtext = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
    if write_if(out_dir / "manifest.json", mtext):
        changed_files += 1
    new_state = {"shards": new_shards_state}
    if new_state != state:
        write_if(STATE, json.dumps(new_state, separators=(",", ":")))
    result = {"seconds": round(time.perf_counter() - t0, 3), "counts": counts,
              "bytes": total_bytes, "gzip_bytes": total_gzip_bytes,
              "changed_files": changed_files, "skipped": not changed_files and not force}
    if report:
        (GEN / "search-report.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    force = "--force" in sys.argv
    groups = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--groups=")]
    print(json.dumps(build(force=force, groups=groups or None), indent=2))
