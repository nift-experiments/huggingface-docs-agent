#!/usr/bin/env python3
"""Interruption and recovery checks for prepare and export stages."""
from __future__ import annotations
import argparse, hashlib, json, os, signal, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg
NIFT_BIN = os.environ.get("NIFT_BIN", "/root/bin/nift-4.24.0")


def hashes():
    out = {}
    for p in sorted(cfg.PUBLIC.rglob("*")):
        if not p.is_file(): continue
        rel = p.relative_to(cfg.PUBLIC).as_posix()
        if rel.startswith("assets/"): continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def run_build(label):
    env = os.environ.copy(); env["NIFT_SKIP_PREPARE"] = "1"
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], cwd=ROOT, env=env, capture_output=True, text=True, timeout=7200)
    return {"label": label, "rc": p.returncode, "wall_s": round(time.perf_counter()-t0, 3), "log_tail": (p.stdout+p.stderr)[-1200:]}


def interrupt(label, argv, delay):
    env = os.environ.copy(); env["NIFT_SKIP_PREPARE"] = "1"
    t0 = time.perf_counter()
    p = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(delay)
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGINT)
    except ProcessLookupError:
        pass
    try:
        rc = p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        try: os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except Exception: pass
        rc = p.wait()
    return {"label": label, "rc": rc, "elapsed_s": round(time.perf_counter()-t0, 3)}


def diff_hash(base, cur):
    return {"missing": sorted(set(base)-set(cur))[:20], "missing_count": len(set(base)-set(cur)),
            "extra": sorted(set(cur)-set(base))[:20], "extra_count": len(set(cur)-set(base)),
            "diff": sorted(k for k in set(base)&set(cur) if base[k] != cur[k])[:20],
            "diff_count": len([k for k in set(base)&set(cur) if base[k] != cur[k]])}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=str(ROOT/"benchmarks"/"results"/"recovery.json")); args=ap.parse_args()
    base = hashes()
    res = {"project": cfg.PROJECT, "baseline_files": len(base)}
    # Interrupt a cold full build during extraction/prepare, then recover with incremental build.
    res["prepare_interrupt"] = interrupt("prepare-interrupt", [sys.executable, str(ROOT/"scripts"/"build.py"), "--cold"], 2.0)
    res["prepare_recovery"] = run_build("prepare-recovery")
    h = hashes(); res["prepare_equivalent"] = diff_hash(base, h)
    # Interrupt a forced export pass, then recover.
    res["export_interrupt"] = interrupt("export-interrupt", [sys.executable, str(ROOT/"scripts"/"exports.py"), "--force"], 0.6)
    res["export_recovery"] = run_build("export-recovery")
    h = hashes(); res["export_equivalent"] = diff_hash(base, h)
    res["pass"] = (res["prepare_recovery"]["rc"] == 0 and res["export_recovery"]["rc"] == 0
                   and res["prepare_equivalent"]["missing_count"] == 0 and res["prepare_equivalent"]["extra_count"] == 0
                   and res["prepare_equivalent"]["diff_count"] == 0 and res["export_equivalent"]["missing_count"] == 0
                   and res["export_equivalent"]["extra_count"] == 0 and res["export_equivalent"]["diff_count"] == 0)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k: res.get(k) for k in ("prepare_interrupt","prepare_recovery","prepare_equivalent","export_interrupt","export_recovery","export_equivalent","pass")}, indent=2)[:4000])
    if not res["pass"]: raise SystemExit(1)

if __name__ == "__main__": main()
