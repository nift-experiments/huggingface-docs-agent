#!/usr/bin/env python3
"""Persistent extraction worker daemon.

Imports doc-builder and the documented Python package once, then forks a
short-lived child per extraction request so repeated guide/documentation edits
do not pay process startup and package-import cost. The caller stops and
restarts the daemon when package source or extraction code changes.
"""
from __future__ import annotations
import argparse, importlib, json, os, signal, socket, sys, traceback

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", required=True)
    ap.add_argument("--package", required=True)
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--is-python", action="store_true")
    args = ap.parse_args()
    os.chdir(args.cwd)
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    cwd = os.getcwd()
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    from doc_builder.mock_imports import get_registry_mock_deps, mock_deps
    if args.is_python:
        registry = get_registry_mock_deps(args.package)
        if registry:
            mock_deps(registry)
        importlib.import_module(args.package)
    # Warm imports used by extract_worker.main() so forked children inherit them.
    import doc_builder.autodoc  # noqa: F401
    import doc_builder.build_doc  # noqa: F401
    import doc_builder.convert_md_to_mdx  # noqa: F401
    import doc_builder.convert_rst_to_mdx  # noqa: F401
    path = args.socket
    try:
        os.unlink(path)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(16)
    with open(path + ".pid", "w") as f:
        f.write(str(os.getpid()))
    stop = False
    def handle_term(signum, frame):
        nonlocal stop
        stop = True
        try:
            srv.close()
        except Exception:
            pass
    signal.signal(signal.SIGTERM, handle_term)
    signal.signal(signal.SIGINT, handle_term)
    import extract_worker
    while not stop:
        try:
            conn, _ = srv.accept()
        except OSError:
            break
        with conn:
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
            if not buf:
                continue
            try:
                req = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
                worker_args = req.get("args") or []
            except Exception as e:
                conn.sendall((json.dumps({"returncode": 2, "stdout": "", "stderr": f"bad request: {e}"}) + "\n").encode())
                continue
            r, w = os.pipe()
            pid = os.fork()
            if pid == 0:
                try:
                    os.close(r)
                    os.dup2(w, 1)
                    os.dup2(w, 2)
                    os.close(w)
                    sys.argv = ["extract_worker.py", *worker_args]
                    try:
                        extract_worker.main()
                        code = 0
                    except SystemExit as e:
                        code = int(e.code) if isinstance(e.code, int) else 1
                    except BaseException:
                        traceback.print_exc()
                        code = 1
                    sys.stdout.flush(); sys.stderr.flush()
                    os._exit(code)
                except BaseException:
                    os._exit(3)
            else:
                os.close(w)
                chunks = []
                while True:
                    data = os.read(r, 65536)
                    if not data:
                        break
                    chunks.append(data)
                os.close(r)
                _, status = os.waitpid(pid, 0)
                rc = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else (status >> 8)
                out = b"".join(chunks).decode("utf-8", errors="replace")
                resp = {"returncode": rc, "stdout": out, "stderr": ""}
                try:
                    conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                except OSError:
                    pass
    try:
        os.unlink(path)
    except OSError:
        pass
    try:
        os.unlink(path + ".pid")
    except OSError:
        pass


if __name__ == "__main__":
    main()
