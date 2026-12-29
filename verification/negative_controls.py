#!/usr/bin/env python3
"""Inject controlled faults into a hardlinked copy and confirm verification catches each one."""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare_copy(tmp: Path):
    # scripts must be copied (not symlinked) because siteconfig resolves ROOT from its own path
    shutil.copytree(ROOT / "scripts", tmp / "scripts")
    for name in ("generated", "upstream", ".nift"):
        src = ROOT / name
        if src.exists():
            try:
                os.symlink(src, tmp / name)
            except FileExistsError:
                pass
    subprocess.run(["cp", "-al", str(ROOT / "public"), str(tmp / "public")], check=True)
    (tmp / "verification").mkdir(parents=True, exist_ok=True)
    for name in ("verify.py", "verify_api.py"):
        shutil.copy2(ROOT / "verification" / name, tmp / "verification" / name)


def run_verify(tmp: Path, python: str, which: str):
    out = tmp / "verification" / f"{which}-report.json"
    subprocess.run([python, str(tmp / "verification" / f"{which}.py"), "--out", str(out)],
                   capture_output=True, text=True, cwd=str(tmp))
    return json.loads(out.read_text(encoding="utf-8"))


def replace_file(p: Path, text: str):
    if p.exists() or p.is_symlink():
        p.unlink()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def login(tmp: Path, which="verify"):
    # ensure a baseline report exists for the control check
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--out", default=str(ROOT / "verification" / "negative-controls.json"))
    ap.add_argument("--control", default="", help="run a single control for debugging")
    args = ap.parse_args()
    results = {}
    controls = ["missing_html", "token_and_link_leak", "api_symbol_omission", "search_gzip_corruption", "redirect_target_missing"]
    if args.control:
        controls = [args.control]
    for control in controls:
        with tempfile.TemporaryDirectory(prefix="hf-neg-") as td:
            tmp = Path(td)
            prepare_copy(tmp)
            injected = {}
            if control == "missing_html":
                (tmp / "public/docs/transformers/main/en/quicktour.html").unlink()
                injected = {"removed": "docs/transformers/main/en/quicktour.html"}
            elif control == "token_and_link_leak":
                bad_links = "<a href=\"/docs/__negative_control__\">bad link</a>" * 100
                replace_file(tmp / "public/docs/transformers/main/en/quicktour.html",
                             "<!doctype html><html><head><title>Quickstart</title></head><body><h1>Quickstart</h1>"
                             + bad_links + "<span>NIFTCMP</span></body></html>")
                injected = {"injected_token": "NIFTCMP", "injected_link": "/docs/__negative_control__"}
            elif control == "api_symbol_omission":
                idx = json.loads((tmp / "public/api/huggingface_hub-en.json").read_text(encoding="utf-8"))
                pg = idx["pages"][0]
                p = tmp / "public" / pg["api"].lstrip("/")
                payload = json.loads(p.read_text(encoding="utf-8"))
                if payload.get("symbols"):
                    payload["symbols"] = payload["symbols"][1:]
                else:
                    payload["symbols"] = []
                replace_file(p, json.dumps(payload))
                injected = {"truncated": pg["api"]}
            elif control == "search_gzip_corruption":
                gz = next((tmp / "public/search").glob("*.json.gz"))
                if gz.exists() or gz.is_symlink():
                    gz.unlink()
                gz.write_bytes(b"not a gzip stream")
                injected = {"corrupted": gz.name}
            elif control == "redirect_target_missing":
                rp = tmp / "public/redirects.json"
                red = json.loads(rp.read_text(encoding="utf-8"))
                key = sorted(red)[0]
                red[key] = "/docs/__missing_redirect_target__"
                replace_file(rp, json.dumps(red))
                injected = {"redirect": key, "target": red[key]}
            if control == "api_symbol_omission":
                rep = run_verify(tmp, args.python, "verify_api")
                caught = rep.get("issue_count", 0) > 0
                detail = {"issue_count": rep.get("issue_count"), "sample": (rep.get("issues") or [])[:3]}
            else:
                rep = run_verify(tmp, args.python, "verify")
                c = rep.get("checks", {})
                issues = rep.get("issues", [])
                caught = False
                detail = {"issues": issues}
                if control == "missing_html":
                    caught = any("missing html" in str(x) for x in issues)
                elif control == "token_and_link_leak":
                    caught = any("token/component leaks" in str(x) for x in issues) and any(
                        x.get("target") == "/docs/__negative_control__" for x in (c.get("links", {}).get("broken_top") or []))
                elif control == "search_gzip_corruption":
                    caught = any("search shard issues" in str(x) for x in issues) and c.get("search", {}).get("shard_issue_count", 0) > 0
                elif control == "redirect_target_missing":
                    caught = any("redirect target issues" in str(x) for x in issues) and c.get("redirects", {}).get("issue_count", 0) > 0
            results[control] = {"injected": injected, "caught": bool(caught), "detail": detail}
            print(control, "caught=", bool(caught), flush=True)
    ok = all(v["caught"] for v in results.values())
    report = {"variant": "faithful" if ROOT.name == "huggingface-docs" else "agent",
              "all_caught": ok, "controls": results}
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"all_caught": ok, "controls": {k: v["caught"] for k, v in results.items()}}, indent=2))
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
