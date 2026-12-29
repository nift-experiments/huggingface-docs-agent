#!/usr/bin/env python3
"""Complete measured publication pipeline for the Hugging Face Nift migration."""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import siteconfig as cfg
import build_search
import exports

GEN = cfg.GENERATED
PUBLIC = cfg.PUBLIC


def nift_bin():
    return os.environ.get("NIFT_BIN") or shutil.which("nift") or "nift"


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


def clean_cold():
    t0 = time.perf_counter()
    for p in (GEN, ROOT / ".nift" / "public", ROOT / ".nift" / "identity-stage1",
              PUBLIC / "docs", PUBLIC / "search", PUBLIC / "api", PUBLIC / "nav"):
        if p.exists():
            shutil.rmtree(p)
    for p in (ROOT / ".nift").glob("*"):
        if p.name in ("config.json",):
            continue
        if p.is_file() or p.is_dir():
            try:
                if p.is_dir(): shutil.rmtree(p)
                else: p.unlink()
            except Exception:
                pass
    for pat in ("*.html", "sitemap.xml", "llms.txt", "llms-full.txt", "*.md"):
        for hp in list(PUBLIC.glob(pat)):
            try: hp.unlink()
            except Exception: pass
    for d in sorted((p for p in PUBLIC.rglob("*") if p.is_dir()), key=lambda x: len(x.parts), reverse=True):
        if (PUBLIC / "assets") == d or (PUBLIC / "assets") in d.parents:
            continue
        try: d.rmdir()
        except OSError: pass
    return round(time.perf_counter() - t0, 3)


def publish_assets():
    """Copy non-page upstream documentation assets (images, etc.) to public routes."""
    t0 = time.perf_counter()
    copied = 0
    total_bytes = 0
    state_path = GEN / "state" / "assets-state.json"
    old_state = {}
    try:
        old_state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        old_state = {}
    new_state = {}
    for coll in cfg.COLLECTIONS:
        for lang in coll["languages"]:
            src_root = cfg.docs_dir(coll, lang)
            dst_root = PUBLIC / "docs" / coll["site_package"] / coll["version"] / lang
            if not src_root.exists():
                continue
            for p in src_root.rglob("*"):
                if not p.is_file():
                    continue
                if p.suffix in (".md", ".mdx", ".rst", ".pyc", ".pyo"):
                    continue
                if "__pycache__" in p.parts:
                    continue
                if p.name in ("_toctree.yml", "_config.py", "_redirects.yml") or p.name.startswith("."):
                    continue
                rel = p.relative_to(src_root)
                key = f"{coll['key']}/{lang}/{rel.as_posix()}"
                try:
                    st = p.stat()
                    sig = [st.st_size, st.st_mtime_ns]
                except OSError:
                    continue
                out = dst_root / rel
                new_state[key] = sig
                if old_state.get(key) == sig and out.exists():
                    try:
                        if out.stat().st_size == st.st_size:
                            total_bytes += st.st_size
                            continue
                    except OSError:
                        pass
                try:
                    data = p.read_bytes()
                except Exception:
                    continue
                if out.exists():
                    try:
                        if out.read_bytes() == data:
                            total_bytes += len(data)
                            continue
                    except OSError:
                        pass
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                copied += 1
                total_bytes += len(data)
    try:
        if new_state != old_state:
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(new_state, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass
    return {"seconds": round(time.perf_counter() - t0, 3), "copied": copied, "bytes": total_bytes}


def prune_stale_html():
    t0 = time.perf_counter()
    tracked = []
    try:
        tracked = [e["name"] for e in json.loads((ROOT / ".nift" / "tracked.json").read_text()).get("tracked", [])]
    except Exception:
        return {"seconds": 0.0, "removed": 0, "skipped": True}
    allowed = set(tracked)
    removed = 0
    for hp in list(PUBLIC.rglob("*.html")):
        rel = hp.relative_to(PUBLIC).as_posix()
        name = rel[:-5]
        if name not in allowed:
            try:
                hp.unlink(); removed += 1
            except OSError:
                pass
    return {"seconds": round(time.perf_counter() - t0, 3), "removed": removed}


def run_prepare(extra=()):
    t0 = time.perf_counter()
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "prepare.py"), *extra],
                          cwd=ROOT, capture_output=True, text=True)
    wall = round(time.perf_counter() - t0, 3)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout[-2000:] + "\n" + proc.stderr[-4000:] + "\n")
        raise SystemExit(proc.returncode)
    try:
        summary = json.loads(proc.stdout.strip().splitlines()[-1])
    except Exception:
        summary = {"stdout": proc.stdout[-1000:]}
    return {"seconds": wall, **summary}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--full-extract", action="store_true")
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--skip-exports", action="store_true")
    ap.add_argument("--skip-nift", action="store_true")
    ap.add_argument("--no-report", action="store_true")
    ap.add_argument("--profile", action="store_true")
    args = ap.parse_args()
    total0 = time.perf_counter()
    report = {"pipeline": cfg.VARIANT, "project": cfg.PROJECT, "nift": cfg.NIFT_VERSION}
    if args.cold:
        report["clean"] = clean_cold()
    report["assets"] = publish_assets()
    if not args.skip_prepare:
        extra = []
        if args.force or args.full: extra.append("--force")
        if args.full_extract or args.cold: extra.append("--full-extract")
        report["prepare"] = run_prepare(extra)
    if not args.skip_nift:
        t0 = time.perf_counter()
        env = os.environ.copy(); env["NIFT_SKIP_PREPARE"] = "1"
        cmd = [nift_bin(), "build"]
        if args.cold or args.full or args.force:
            cmd.append("--all")
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
        (GEN / "state").mkdir(parents=True, exist_ok=True)
        (GEN / "state" / "nift-build.log").write_text(proc.stdout + proc.stderr)
        report["nift_build_seconds"] = round(time.perf_counter() - t0, 3)
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout[-2000:] + "\n" + proc.stderr[-4000:] + "\n")
            raise SystemExit(proc.returncode)
        if args.cold or (report.get("prepare") or {}).get("tracked_changed", True):
            report["prune"] = prune_stale_html()
        else:
            report["prune"] = {"seconds": 0.0, "removed": 0, "skipped": True}
    if not args.skip_search:
        report["search"] = build_search.build(force=args.cold or args.force)
    if not args.skip_exports:
        report["exports"] = exports.run(force=args.cold or args.force)
    report["total_seconds"] = round(time.perf_counter() - total0, 3)
    if args.profile or args.cold or args.full or args.force:
        files = [p for p in PUBLIC.rglob("*") if p.is_file()] if PUBLIC.exists() else []
        report["output_files"] = len(files)
        report["output_bytes"] = sum(p.stat().st_size for p in files)
        report["html_pages"] = sum(1 for p in files if p.suffix == ".html")
    (GEN / "state").mkdir(parents=True, exist_ok=True)
    write_if(GEN / "build-report.json", json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
