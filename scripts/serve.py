#!/usr/bin/env python3
"""Static preview server with clean-URL fallback for the Hugging Face migrations."""
from __future__ import annotations
import argparse
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class CleanHandler(SimpleHTTPRequestHandler):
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
    handler = partial(CleanHandler, directory=args.dir)
    ThreadingHTTPServer((args.host, args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
