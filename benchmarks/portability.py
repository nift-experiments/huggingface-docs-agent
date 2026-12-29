#!/usr/bin/env python3
"""Portability, mtime robustness, recovery and interruption benchmarks."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

MEASURE = os.environ.get("HF_MEASURE", "/root/bin/measure.py")
NIFT_BIN = os.environ.get("NIFT_BIN", "/root/bin/nift-4.24.0")


def run_measure(label, argv, cwd, env=None):
    raw = Path(cwd) / "benchmarks" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    out = raw / f"{label}.json"; log = raw / f"{label}.log"
    cmd = [sys.executable, MEASURE, "--label", label, "--out", str(out), "--cwd", str(cwd), "--log", str(log)]
    run_env = {"NIFT_SKIP_PREPARE": "1"}
    run_env.update(env or {})
    for k, v in run_env.items(): cmd += ["--env", f"{k}={v}"]
    cmd += ["--", *argv]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    rec = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"label": label, "rc": p.returncode, "error": (p.stdout + p.stderr)[-1000:]}
    try:
        txt = log.read_text(encoding="utf-8", errors="replace")
        rec["log_tail"] = txt[-1500:]
        import re
        m = re.search(r"(\d+) files rebuilt", txt)
        rec["rebuilt"] = int(m.group(1)) if m else (0 if ("nothing to do" in txt.lower() or "no files" in txt.lower() or "0 files" in txt) else None)
    except Exception:
        pass
    return rec


def hash_tracked_html(root: Path):
    tracked = json.loads((root / ".nift" / "tracked.json").read_text(encoding="utf-8")).get("tracked", [])
    out = {}
    for e in tracked:
        p = root / "public" / (e["name"] + ".html")
        out[e["name"]] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="/root/hf-portability")
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "portability.json"))
    args = ap.parse_args()
    dest = Path(args.target)
    if dest.exists(): shutil.rmtree(dest)
    # copy project without .venv (same host, new path)
    ignore = shutil.ignore_patterns(".venv", "benchmarks")
    shutil.copytree(ROOT, dest, ignore=ignore)
    # use source venv python by symlinking .venv path? Nift does not need it; prepare script uses sys.executable from original venv if invoked with absolute
    res = {"source_root": str(ROOT), "moved_root": str(dest), "scenarios": {}}
    baseline = hash_tracked_html(ROOT)
    res["baseline_html_files"] = len(baseline)

    # 1 no-op in moved checkout
    res["scenarios"]["moved_noop"] = run_measure("port-moved-noop", [NIFT_BIN, "build"], dest)

    # 2 touch all upstream/source + generated files mtimes, hybrid build
    t0 = time.time(); touched = 0
    for sub in ("upstream", "generated/data", "generated/bodies", "generated/meta", "generated/nav", "generated/site", "templates"):
        d = dest / sub
        if not d.exists(): continue
        for p in d.rglob("*"):
            if p.is_file():
                os.utime(p, None); touched += 1
    res["touch_files"] = touched; res["touch_seconds"] = round(time.time() - t0, 3)
    res["scenarios"]["touched_hybrid"] = run_measure("port-touched-hybrid", [NIFT_BIN, "build"], dest)

    # 3 modified mode in a separate copy with touched files (expected mtime invalidation)
    dest2 = Path(str(dest) + "-modified")
    if dest2.exists(): shutil.rmtree(dest2)
    shutil.copytree(dest, dest2)
    cfg_p = dest2 / ".nift" / "config.json"
    conf = json.loads(cfg_p.read_text(encoding="utf-8")); conf["config"]["incremental-mode"] = "modified"; cfg_p.write_text(json.dumps(conf, indent=2) + "\n", encoding="utf-8")
    run_measure("port-modified-populate", [NIFT_BIN, "build", "--all"], dest2)
    for sub in ("upstream", "generated/data", "generated/bodies", "generated/meta", "generated/nav", "generated/site", "templates"):
        d = dest2 / sub
        if d.exists():
            for p in d.rglob("*"):
                if p.is_file(): os.utime(p, None)
    res["scenarios"]["touched_modified"] = run_measure("port-touched-modified", [NIFT_BIN, "build"], dest2)
    shutil.rmtree(dest2)

    # 4 graceful interruption and resumption
    # clean Nift derived state in moved copy, then start build and interrupt after a short delay
    for p in (dest / ".nift" / "public", dest / ".nift" / "generated", dest / ".nift" / "identity-stage1"):
        if p.exists(): shutil.rmtree(p)
    for p in (dest / ".nift").glob("*"):
        if p.name not in ("config.json", "tracked.json"):
            if p.is_dir(): shutil.rmtree(p)
            else:
                try: p.unlink()
                except OSError: pass
    for e in json.loads((dest / ".nift" / "tracked.json").read_text(encoding="utf-8")).get("tracked", []):
        hp = dest / "public" / (e["name"] + ".html")
        if hp.exists(): hp.unlink()
    log = dest / "benchmarks" / "raw" / "port-interrupt.log"; log.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    env_skip = os.environ.copy(); env_skip["NIFT_SKIP_PREPARE"] = "1"
    p = subprocess.Popen([NIFT_BIN, "build", "--all"], cwd=dest, env=env_skip, stdout=open(log, "wb"), stderr=subprocess.STDOUT)
    time.sleep(0.18)
    p.send_signal(signal.SIGINT)
    try:
        rc = p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        p.kill(); rc = p.wait()
    interrupt_s = round(time.perf_counter() - t0, 3)
    present_after = sum(1 for n, h in hash_tracked_html(dest).items() if h is not None)
    res["scenarios"]["interrupted"] = {"rc": rc, "elapsed_s": interrupt_s, "html_present_after_interrupt": present_after,
                                       "log_tail": log.read_text(encoding="utf-8", errors="replace")[-1000:]}
    res["scenarios"]["resumed"] = run_measure("port-resumed", [NIFT_BIN, "build"], dest)
    resumed_hashes = hash_tracked_html(dest)
    missing = [k for k, v in resumed_hashes.items() if v is None]
    diff = [k for k in baseline if baseline[k] != resumed_hashes.get(k)]
    res["resume_check"] = {"tracked": len(baseline), "missing_after_resume": missing[:20], "missing_count": len(missing),
                           "hash_diff_count": len(diff), "hash_diff_samples": diff[:20],
                           "equivalent_to_baseline": not missing and not diff}

    # 5 repeated agent-style no-op sessions
    noops = [run_measure(f"port-session-noop-{i}", [NIFT_BIN, "build"], dest) for i in range(1, 4)]
    res["scenarios"]["repeated_sessions"] = noops

    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: (v.get("rebuilt") if isinstance(v, dict) else v) for k, v in res["scenarios"].items()}, indent=2))
    print("resume_check", res["resume_check"])

if __name__ == "__main__":
    main()
