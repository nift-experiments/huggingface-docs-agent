#!/usr/bin/env python3
"""Local static serving latency and throughput benchmark."""
from __future__ import annotations
import argparse, concurrent.futures, http.client, json, statistics, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def req(host, port, path):
    t0 = time.perf_counter()
    c = http.client.HTTPConnection(host, port, timeout=10)
    c.request("GET", path)
    r = c.getresponse(); data = r.read(); c.close()
    return r.status, len(data), time.perf_counter() - t0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "serve-bench.json"))
    ap.add_argument("--seconds", type=float, default=4.0)
    ap.add_argument("--concurrency", type=int, default=16)
    args = ap.parse_args()
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "serve.py"), "--port", str(args.port), "--dir", str(ROOT / "public")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                st, _, _ = req("127.0.0.1", args.port, "/")
                if st == 200: break
            except Exception:
                time.sleep(0.1)
        paths = {
            "home": "/",
            "guide_html": "/docs/transformers/main/en/quicktour",
            "api_page_html": "/docs/huggingface_hub/main/en/package_reference/cache",
            "complex_html": "/docs/transformers/main/en/main_classes/tokenizer",
            "search_manifest": "/search/manifest.json",
            "search_shard_gz": "/search/transformers-en-0.json.gz",
            "search_shard_json": "/search/transformers-en-0.json",
            "api_index": "/api/transformers-en.json",
            "api_page": "/api/huggingface_hub-en/package_reference/cache.json",
            "nav_json": "/nav/transformers-en.json",
            "llms_txt": "/docs/transformers/main/en/llms.txt",
            "asset_js": "/assets/site.js",
            "asset_css": "/assets/site.css",
        }
        latency = {}
        for name, path in paths.items():
            vals = []
            sizes = []
            for _ in range(20):
                st, n, dt = req("127.0.0.1", args.port, path)
                if st != 200: raise RuntimeError(f"{path} -> {st}")
                vals.append(dt); sizes.append(n)
            vals_sorted = sorted(vals)
            latency[name] = {"path": path, "bytes": sizes[0], "median_ms": round(statistics.median(vals) * 1000, 3),
                             "p95_ms": round(vals_sorted[int(len(vals) * 0.95) - 1] * 1000, 3),
                             "min_ms": round(min(vals) * 1000, 3), "max_ms": round(max(vals) * 1000, 3)}
        mix = list(paths.values())
        end = time.perf_counter() + args.seconds
        total_req = 0; total_bytes = 0; errors = 0; lats = []
        def worker(idx):
            nonlocal total_req, total_bytes, errors
            i = idx
            while time.perf_counter() < end:
                path = mix[i % len(mix)]; i += 1
                try:
                    st, n, dt = req("127.0.0.1", args.port, path)
                    if st == 200:
                        total_req += 1; total_bytes += n; lats.append(dt)
                    else:
                        errors += 1
                except Exception:
                    errors += 1
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
            list(ex.map(worker, range(args.concurrency)))
        wall = time.perf_counter() - t0
        record = {"project": ROOT.name, "python_http_server": True, "concurrency": args.concurrency, "duration_s": round(wall, 3),
                  "latency_by_path": latency,
                  "throughput": {"requests": total_req, "errors": errors, "req_per_s": round(total_req / wall, 2),
                                 "bytes": total_bytes, "mb_per_s": round(total_bytes / 1048576 / wall, 2),
                                 "latency_median_ms": round(statistics.median(lats) * 1000, 3) if lats else None}}
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except Exception: proc.kill()
    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(record, indent=2)[:3000])

if __name__ == "__main__":
    main()
