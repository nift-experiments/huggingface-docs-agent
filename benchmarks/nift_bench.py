#!/usr/bin/env python3
"""Nift v4.24 full-build, scaling, targeting and incremental-mode benchmark."""
from __future__ import annotations
import argparse, json, os, re, shutil, statistics, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".nift" / "config.json"
TRACKED = ROOT / ".nift" / "tracked.json"
PUBLIC = ROOT / "public"
MEASURE = os.environ.get("HF_MEASURE", "/root/bin/measure.py")

def nift_bin():
    return os.environ.get("NIFT_BIN", "/root/bin/nift-4.24.0")

def tracked_names():
    return [e["name"] for e in json.loads(TRACKED.read_text(encoding="utf-8")).get("tracked", [])]

def load_cfg():
    return json.loads(CONFIG.read_text(encoding="utf-8"))

def write_cfg(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")

def clean_nift():
    for p in (ROOT / ".nift" / "public", ROOT / ".nift" / "generated", ROOT / ".nift" / "identity-stage1"):
        if p.exists(): shutil.rmtree(p)
    for p in (ROOT / ".nift").glob("*"):
        if p.name in ("config.json", "tracked.json"):
            continue
        if p.is_dir(): shutil.rmtree(p)
        else:
            try: p.unlink()
            except OSError: pass
    for name in tracked_names():
        for ext in (".html",):
            hp = PUBLIC / (name + ext)
            if hp.exists():
                try: hp.unlink()
                except OSError: pass

def run_measure(label, argv, env=None, timeout=7200):
    rawdir = ROOT / "benchmarks" / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)
    out = rawdir / f"{label}.json"
    log = rawdir / f"{label}.log"
    cmd = [sys.executable, MEASURE, "--label", label, "--out", str(out), "--cwd", str(ROOT), "--log", str(log)]
    run_env = {"NIFT_SKIP_PREPARE": "1"}
    run_env.update(env or {})
    for k, v in run_env.items():
        cmd += ["--env", f"{k}={v}"]
    cmd += ["--", *argv]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if not out.exists():
        return {"label": label, "rc": p.returncode, "error": (p.stdout + p.stderr)[-1000:]}
    rec = json.loads(out.read_text(encoding="utf-8"))
    try:
        txt = log.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"(all )?(\d+) files? (?:re)?built successfully", txt)
        rec["rebuilt"] = int(m.group(2)) if m else (0 if ("are up to date" in txt.lower() or "nothing to do" in txt.lower() or "no files" in txt.lower()) else None)
        tm = re.search(r"time taken: ([0-9.]+) seconds", txt)
        rec["nift_time_s"] = float(tm.group(1)) if tm else None
        m2 = re.search(r"affected files: ([^\n]+)", txt)
        rec["affected_preview"] = m2.group(1)[:300] if m2 else ""
        rec["log_tail"] = txt[-1200:]
    except Exception:
        pass
    return rec

def summarize(recs):
    vals = [r.get("wall_s") for r in recs if isinstance(r.get("wall_s"), (int, float))]
    mem = [r.get("cg_peak_anon_mib") for r in recs if isinstance(r.get("cg_peak_anon_mib"), (int, float))]
    return {
        "count": len(recs),
        "wall_s": {"values": vals, "median": round(statistics.median(vals), 4) if vals else None,
                   "min": round(min(vals), 4) if vals else None, "max": round(max(vals), 4) if vals else None},
        "cg_peak_anon_mib_median": round(statistics.median(mem), 2) if mem else None,
        "rc": [r.get("rc") for r in recs],
        "rebuilt": [r.get("rebuilt") for r in recs],
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "nift-bench.json"))
    ap.add_argument("--skip-workers", action="store_true")
    args = ap.parse_args()
    results = {"project": ROOT.name, "nift": "4.24.0", "host": os.uname().nodename, "sections": {}}
    original_cfg = load_cfg()
    cfg = load_cfg()
    cfg["config"]["incremental-mode"] = "hybrid"
    write_cfg(cfg)
    try:
        # 1. worker scaling full cold builds (3 repeats each)
        workers = [1, 2, 4, 8]
        wres = {}
        if not args.skip_workers:
            for w in workers:
                cfg = load_cfg(); cfg["config"]["build-threads"] = w; write_cfg(cfg)
                recs = []
                for r in range(1, 4):
                    clean_nift()
                    recs.append(run_measure(f"full-cold-w{w}-r{r}", [nift_bin(), "build", "--all"]))
                wres[str(w)] = {"runs": recs, "summary": summarize(recs)}
            results["sections"]["worker_scaling"] = wres
        # restore default 8 workers for later tests
        cfg = load_cfg(); cfg["config"]["build-threads"] = 8; cfg["config"]["incremental-mode"] = "hybrid"; write_cfg(cfg)

        # 2. incremental mode no-op, edit, touched mtime
        modes = {}
        for mode in ("hybrid", "hash", "modified"):
            cfg = load_cfg(); cfg["config"]["incremental-mode"] = mode; write_cfg(cfg)
            clean_nift()
            baseline = run_measure(f"mode-{mode}-full", [nift_bin(), "build", "--all"])
            noops = [run_measure(f"mode-{mode}-noop-{i}", [nift_bin(), "build"]) for i in range(1, 4)]
            # edit one route context dependency for quicktour page
            route = ROOT / "generated" / "data" / "routes" / "docs/transformers/main/en/quicktour.json"
            orig = route.read_text(encoding="utf-8")
            obj = json.loads(orig)
            obj["title"] = obj.get("title", "Quickstart") + " (benchmark edit)"
            route.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            try:
                edit_run = run_measure(f"mode-{mode}-route-edit", [nift_bin(), "build"])
            finally:
                route.write_text(orig, encoding="utf-8")
            restore_run = run_measure(f"mode-{mode}-route-restore", [nift_bin(), "build"])
            # touch all upstream docs mtimes (metadata change; hybrid should verify hashes and no-op)
            t0 = time.time()
            for p in (ROOT / "upstream").rglob("*"):
                if p.is_file():
                    os.utime(p, None)
            touch_time = round(time.time() - t0, 3)
            touched = run_measure(f"mode-{mode}-touched", [nift_bin(), "build"])
            # second no-op after touch
            touched2 = run_measure(f"mode-{mode}-touched-noop", [nift_bin(), "build"])
            modes[mode] = {"baseline": baseline, "noop": noops, "noop_summary": summarize(noops),
                           "route_edit": edit_run, "route_restore": restore_run,
                           "touch_mtime_seconds": touch_time, "touched": touched, "touched_noop": touched2}
        results["sections"]["incremental_modes"] = modes

        # 3. targeted builds (up-to-date and forced render)
        cfg = load_cfg(); cfg["config"]["build-threads"] = 8; cfg["config"]["incremental-mode"] = "hybrid"; write_cfg(cfg)
        clean_nift(); run_measure("target-baseline", [nift_bin(), "build", "--all"])
        all_names = tracked_names()
        simple = "docs/transformers/main/en/quicktour"
        api_page = "docs/huggingface_hub/main/en/package_reference/cache"
        # complex page: largest generated page by body bytes
        body_dir = ROOT / "generated" / "bodies"
        complex_page = max(((p.relative_to(body_dir).as_posix()[:-5], p.stat().st_size) for p in body_dir.rglob("*.html")), key=lambda x: x[1])[0]
        tabs_page = "docs/transformers/main/en/model_doc/olmoe"
        ten = [n for n in all_names if n.startswith("docs/huggingface_hub/main/en/")][:10]
        hundred = [n for n in all_names if n.startswith("docs/transformers/main/en/")][:100]
        target_sets = {
            "single_guide": [simple], "single_api": [api_page], "single_complex": [complex_page],
            "single_tabs": [tabs_page], "ten_pages": ten, "hundred_pages": hundred,
        }
        target_res = {}
        for key, names in target_sets.items():
            # up-to-date run
            uptodate = run_measure(f"target-{key}-uptodate", [nift_bin(), "build", *names])
            forced = []
            for r in range(1, 4):
                for n in names:
                    hp = PUBLIC / (n + ".html")
                    if hp.exists(): hp.unlink()
                forced.append(run_measure(f"target-{key}-forced-r{r}", [nift_bin(), "build", *names]))
            target_res[key] = {"names": names[:12], "name_count": len(names), "uptodate": uptodate,
                               "forced_runs": forced, "forced_summary": summarize(forced)}
        results["sections"]["targeted"] = target_res

        # 4. template engine VM vs legacy
        cfg = load_cfg(); cfg["config"]["build-threads"] = 8; write_cfg(cfg)
        clean_nift()
        vm_full = run_measure("vm-strict-full", [nift_bin(), "build", "--all"], env={"NIFT_VM_TEMPLATES": "1"})
        # VM on one small page
        hp = PUBLIC / (simple + ".html")
        if hp.exists(): hp.unlink()
        vm_small = run_measure("vm-strict-small-page", [nift_bin(), "build", simple], env={"NIFT_VM_TEMPLATES": "1"})
        results["sections"]["template_engine"] = {"legacy": "default; see worker scaling and targeted results",
                                                   "vm_strict_full": vm_full, "vm_strict_small_page": vm_small}
        # restore legacy clean baseline state
        clean_nift(); run_measure("restore-legacy-full", [nift_bin(), "build", "--all"])
    finally:
        write_cfg(original_cfg)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: (list(v.keys()) if isinstance(v, dict) else v) for k, v in results["sections"].items()}, indent=2))

if __name__ == "__main__":
    main()
