# BASELINE.md

The frozen upstream reference for the Hugging Face documentation migration.

## Upstream reference

- Upstream repositories and commits:
  - `huggingface/transformers` @ `4c65d3e7283797846c02152f6fcec1d8bc86823c` — Apache-2.0 — `docs/source/en` (820 Markdown pages)
  - `huggingface/hub-docs` @ `1744f025bba0fbeb4eaba5670e0e9abc509549de` — Apache-2.0 — `docs/hub` (286 pages)
  - `huggingface/huggingface_hub` @ `21e0940db65eda4594eda18b59b173a8408042be` — Apache-2.0 — `docs/source/en` (53 pages)
  - `huggingface/diffusers` @ `c15a6b0ebf732d8e2aa43784943769f1b8b14670` — Apache-2.0 — `docs/source/{en,ja,ko,pt,zh}` (528 pages; 411 en + 117 partial translations)
  - `huggingface/datasets` @ `adb6f8cb62607f6f13440a474a4b02877f81fc72` — Apache-2.0 — `docs/source` (63 pages)
- Documentation builder: `huggingface/doc-builder` @ `6ab3f886aa385096cd89cb3a98c9ede7517c5c25` (Apache-2.0).
- Nift generator: v4.24.0 Linux binary, SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`.
- Production upstream command shape: `doc-builder build <package> <docs path> --build_dir <out> --version main --html` (+ `--not_python_module` for hub-docs, `--html_page_cache` / `--html_page_cache_write` for cached series, `--mock_deps`/`light-install` for dependency footprint). Transformers on the 32 GiB host required `NODE_OPTIONS=--max-old-space-size=16384`; default Node 4 GiB heap failed at ~317 s.

## Source model

- [x] authored (Markdown/MDX upstream sources preserved; Python docstrings introspected via pinned doc-builder/autodoc).
- HTML body rendering is a deterministic compatibility stage (`scripts/mdconvert.py`) replacing SvelteKit/Vite; upstream MDX/autodoc remains authoritative.

## Complete production pipeline

1. Dependency installation/light install and library introspection environments (`uv` + `doc-builder light-install`, heavy deps mocked).
2. doc-builder Markdown/MDX conversion and Python autodoc extraction (`scripts/extract_worker.py`, cached per-page with source/document dependency hashes).
3. Deterministic MDX -> HTML body conversion (`scripts/mdconvert.py`).
4. Navigation, route contexts, metadata and search records (`scripts/prepare.py`).
5. Nift template render (`nift build`, `templates/page.html`, `templates/home.html`).
6. Static search index build (`scripts/build_search.py`).
7. Markdown page exports, per-collection `llms.txt` / chunked `llms-full.txt`, `sitemap.xml`, structured API JSON (`scripts/exports.py`).
8. Verification and browser checks (`verification/verify.py`, `verification/browser_check.js`).

## Frozen reference output

REFERENCE OUTPUT (immutable, upstream): `/root/upstream-out/<collection>/<package>/main/en` on campaign host (raw HTML counts 820/286/53/411/63; retained verification summaries in `verification/results/` and upstream logs in `benchmarks/evidence/upstream/`).
MIGRATION OUTPUT (Nift, changes over time): `public/` and `generated/` in this repository (not committed; regenerate with `scripts/build.py --cold`).

## Upstream nondeterminism classification

- [x] nondeterministic but bounded/understood:
  - JIT/object repr memory addresses in Python docstrings/signatures vary between processes; this migration normalises them to `0x...` inside Docstrings.
  - External cross-project link resolution in doc-builder fetches live `objects.inv`; this migration freezes the nine link maps under `upstream/external-objects-inv/` with hashes in `MANIFEST.json` and rebuilds are offline/deterministic.
  - Upstream partial translations leave some links targeting untranslated routes (live site serves an English-redirect notice); classified as inherited upstream in `KNOWN-DIVERGENCES.md`.
- [x] deterministic after the above normalisation (incremental vs clean byte-identical, verified in `benchmarks/results/equivalence.json` on the faithful sibling).

## Baseline measurements

- Host: Linode `g8-dedicated-32-8`, 8 dedicated vCPU (AMD EPYC 9845), 32 GiB RAM, Ubuntu 24.04, `us-sea`; see `benchmarks/evidence/host-info.txt`.
- Upstream cold builds: Transformers 378.3 s, Diffusers 87.7 s, hub-docs 40.3 s, huggingface_hub 48.0 s, Datasets 39.1 s; sum 593.5 s. Warm full medians: 346.5 / 88.3 / 40.6 / 49.3 / 39.0 s. Peak cgroup anonymous memory 2.3–11.2 GiB. Raw evidence `benchmarks/evidence/upstream/`.
- Dependency installs (warm uv cache, light install): hub-docs 0.70 s; huggingface_hub 2.73 s; Transformers 7.41 s; Diffusers 4.50 s; Datasets 3.67 s. Environments: datasets 416 MB, diffusers 182 MB, transformers 106 MB, huggingface_hub 16 MB, hub 12 MB; shared uv cache ~89 MB. Frozen requirement lists and `/usr/bin/time` logs under `benchmarks/evidence/upstream-install/`.
