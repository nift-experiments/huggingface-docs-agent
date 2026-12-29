#!/usr/bin/env python3
"""Incremental publication scenarios and incremental-vs-clean equivalence checks."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, statistics, subprocess, sys, time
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


def run_build(label):
    rawdir = ROOT / "benchmarks" / "raw"
    rawdir.mkdir(parents=True, exist_ok=True)
    out = rawdir / f"edit-{label}.json"
    log = rawdir / f"edit-{label}.log"
    cmd = [sys.executable, MEASURE, "--label", f"hf-edit-{label}", "--out", str(out), "--cwd", str(ROOT), "--log", str(log)]
    cmd += env_args()
    cmd += ["--", PY_BIN, str(ROOT / "scripts" / "build.py"), "--profile"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    rec = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"rc": p.returncode, "error": (p.stdout + p.stderr)[-2000:]}
    try:
        br = json.loads((ROOT / "generated" / "build-report.json").read_text(encoding="utf-8"))
    except Exception:
        br = {}
    try:
        pr = json.loads((ROOT / "generated" / "state" / "prepare-report.json").read_text(encoding="utf-8"))
    except Exception:
        pr = {}
    nift_log = ""
    try:
        nift_log = (ROOT / "generated" / "state" / "nift-build.log").read_text(encoding="utf-8", errors="replace")
    except Exception:
        pass
    m = re.search(r"(\d+) files? rebuilt", nift_log)
    rebuilt = int(m.group(1)) if m else (0 if "no files" in nift_log.lower() or "nothing to do" in nift_log.lower() else None)
    affected = None
    ma = re.search(r"affected files: ([^\n]+)", nift_log)
    if ma:
        line = ma.group(1)
        mm = re.search(r"\+(\d+) more", line)
        if mm:
            affected = len(line.split(",")) - 1 + int(mm.group(1)) if "," in line else int(mm.group(1)) + 1
        else:
            affected = len([x for x in line.split(",") if x.strip()])
    prepare = {k: pr.get(k) for k in ("pages_converted", "extraction_seconds", "conversion_seconds", "nav_seconds",
                                      "context_seconds", "search_record_seconds", "total_seconds", "pages_total",
                                      "search_updates", "tracked_changed")}
    for k in ("new_pages", "changed_pages", "removed_pages"):
        prepare[k] = pr.get(k, [])[:30]
        prepare[k + "_count"] = len(pr.get(k, []))
    summary = {
        "label": label, "rc": rec.get("rc"), "wall_s": rec.get("wall_s"),
        "user_s": rec.get("user_s"), "system_s": rec.get("system_s"),
        "max_rss_kib": rec.get("max_rss_kib"), "cg_peak_anon_mib": rec.get("cg_peak_anon_mib"),
        "cg_peak_current_mib": rec.get("cg_peak_current_mib"),
        "total_seconds": br.get("total_seconds"),
        "prepare": prepare,
        "nift_build_seconds": br.get("nift_build_seconds"),
        "nift_rebuilt": rebuilt, "nift_affected": affected,
        "search": br.get("search"), "exports": br.get("exports"),
        "output_files": br.get("output_files"), "output_bytes": br.get("output_bytes"),
        "html_pages": br.get("html_pages"),
        "prune": br.get("prune"),
        "assets": br.get("assets"),
        "nift_log_tail": nift_log[-600:],
    }
    print(json.dumps({"label": label, "rc": summary["rc"], "wall_s": summary["wall_s"],
                      "nift_s": summary["nift_build_seconds"], "rebuilt": rebuilt,
                      "affected": affected, "changed": prepare["changed_pages_count"],
                      "new": prepare["new_pages_count"], "removed": prepare["removed_pages_count"]}), flush=True)
    return summary


def module_file(env_key, module):
    py = cfg.env_python({"env_key": env_key})
    p = subprocess.run([str(py), "-c", f"import {module} as m; print(m.__file__)"], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1000:])
    return Path(p.stdout.strip().splitlines()[-1])


class Edits:
    def __init__(self):
        self.saved = {}
        self.created = []
    def edit(self, path: Path, transform):
        path = Path(path)
        if path not in self.saved:
            self.saved[path] = path.read_bytes() if path.exists() else None
        old = path.read_text(encoding="utf-8") if path.exists() else None
        new = transform(old)
        path.write_text(new, encoding="utf-8")
    def create(self, path: Path, text: str):
        path = Path(path)
        if path not in self.saved:
            self.saved[path] = path.read_bytes() if path.exists() else None
        if not path.exists(): self.created.append(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    def restore(self):
        for path, data in self.saved.items():
            if data is None:
                if path.exists(): path.unlink()
            else:
                path.write_bytes(data)
        self.saved.clear(); self.created.clear()


def hash_public():
    out = {}
    for p in sorted(cfg.PUBLIC.rglob("*")):
        if not p.is_file(): continue
        rel = p.relative_to(cfg.PUBLIC).as_posix()
        if rel.startswith("assets/"): continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "edit-scenarios.json"))
    ap.add_argument("--skip-shared-component", action="store_true")
    ap.add_argument("--equivalence", action="store_true")
    ap.add_argument("--only-equivalence", action="store_true")
    args = ap.parse_args()
    results = {}
    guides_dir = ROOT / "upstream" / "transformers" / "docs" / "source" / "en"

    if not args.only_equivalence:
        pass
    # no-op
    if not args.only_equivalence:
        results["no_changes"] = run_build("no_changes")

    # one Markdown guide
    ed = Edits(); marker = "\n\nIncremental one-guide benchmark edit.\n"
    try:
        f = guides_dir / "quicktour.md"
        ed.edit(f, lambda s: s + marker)
        results["edit_one_guide"] = run_build("edit_one_guide")
    finally:
        ed.restore(); run_build("reset_after_one_guide")

    # ten Markdown guides
    ed = Edits(); marker10 = "\n\nIncremental ten-guide benchmark edit.\n"
    try:
        files = sorted(p for p in guides_dir.rglob("*.md") if p.is_file() and not p.is_symlink())[:10]
        for p in files: ed.edit(p, lambda s: s + marker10)
        results["edit_ten_guides"] = run_build("edit_ten_guides")
        results["edit_ten_guides"]["files"] = [str(p.relative_to(ROOT)) for p in files]
    finally:
        ed.restore(); run_build("reset_after_ten_guides")

    # modify one Python docstring (installed hfhub module)
    ed = Edits()
    try:
        mod = module_file("hfhub", "huggingface_hub.file_download")
        def edit_doc(s):
            marker_doc = "\n    Nift incremental docstring benchmark marker.\n"
            i = s.find("def try_to_load_from_cache(")
            if i < 0: raise RuntimeError("try_to_load_from_cache not found")
            j = s.find('"""', i)
            if j < 0: raise RuntimeError("docstring not found")
            k = s.find('"""', j + 3)
            return s[:k] + marker_doc + s[k:]
        ed.edit(mod, edit_doc)
        results["modify_one_docstring"] = run_build("modify_one_docstring")
        html = (cfg.PUBLIC / "docs/huggingface_hub/main/en/package_reference/cache.html").read_text(encoding="utf-8")
        results["modify_one_docstring"]["verified_marker_in_html"] = "Nift incremental docstring benchmark marker." in html
    finally:
        ed.restore(); run_build("reset_after_docstring")

    # add one API symbol, then remove it
    ed = Edits()
    try:
        mod = module_file("hfhub", "huggingface_hub.file_download")
        docs_page = ROOT / "upstream" / "huggingface_hub" / "docs" / "source" / "en" / "package_reference" / "cache.md"
        func = '''\n\ndef _nift_benchmark_symbol(value: str) -> str:\n    """Return the benchmark value.\n\n    Args:\n        value (`str`): Input value.\n    """\n    return value\n'''
        section = '''\n\n### _nift_benchmark_symbol\n\n[[autodoc]] huggingface_hub.file_download._nift_benchmark_symbol\n'''
        ed.edit(mod, lambda s: s + func)
        ed.edit(docs_page, lambda s: s + section)
        results["add_api_symbol"] = run_build("add_api_symbol")
        api = json.loads((cfg.PUBLIC / "api/huggingface_hub-en.json").read_text(encoding="utf-8"))
        results["add_api_symbol"]["symbol_present_in_api"] = any(
            k == "_nift_benchmark_symbol" or k.endswith("._nift_benchmark_symbol") for k in (api.get("symbols") or {}))
        htmlp = cfg.PUBLIC / "docs/huggingface_hub/main/en/package_reference/cache.html"
        html = htmlp.read_text(encoding="utf-8")
        results["add_api_symbol"]["symbol_present_in_html"] = "huggingface_hub.file_download._nift_benchmark_symbol" in html
        # remove symbol while it is still present
        ed.restore()
        # create a temporary Edits that only removes from current state? current state is original (symbol added via saved original)
        # Instead re-add state then remove: re-apply additions, then save removal baseline.
    finally:
        ed.restore()
        run_build("reset_after_add_symbol")

    # For removal, apply add first (silent), then remove through build
    ed2 = Edits()
    try:
        mod = module_file("hfhub", "huggingface_hub.file_download")
        docs_page = ROOT / "upstream" / "huggingface_hub" / "docs" / "source" / "en" / "package_reference" / "cache.md"
        func = '''\n\ndef _nift_benchmark_symbol(value: str) -> str:\n    """Return the benchmark value.\n\n    Args:\n        value (`str`): Input value.\n    """\n    return value\n'''
        section = '''\n\n### _nift_benchmark_symbol\n\n[[autodoc]] huggingface_hub.file_download._nift_benchmark_symbol\n'''
        ed2.edit(mod, lambda s: s + func); ed2.edit(docs_page, lambda s: s + section)
        run_build("prep_before_remove_symbol")
        ed2.restore()
        results["remove_api_symbol"] = run_build("remove_api_symbol")
        api = json.loads((cfg.PUBLIC / "api/huggingface_hub-en.json").read_text(encoding="utf-8"))
        results["remove_api_symbol"]["symbol_absent_in_api"] = not any(
            k == "_nift_benchmark_symbol" or k.endswith("._nift_benchmark_symbol") for k in (api.get("symbols") or {}))
    finally:
        ed2.restore(); run_build("reset_after_remove_symbol")

    # add a documentation page, then delete it
    ed = Edits(); newpage = guides_dir / "benchmark_temp_page.md"
    toctree = guides_dir / "_toctree.yml"
    toc_append = "\n- local: benchmark_temp_page\n  title: Benchmark temp page\n"
    try:
        ed.create(newpage, "# Benchmark temporary page\n\nThis page was created for an incremental benchmark.\n")
        ed.edit(toctree, lambda s: s + toc_append)
        results["add_documentation_page"] = run_build("add_documentation_page")
        results["add_documentation_page"]["page_created"] = (cfg.PUBLIC / "docs/transformers/main/en/benchmark_temp_page.html").exists()
    finally:
        ed.restore(); run_build("reset_after_add_page")

    # deletion starts from state with the page present
    ed = Edits()
    try:
        ed.create(newpage, "# Benchmark temporary page\n\nThis page was created for an incremental benchmark.\n")
        ed.edit(toctree, lambda s: s + toc_append)
        run_build("prep_before_delete_page")
        ed.restore()
        results["delete_documentation_page"] = run_build("delete_documentation_page")
        results["delete_documentation_page"]["page_removed"] = not (cfg.PUBLIC / "docs/transformers/main/en/benchmark_temp_page.html").exists()
    finally:
        ed.restore(); run_build("reset_after_delete_page")

    # edit shared template (all pages should rebuild)
    ed = Edits(); tpl = ROOT / "templates" / "page.html"
    try:
        ed.edit(tpl, lambda s: s.replace("</body>", "<!-- hf-bench-template-edit --></body>"))
        results["edit_shared_template"] = run_build("edit_shared_template")
    finally:
        ed.restore(); run_build("reset_after_template")

    # edit navigation (one collection nav file changes; pages in collection depend on it)
    ed = Edits(); tt = guides_dir / "_toctree.yml"
    try:
        ed.edit(tt, lambda s: s.replace("    title: Quickstart\n", "    title: Quickstart benchmark nav\n", 1))
        results["edit_navigation"] = run_build("edit_navigation")
    finally:
        ed.restore(); run_build("reset_after_nav")

    # update one translation
    ed = Edits(); tr = ROOT / "upstream" / "diffusers" / "docs" / "source" / "ja" / "quicktour.md"
    try:
        ed.edit(tr, lambda s: s + "\n\n日本語の増分ベンチマーク編集。\n")
        results["update_one_translation"] = run_build("update_one_translation")
    finally:
        ed.restore(); run_build("reset_after_translation")

    # change shared component code (converter fingerprint => global re-conversion + rebuild)
    if not args.skip_shared_component:
        ed = Edits(); mc = ROOT / "scripts" / "mdconvert.py"
        try:
            ed.edit(mc, lambda s: s.replace("        body = root.decode_contents()\n        return body, headings",
                                            '        body = root.decode_contents() + "<!--hf-bench-shared-component-->"\n        return body, headings', 1))
            results["change_shared_component"] = run_build("change_shared_component")
        finally:
            ed.restore(); run_build("reset_after_shared_component")

    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"project": ROOT.name, "scenarios": results}, indent=2) + "\n", encoding="utf-8")

    # optional incremental vs clean output equivalence for representative edits
    if args.equivalence:
        ed = Edits(); mod = module_file("hfhub", "huggingface_hub.file_download")
        try:
            f = guides_dir / "quicktour.md"
            ed.edit(f, lambda s: s + "\n\nEquivalence edit marker.\n")
            def edit_doc(s):
                i = s.find("def try_to_load_from_cache("); j = s.find('"""', i); k = s.find('"""', j + 3)
                return s[:k] + "\n    Equivalence docstring marker.\n" + s[k:]
            ed.edit(mod, edit_doc)
            inc = run_build("equivalence_incremental")
            inc_hash = hash_public()
            if os.environ.get("HF_EQ_DEBUG"):
                shutil.rmtree("/tmp/eq-inc-search", ignore_errors=True)
                shutil.copytree(cfg.PUBLIC / "search", "/tmp/eq-inc-search")
            # clean rebuild with same edits still present
            clean = run_build("equivalence_clean")  # build.py without --cold is not clean; do explicit cold below
            # explicit clean: remove generated/, .nift state, public generated outputs via build.py --cold
            clean_cmd = [sys.executable, MEASURE, "--label", "hf-equivalence-cold", "--out", str(ROOT / "benchmarks" / "raw" / "edit-equivalence_cold.json"),
                         "--cwd", str(ROOT), "--log", str(ROOT / "benchmarks" / "raw" / "edit-equivalence_cold.log")]
            clean_cmd += env_args() + ["--", PY_BIN, str(ROOT / "scripts" / "build.py"), "--cold", "--profile"]
            subprocess.run(clean_cmd, capture_output=True, text=True, timeout=7200)
            clean_hash = hash_public()
            missing = sorted(set(inc_hash) - set(clean_hash))
            extra = sorted(set(clean_hash) - set(inc_hash))
            diff = sorted(k for k in set(inc_hash) & set(clean_hash) if inc_hash[k] != clean_hash[k])
            if os.environ.get("HF_EQ_DEBUG") and diff:
                import json as _json
                detail = {}
                for rel in diff:
                    if rel.endswith(".json") and rel.startswith("search/") and rel != "search/manifest.json":
                        try:
                            aa = _json.loads((Path("/tmp/eq-inc-search") / rel.split("/", 1)[1]).read_text())
                            bb = _json.loads((cfg.PUBLIC / rel).read_text())
                            for i, (x, y) in enumerate(zip(aa.get("records", []), bb.get("records", []))):
                                if x != y:
                                    detail[rel] = {"index": i, "a_url": x[1], "b_url": y[1],
                                                   "fields": [j for j in range(min(len(x), len(y))) if x[j] != y[j]],
                                                   "a": [x[j] if j != 4 else str(x[j])[:300] for j in range(len(x))],
                                                   "b": [y[j] if j != 4 else str(y[j])[:300] for j in range(len(y))]}
                                    break
                        except Exception as ex:
                            detail[rel] = {"error": str(ex)}
                Path("/tmp/eq-diff-detail.json").write_text(_json.dumps(detail, indent=2, ensure_ascii=False))
            results_equiv = {"incremental": inc, "clean": clean, "inc_files": len(inc_hash), "clean_files": len(clean_hash),
                             "missing": missing[:50], "missing_count": len(missing), "extra": extra[:50], "extra_count": len(extra),
                             "diff": diff[:50], "diff_count": len(diff), "equivalent": not (missing or extra or diff)}
            out.write_text(json.dumps({"project": ROOT.name, "scenarios": results, "equivalence": results_equiv}, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(results_equiv, indent=2)[:2000])
        finally:
            ed.restore(); run_build("reset_after_equivalence")


if __name__ == "__main__":
    main()
