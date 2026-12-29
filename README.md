# huggingface-docs-agent — agent-optimised Nift migration (Nift Labs experiment)

**Independent experiment.** This repository is not affiliated with, authorised by, sponsored by or endorsed by Hugging Face. It migrates five pinned Hugging Face documentation collections to Nift **v4.24.0** for evaluation. The official documentation remains at https://huggingface.co/docs.

Sibling implementation: [`nift-experiments/huggingface-docs`](https://github.com/nift-experiments/huggingface-docs).

## What this is

The agent-optimised migration keeps the same pinned upstream sources and autodoc extraction but uses a more compact shared HTML/CSS presentation, whitespace-minified rendered bodies, machine-readable per-collection API JSON indexes, Markdown page exports, llms.txt feeds and intentionally predictable file organisation for agent inspection and editing. It preserves the same routes, documentation content, API symbols, search filters and browser behaviour as the faithful sibling.

- **Pinned upstream sources:** `huggingface/transformers` @ `4c65d3e7283797846c02152f6fcec1d8bc86823c`, `huggingface/hub-docs` @ `1744f025bba0fbeb4eaba5670e0e9abc509549de`, `huggingface/huggingface_hub` @ `21e0940db65eda4594eda18b59b173a8408042be`, `huggingface/diffusers` @ `c15a6b0ebf732d8e2aa43784943769f1b8b14670`, `huggingface/datasets` @ `adb6f8cb62607f6f13440a474a4b02877f81fc72` (all Apache-2.0; upstream licence notices preserved under `upstream/*/LICENSE`).
- **Pinned API/extraction tooling:** official `huggingface/doc-builder` @ `6ab3f886aa385096cd89cb3a98c9ede7517c5c25` (Apache-2.0), using the exact upstream `convert_md_to_mdx`/`resolve_autodoc`/`resolve_links_in_text` implementation through `scripts/extract_worker.py`. Cross-project link inventories (`objects.inv`) are frozen under `upstream/external-objects-inv/` for reproducible offline cross-references.
- **Pinned generator:** official Nift v4.24.0 Linux binary, SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92` (not vendored).
- **HTML body conversion:** Python-Markdown 3.10.2, pymdown-extensions 12.1, Pygments 2.21.1, PyYAML 6.0.3, BeautifulSoup 4.14.3 and lxml 6.0.2 replace the SvelteKit/Vite render stage while retaining doc-builder's MDX sources and Python API extraction.

## Corpus and route inventory

| Collection | Site package | Languages | Authored source pages | Built pages | Documented API symbols | Commit |
|---|---|---:|---:|---:|---:|---|
| Transformers | `transformers` | en | 820 | 820 | 7,886 | `4c65d3e7` |
| Hub | `hub` | en | 286 | 286 | 0 | `1744f025` |
| Hub Python Library | `huggingface_hub` | en | 53 | 53 | 684 | `21e0940d` |
| Diffusers | `diffusers` | en, ja, ko, pt, zh | 528 | 528 | 2,462 | `c15a6b0e` |
| Datasets | `datasets` | en | 63 | 63 | 478 | `adb6f8cb` |
| **Total** | | **5 collections / 9 language sets** | **1,750** | **1,750** | **11,510** | |

Home page adds one route: **1,751 HTML pages**. Diffusers translations are the committed upstream partial translations: English 411, Korean 52, Chinese 55, Japanese 6, Portuguese 4 pages (117 non-English pages); they are counted separately and do not inflate unique English document counts. Version: `main` only at this pinned revision. Upstream HTML route inventory matched Nift output **100%** for all five collections (820 + 286 + 53 + 411 + 63 English routes).

## Architecture

- **Preparation (`scripts/prepare.py`, `scripts/mdconvert.py`, `scripts/extract_worker.py`, `scripts/extract_daemon.py`).** The extract daemon runs in each documented library's pinned Python environment and forks per extraction request after importing the package once, invoking doc-builder's exact Markdown/MDX, autodoc, anchor mapping and cross-link resolution. Per-page source, docstring-source and include dependencies are cached in `generated/cache/state/<collection>-<lang>.json`, so a change re-extracts only affected pages; feature-scoped converter fingerprints and a fast stat/hash no-op index avoid unnecessary conversion, while `--verify-hashes` forces full hash verification. `mdconvert.py` converts doc-builder MDX to deterministic HTML (with shared Markdown singleton, whole-list docstring renderer and correctness fixes for nested parameter lists/Tips): Docstring signatures/parameters/returns/raises, `ExampleCodeBlock`, `Tip` callouts, `Added`/`Changed`/`Deprecated`, `hfoptions` tabs, framework tabs, inference snippets, notebook dropdowns, copy menus, Pygments code highlighting and KaTeX math. Navigation is published as compact shared JSON and rendered client-side to avoid collection-wide rebuilds on nav edits.
- **Nift publication (`templates/page.html`, `templates/home.html`).** One shared template renders the shell, navigation, breadcrumbs, TOC, previous/next links, language/collection selectors, theme switch, search dialog, code copy controls and structured metadata. `incremental-mode: hybrid` is the default; `build-threads: 8`. Legacy templating is retained because VM-strict was measured slower on this workload (see below).
- **Search and exports (`scripts/build_search.py`, `scripts/exports.py`).** Static search indexes are split into 8 shards per collection/language, emitted as JSON and gzip (6.32 MB total gzip) and loaded by a dependency-free vanilla JS dialog with `DecompressionStream` support and collection/language filters; only changed shards are rebuilt and cache state is persisted correctly. The export stage writes Markdown page exports (with an agent pointer), per-collection `llms.txt`, chunked `llms-full.txt` (pruned incrementally), `sitemap.xml`, upstream redirect mappings (`redirects.json` and `_redirects`), and structured API v2 JSON (compact per-group index at `public/api/<collection>-<lang>.json` plus per-page symbol payloads at `public/api/<collection>-<lang>/<rel>.json` with signatures, parameter descriptions, return types, raises and source links).
- **Verification (`verification/verify.py`, `verification/browser_check.js`).** Checks route inventory, MDX docstring-to-anchor coverage, token/component leakage, API/search/manifest consistency, every internal link/fragment, upstream HTML route and ID coverage, plus a Chromium browser functional suite covering home, guides, API pages, search filters, hfoptions tabs, KaTeX math, Markdown/llms/API exports, theme switching and mobile navigation.

## Reproduce

Requirements: Nift v4.24.0 on `PATH` or `NIFT_BIN`; Python 3.12 for preparation; the five pinned upstream workspaces (`HF_SRC_ROOT`) and Python environments (`HF_ENV_ROOT`) described in `investigation/BASELINE.md`.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# Complete clean publication pipeline
HF_SRC_ROOT=/path/to/src HF_ENV_ROOT=/path/to/envs NIFT_BIN=/path/to/nift-4.24.0 \
  .venv/bin/python scripts/build.py --cold

# Normal incremental publication
HF_SRC_ROOT=/path/to/src HF_ENV_ROOT=/path/to/envs NIFT_BIN=/path/to/nift-4.24.0 \
  .venv/bin/python scripts/build.py

# Verification
.venv/bin/python verification/verify.py --upstream-root /path/to/upstream-html
node verification/browser_check.js --base http://127.0.0.1:8000 --out verification/results/browser-report.json
python3 scripts/serve.py --port 8000   # clean-URL preview server

# Benchmarks
.venv/bin/python benchmarks/nift_bench.py
.venv/bin/python benchmarks/edit_scenarios.py
# equivalence comparison is also implemented in benchmarks/equivalence.py (run result retained in faithful sibling)
.venv/bin/python benchmarks/portability.py
.venv/bin/python benchmarks/serve_bench.py
```

## Measured results — final verification round (Linode G8 dedicated 8 vCPU / 32 GiB RAM, `us-sea`, 2026-12-29)

The final controlled campaign re-measured upstream doc-builder and both Nift architectures on one fresh host with interleaved runs, full per-collection detail and explicit cold/memory definitions. Raw evidence is under `benchmarks/evidence-r3/`; the detailed report is `investigation/ROUND3.md`. Round Two measurements remain in `HANDOVER.md` and `benchmarks/results/`.

### Complete cold-publication matrix

| Workload | Runs | Median | Min | Max | Stdev |
|---|---:|---:|---:|---:|---:|
| Upstream doc-builder complete cold publication (5 collections, all 9 language sets; sum of 5 collection publications / 9 doc-builder invocations per run) | 3 | **655.9 s** | 649.3 s | 658.7 s | 4.83 s |
| Faithful Nift complete cold publication | 5 | **99.34 s** | 99.27 s | 99.60 s | 0.14 s |
| Agent Nift complete cold publication | 5 | **99.57 s** | 99.50 s | 99.70 s | 0.09 s |
| Faithful Nift-only cold render (legacy default) | 5 | **0.508 s** | 0.506 s | 0.508 s | 0.001 s |
| Agent Nift-only cold render (legacy default) | 5 | **0.506 s** | 0.506 s | 0.507 s | 0.0007 s |
| Faithful complete no-change publication | 5 | **0.4038 s** | 0.4037 s | 0.4042 s | 0.0002 s |
| Agent complete no-change publication | 5 | **0.4036 s** | 0.4031 s | 0.4040 s | 0.0003 s |

- **Complete-publication speedup vs fresh upstream:** **6.60× faithful**, **6.59× agent** (median 655.9 s upstream / median agent cold 99.57 s). Upstream cold was previously a Round One historical baseline; this round re-ran it on the same host and scope. Upstream per-collection medians (min–max): Transformers 336.32 s (333.31–340.36), Diffusers all five languages 187.73 s (187.56–188.91; en 86.80, ja 23.10, ko 28.46, pt 22.65, zh 27.19), Hub 40.40 s, Hub Python 48.99 s, Datasets 39.49 s. Combined upstream time is the sum of five collection publications per run (nine separate doc-builder language invocations); peak anon memory 11,294 MiB / peak process RSS 10.4 GiB.
- **Cold definition:** upstream fresh empty `--build_dir` with no HTML page cache and dependency installation excluded; Nift clean generated output and `.nift` state (`scripts/build.py --cold`), daemon restarted, dependency installation excluded; OS filesystem caches left warm for both workloads (no `drop_caches`). Each architecture has 5 measured runs; upstream has 3; runs were interleaved by round.
- **Equivalent scope:** upstream built all nine language sets (1,750 documentation HTML/Markdown pages); Nift publishes the same 1,750 docs plus home (1,751 HTML) and additionally search, API v2, sitemap, redirects, nav and llms/Markdown exports. Upstream peak memory is the maximum of sequential collection builds; Nift complete peak cgroup anon median **760 MiB**, peak current ~1.37 GiB, peak process RSS ~262 MiB.
- **Final output:** 4,686 files / 284.7 MB faithful and 4,686 files / 281.9 MB agent after excluding Python `__pycache__`/`.pyc` compiler caches; raw matrix runs 2–5 produced 4,689 files because three `__pycache__` files created by first extraction were copied as assets. Excluding those three cache files, all five cold manifests are byte-identical; a post-cleanup smoke build per architecture produced 4,686 files with the same non-cache digest and passed verification.
- **Faithful complete-cold stage medians (wall):** extraction 36.22 s, MDX→HTML conversion 46.37 s, navigation 0.275 s, contexts 2.084 s, **Nift render 0.482 s**, search 1.360 s, exports 10.973 s; complete 99.34 s. **Nift is ~0.49% of complete publication**; extraction + conversion (~82.6 s) dominate. Agent medians: extraction 36.26 s, conversion 46.47 s, Nift 0.462 s (0.46%), search 1.359 s, exports 10.959 s, complete 99.57 s.
- **Incremental publication (Round Two measurements, same migration code; not repeated in the final round):** guide 2.67 s, ten guides 3.73/3.68 s, Python docstring 2.57 s, add/remove API symbol 2.47 s, add/delete page 2.32/1.92 s, shared template 1.01 s (Nift all 1,750 pages ~0.60 s), navigation 1.57 s, translation 2.57 s, shared converter component 62.9 s. Fresh final-round no-change median: **0.404 s** both architectures (Round Two was 0.40 s).
- **Incremental vs clean equivalence:** byte-identical on both architectures, 4,663 non-asset files, 0 diff / 0 missing / 0 extra (`benchmarks/results/equivalence.json`).

### Nift-only ~10× render improvement attribution

Controlled same-host comparison against Round One commits (`3dea9a4` faithful / `20420a6` agent), 5 Nift-only runs each:

| Variant | Route contexts | HTML output | Template | Nift-only median |
|---|---:|---:|---|---:|
| Round One faithful | 112.12 MB | 219.08 MB | nav file inject + 1,751 nav loops | 4.948 s |
| Round Two faithful | 112.19 MB | 113.14 MB | client-side shared nav (`nav_url` only) | **0.508 s** |
| Round Two faithful + restored nav loop (control) | same contexts | 219.08 MB | eager server nav | 4.947 s |
| Round One agent | 111.18 MB | 206.27 MB | nav file inject + loops | 4.899 s |
| Round Two agent | 111.23 MB | 110.36 MB | client-side shared nav | **0.506 s** |
| Round Two agent + restored nav loop | same contexts | 206.35 MB | eager server nav | 4.897 s |

- Route context sizes, body totals (~102.27 MB), nav JSON files (9 files, 445,978 B), worker count (8) and template content are essentially unchanged. Restoring the server-side nav loop on Round Two contexts reproduces the entire Round One cost (~4.95 s faithful / ~4.90 s agent). The ~10× improvement is therefore overwhelmingly from removing per-page nav injection/loops and repeated navigation HTML (~48% smaller HTML, ~50→~25 MiB cgroup anon) by moving navigation to shared client-side JSON; it is not attributable to context-size reduction, worker count or Nift version.

### Template engine: legacy vs VM-strict (paired, 5 runs each)

| Architecture | Legacy median | VM-strict median | Render change | Output equivalence |
|---|---:|---:|---|---|
| Faithful | 0.5062 s | **0.3554 s** | **-29.8%** (1.42× faster) | 5/5 pairs byte-identical, 1,751 HTML |
| Agent | 0.5055 s | **0.3539 s** | **-30.0%** (1.43× faster) | 5/5 pairs byte-identical, 1,751 HTML |

- `NIFT_VM_TEMPLATES=1` strict admission: 1,751/1,751 admitted, 0 fallbacks, 0 errors per pair (9 template compilations, 1,742 cache hits, 1,751 VM executions).
- **Updated recommendation:** VM-strict is now the fastest verified renderer for this simplified Round Two template and is a reasonable opt-in for full rebuilds (`NIFT_VM_TEMPLATES=require` or `template-engine: vm-strict`). Because Nift is only ~0.5% of the ~99 s complete pipeline, the ~0.15 s saving is only ~0.15% end-to-end; legacy remains Nift's default/compatibility fallback. NHM London's larger gain reflects its much heavier template-heavy 7.2M-page project where VM compilation is amortized; Round One's old nav-loop template was slower under VM (6.15 vs 5.00 s), showing template structure determines the crossover.

### Correctness and qualification of upstream defects

- **11,510 API symbols with verified generated API anchors:** 7,886 Transformers + 684 Hub Python + 2,448 Diffusers-en + 12 Diffusers-ko + 2 Diffusers-zh + 478 Datasets; all generated API page symbols/anchors verified (`anchor_ok` 11,510, `anchor_missing` 0, API index/page issues 0). **This does not claim every documentation hyperlink or fragment is valid.**
- **Inherited broken links/fragments remain:** 81 broken-path occurrences across 51 unique targets, all upstream links to pages absent from the pinned source (0 missing Nift routes); 137 missing-fragment occurrences across 51 unique path#fragment targets / 72 affected page+fragment pairs (64 upstream stale anchors, 34 upstream source same-page anchors, 19 translation anchor mismatches, 19 template/legacy anchors, 1 docstring/template anchor). 87/87 generated upstream redirect targets resolve. Fresh link audit: `verification/link-audit.json`.
- **Fresh verification:** 1,751 HTML routes; 1,750 manifest docs; 0 missing/unknown; 100% route parity with fresh upstream HTML (1,633 English routes; all 117 translated routes also present); fresh upstream HTML ID coverage Transformers 99.55%, Hub 99.86%, Hub Python 99.93%, Diffusers 99.92%, Datasets 98.33% (aggregate 96,015/96,383); 0 docstring count/anchor mismatches; 0 token/component leaks. Retained Round Two browser/axe evidence applies to identical rendered output; negative controls 5/5 and incremental-vs-clean equivalence 4,663 files/0 diff retained.
- **Upstream defects corrected/mitigated by the migration:** unbalanced `hfoptions`/`hfoption` and self-closing div blocks are balanced/expanded so content renders; nondeterministic Python object-repr addresses in docstring signatures normalized to `0x...`; nested docstring parameter lists and Tip rendering corrected; legacy redirect mappings generated (87) with English fallback for untranslated routes; malformed trailing-bracket link repaired where target valid; frozen `objects.inv` inventories remove network nondeterminism. Remaining upstream defects (malformed hidden comments in `falcon_h1`, nine pages lacking `<h1>`, partial translations, stale upstream URLs/anchors) are disclosed in `investigation/KNOWN-DIVERGENCES.md`.

## Licence, attribution and independence

Upstream content and libraries are Apache-2.0 by Hugging Face; see `NOTICE.md`, `ATTRIBUTION.md` and `upstream/*/LICENSE`. Experiment scripts, templates and report material are provided under Apache-2.0 (`LICENSE`). Nift is a separate project. No Hugging Face issues, pull requests or contacts were created from this experiment.

## Infrastructure

- **Round One:** temporary Linode `hug8` (`115114395`), G8 dedicated 8 vCPU / 32 GiB, us-sea; created 2026-12-28T21:13:11Z, deleted 2026-12-29T06:06:51Z (8.895 h); estimated **US$3.74** at $0.42/h.
- **Round Two (including Transformers CI experiment):** temporary Linode `hug8r2` (`115151961`), same class/region; created 2026-12-29T07:13:29Z, deleted 2026-12-29T11:31:58Z (4.308 h); estimated **US$1.81**. No extra instance for Transformers CI.
- **Final verification round:** temporary Linode `hug8r3` (`115170912`), same G8 class/region; created 2026-12-29T12:17:11Z, deleted 2026-12-29T14:33:20Z (2.269 h); estimated **US$0.95** (`benchmarks/results/linode-expenditure-round3.json`).
- **Combined estimated infrastructure expenditure: US$6.50** (temporary compute only; excludes engineering time, local workstations, network transfer, storage/artifacts and taxes). All three campaign instances were deleted after evidence collection; unrelated active campaign instances were untouched.
