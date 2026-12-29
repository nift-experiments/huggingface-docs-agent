#!/usr/bin/env python3
"""Static preview server with clean-URL fallback for the Hugging Face migrations."""
from __future__ import annotations
import argparse
import os
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class CleanHandler(SimpleHTTPRequestHandler):
    redirects = {}

    def _clean_exists(self, p):
        base = Path(self.directory)
        clean = p.lstrip("/")
        if not clean:
            return (base / "index.html").is_file()
        cands = [base / clean / "index.html"] if p.endswith("/") else [base / clean, base / (clean + ".html"), base / clean / "index.html"]
        return any(c.is_file() for c in cands)

    def do_GET(self):
        u = urlsplit(self.path)
        p = unquote(u.path)
        target = self.redirects.get(p) or self.redirects.get(p.rstrip("/"))
        if target:
            loc = target + (("?" + u.query) if u.query else "")
            self.send_response(301)
            self.send_header("Location", loc)
            self.end_headers()
            return
        if not self._clean_exists(p) and not p.startswith(("/assets/", "/search/", "/api/", "/nav/")):
            import re
            from urllib.parse import urlunsplit
            m = re.match(r"^/docs/([^/]+)/([^/]+)/([^/]+)/(.*)$", p)
            if m and m.group(3) != "en" and not p.endswith((".md", ".json")):
                pkg, ver, lang, rel = m.groups()
                for cand in (f"/docs/{pkg}/{ver}/en/{rel}", f"/docs/{pkg}/{ver}/en/{rel.rstrip('/')}/overview"):
                    if self._clean_exists(cand):
                        loc = cand + (("?" + u.query) if u.query else "") + (("#" + u.fragment) if u.fragment else "")
                        self.send_response(302)
                        self.send_header("Location", loc)
                        self.end_headers()
                        return
        return super().do_GET()

    def translate_path(self, path):
        base = Path(self.directory)
        p = unquote(urlsplit(path).path)
        clean = p.lstrip("/")
        cands = []
        if not clean:
            cands = [base / "index.html"]
        elif p.endswith("/"):
            cands = [base / clean / "index.html"]
        else:
            cands = [base / clean, base / (clean + ".html"), base / clean / "index.html"]
        for c in cands:
            if c.is_file():
                return str(c)
        return super().translate_path(path)

    def log_message(self, fmt, *args):
        if os.environ.get("HF_SERVE_LOG"):
            super().log_message(fmt, *args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--dir", default=str(ROOT / "public"))
    args = ap.parse_args()
    try:
        CleanHandler.redirects = json.loads((Path(args.dir) / "redirects.json").read_text(encoding="utf-8"))
    except Exception:
        CleanHandler.redirects = {}
    handler = partial(CleanHandler, directory=args.dir)
    ThreadingHTTPServer((args.host, args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
