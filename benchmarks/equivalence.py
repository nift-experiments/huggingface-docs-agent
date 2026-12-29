#!/usr/bin/env python3
"""Incremental-vs-clean publication equivalence for representative edits."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg

MEASURE = os.environ.get("HF_MEASURE", "/root/bin/measure.py")
PY_BIN = str(ROOT / ".venv" / "bin" / "python")
if not Path(PY_BIN).exists():
    PY_BIN = sys.executable
NIFT_BIN = os.environ.get("NIFT_BIN", "/root/bin/nift-4.24.0")


def env_args():
    out = []
    for k in ("HF_SRC_ROOT", "HF_ENV_ROOT", "NIFT_BIN"):
        v = os.environ.get(k)
        if v:
            out += ["--env", f"{k}={v}"]
    return out


def run_build(label, cold=False):
    rawdir = ROOT / "benchmarks" / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)
    out = rawdir / f"eq-{label}.json"
    log = rawdir / f"eq-{label}.log"
    cmd = [sys.executable, MEASURE, "--label", f"hf-eq-{label}", "--out", str(out), "--cwd", str(ROOT), "--log", str(log)]
    cmd += env_args() + ["--", PY_BIN, str(ROOT / "scripts" / "build.py")]
    if cold:
        cmd += ["--cold", "--profile"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    rec = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"rc": p.returncode}
    if rec.get("rc") != 0:
        raise RuntimeError(f"{label} failed rc={rec.get('rc')} log={log}")
    return rec


def hash_public():
    out = {}
    for p in sorted(cfg.PUBLIC.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(cfg.PUBLIC).as_posix()
        if rel.startswith("assets/"):
            continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def module_file(env_key, module):
    py = cfg.env_python({"env_key": env_key})
    p = subprocess.run([str(py), "-c", f"import {module} as m; print(m.__file__)"], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1000:])
    return Path(p.stdout.strip().splitlines()[-1])


class Edits:
    def __init__(self):
        self.saved = {}
    def edit(self, path: Path, transform):
        path = Path(path)
        if path not in self.saved:
            self.saved[path] = path.read_bytes()
        path.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8")
    def restore(self):
        for path, data in self.saved.items():
            path.write_bytes(data)
        self.saved.clear()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "equivalence.json"))
    args = ap.parse_args()
    guides = ROOT / "upstream" / "transformers" / "docs" / "source" / "en"
    ed = Edits()
    try:
        mod = module_file("hfhub", "huggingface_hub.file_download")
        ed.edit(guides / "quicktour.md", lambda s: s + "\n\nEquivalence edit marker.\n")
        def edit_doc(s):
            i = s.find("def try_to_load_from_cache("); j = s.find('"""', i); k = s.find('"""', j + 3)
            return s[:k] + "\n    Equivalence docstring marker.\n" + s[k:]
        ed.edit(mod, edit_doc)
        inc = run_build("incremental")
        inc_hash = hash_public()
        clean = run_build("clean", cold=True)
        clean_hash = hash_public()
        missing = sorted(set(inc_hash) - set(clean_hash))
        extra = sorted(set(clean_hash) - set(inc_hash))
        diff = sorted(k for k in set(inc_hash) & set(clean_hash) if inc_hash[k] != clean_hash[k])
        report = {"project": cfg.PROJECT, "incremental": inc, "clean": clean,
                  "inc_files": len(inc_hash), "clean_files": len(clean_hash),
                  "missing": missing[:50], "missing_count": len(missing),
                  "extra": extra[:50], "extra_count": len(extra),
                  "diff": diff[:50], "diff_count": len(diff),
                  "equivalent": not (missing or extra or diff)}
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("inc_files", "clean_files", "missing_count", "extra_count", "diff_count", "equivalent")}))
    finally:
        ed.restore()
        run_build("reset")


if __name__ == "__main__":
    main()
