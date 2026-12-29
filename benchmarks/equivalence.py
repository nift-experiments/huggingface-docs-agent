#!/usr/bin/env python3
"""Compare incremental publication output with an equivalent clean build."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg
MEASURE = os.environ.get("HF_MEASURE", "/root/bin/measure.py")
PY_BIN = str(ROOT / ".venv" / "bin" / "python") if (ROOT / ".venv" / "bin" / "python").exists() else sys.executable

def run_build(label, cold=False):
    raw = ROOT / "benchmarks" / "raw"; raw.mkdir(parents=True, exist_ok=True)
    out = raw / f"eq-{label}.json"; log = raw / f"eq-{label}.log"
    cmd = [sys.executable, MEASURE, "--label", f"hf-{label}", "--out", str(out), "--cwd", str(ROOT), "--log", str(log)]
    for k in ("HF_SRC_ROOT", "HF_ENV_ROOT", "NIFT_BIN"):
        if os.environ.get(k): cmd += ["--env", f"{k}={os.environ[k]}"]
    cmd += ["--", PY_BIN, str(ROOT / "scripts" / "build.py"), "--profile"] + (["--cold"] if cold else [])
    subprocess.run(cmd, capture_output=True, text=True, timeout=7200, check=True)
    rec = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    try: br = json.loads((ROOT / "generated" / "build-report.json").read_text(encoding="utf-8"))
    except Exception: br = {}
    return {"measure": {k: rec.get(k) for k in ("rc", "wall_s", "user_s", "system_s", "max_rss_kib", "cg_peak_anon_mib")},
            "build_report": br}

def norm_bytes(data: bytes) -> bytes:
    # Python object reprs in upstream docstrings include process memory addresses.
    return re.sub(rb"0x[0-9a-fA-F]{6,}", b"0xADDR", data)


def hash_public(normalize=False):
    out = {}
    for p in sorted(cfg.PUBLIC.rglob("*")):
        if not p.is_file(): continue
        rel = p.relative_to(cfg.PUBLIC).as_posix()
        if rel.startswith("assets/"): continue
        data = p.read_bytes()
        if normalize: data = norm_bytes(data)
        out[rel] = hashlib.sha256(data).hexdigest()
    return out

def module_file(env_key, module):
    py = cfg.env_python({"env_key": env_key})
    p = subprocess.run([str(py), "-c", f"import {module} as m; print(m.__file__)"], capture_output=True, text=True)
    return Path(p.stdout.strip().splitlines()[-1])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "equivalence.json"))
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    guide = ROOT / "upstream" / "transformers" / "docs" / "source" / "en" / "quicktour.md"
    mod = module_file("hfhub", "huggingface_hub.file_download")
    g0 = guide.read_bytes(); m0 = mod.read_bytes()
    res = {}
    try:
        guide.write_bytes(g0 + b"\n\nEquivalence edit marker.\n")
        s = m0.decode("utf-8")
        i = s.find("def try_to_load_from_cache("); j = s.find('"""', i); k = s.find('"""', j + 3)
        s2 = s[:k] + "\n    Equivalence docstring marker.\n" + s[k:]
        mod.write_text(s2, encoding="utf-8")
        inc = run_build("equivalence-incremental")
        inc_hash = hash_public()
        inc_hash_norm = hash_public(normalize=True)
        inc_html = {}
        for p in sorted(cfg.PUBLIC.rglob("*.html")):
            rel = p.relative_to(cfg.PUBLIC).as_posix()
            if not rel.startswith("assets/"):
                inc_html[rel] = p.read_text(encoding="utf-8", errors="replace")
        cold = run_build("equivalence-clean", cold=True)
        clean_hash = hash_public()
        clean_hash_norm = hash_public(normalize=True)
        missing = sorted(set(inc_hash) - set(clean_hash))
        extra = sorted(set(clean_hash) - set(inc_hash))
        diff = sorted(k for k in set(inc_hash) & set(clean_hash) if inc_hash[k] != clean_hash[k])
        # diff samples for html files
        samples = {}
        for k in diff:
            if k.endswith(".html") and len(samples) < 10:
                cur = (cfg.PUBLIC / k).read_text(encoding="utf-8", errors="replace")
                old = inc_html.get(k, "")
                # find first differing region
                i = 0
                while i < min(len(old), len(cur)) and old[i] == cur[i]:
                    i += 1
                samples[k] = {"at": i, "inc": old[max(0, i-80):i+200], "clean": cur[max(0, i-80):i+200]}
        ndiff = sorted(k for k in set(inc_hash_norm) & set(clean_hash_norm) if inc_hash_norm[k] != clean_hash_norm[k])
        res = {"incremental": inc, "clean": cold, "inc_files": len(inc_hash), "clean_files": len(clean_hash),
               "missing": missing[:100], "missing_count": len(missing), "extra": extra[:100], "extra_count": len(extra),
               "diff": diff[:100], "diff_count": len(diff), "diff_samples": samples,
               "equivalent_raw": not (missing or extra or diff),
               "normalized_diff": ndiff[:100], "normalized_diff_count": len(ndiff),
               "equivalent_normalized": not (missing or extra or ndiff),
               "equivalent": not (missing or extra or ndiff), "diff_all": diff}
    finally:
        guide.write_bytes(g0); mod.write_bytes(m0)
        if not args.keep:
            run_build("equivalence-restore")
    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: res.get(k) for k in ("equivalent", "equivalent_raw", "equivalent_normalized", "inc_files", "clean_files", "diff_count", "normalized_diff_count", "missing_count", "extra_count", "diff", "normalized_diff", "missing")}, indent=2))
    for k, v in (res.get("diff_samples") or {}).items():
        print("SAMPLE", k, v["at"]); print("INC:", repr(v["inc"])); print("CLEAN:", repr(v["clean"]))

if __name__ == "__main__":
    main()
