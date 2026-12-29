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

## Measured results — Round Two (Linode G8 dedicated 8 vCPU / 32 GiB RAM, `us-sea`, 2026-12-29)

All measurements use Nift v4.24.0 on the same host, with raw evidence in `benchmarks/evidence-r2/` and `benchmarks/results/`. Round One results are retained in `HANDOVER.md` and the published lab report for history.

- **Cold complete pipeline:** **99.5 s** faithful (98.8 s agent) vs 274 s/273 s in Round One and 593.5 s upstream cold (~6.0× faster than upstream, ~2.76× faster than Round One). Breakdown faithful: extraction 33.7 s, conversion 46.3 s (was 177.3 s), nav 0.28 s, context 2.05 s, Nift render ~0.6 s, search 1.36 s, exports 10.9 s. Output: 4,689 files / 284.7 MB faithful; 4,686 files / 281.9 MB agent; 1,751 HTML pages.
- **Incremental publication (faithful / agent):** no changes **0.40 s** wall (was 4.85 s); one guide 2.67 s / 2.67 s (was 6.67 s); ten guides 3.73 s / 3.68 s; Python docstring 2.57 s / 2.57 s (was 7.27 s); add/remove API symbol 2.47 s / 2.47 s (was 6.57 s); add/delete page 2.32 s / 2.32 s and 1.92 s / 1.92 s (was 9.60/9.86 s); shared template 1.01 s (Nift rebuilds all 1,750 pages in 0.60 s); navigation 1.57 s; one translation 2.57 s; shared converter-component edit 62.9 s (46.6 s conversion, all 1,750 pages re-converted).
- **Incremental vs clean equivalence:** byte-identical for representative guide + docstring edits on both architectures: 4,663 non-asset files, **0 diff / 0 missing / 0 extra** (`benchmarks/results/equivalence.json`). This validation also caught and led to a fix for a search-state cache-persistence bug in `build_search.py`.
- **Search, API and redirects:** 8-shard search indexes plus gzip: 34.6 MB plain / **6.32 MB gzip** (-82%); incremental search update ~0.16 s. Structured API v2 uses compact per-group indexes (**~1.2 MB** Transformers index vs 26.6 MB) plus per-page symbol JSON; 11,510 symbols with 100% anchor coverage. 87 upstream `_redirects.yml` mappings generated to `public/redirects.json` and `public/_redirects`; preview server serves 301 redirects and English-translation fallback.
- **Native targeted Nift render:** 1,751 pages in ~0.6 s (single template change), versus 5.00 s in Round One; single-guide 2.6 s target remains above the aspirational <2 s.
- **Correctness verification:** route parity 100% (1,751 HTML pages); 0 API index/page issues; 0 docstring count/anchor mismatches; 67,110 internal links checked. Remaining 81 broken-path occurrences (51 unique targets) are all classified as upstream links to pages absent at the pinned upstream commit; 137 fragment occurrences (72 unique) are upstream stale/same-page/translation anchors or template/docstring anchors (details in `verification/link-audit.json`). 87/87 redirect targets resolve. Negative controls: all 5 injected faults caught (`verification/negative-controls.json`). Chromium browser checks pass all functional checks including client-rendered nav, gzip shard search, redirects and API v2 page JSON; axe-core WCAG 2.1 A/AA checks report 0 violations on four representative pages for both variants after link-underline, footer-link, scrollable-region focus and contrast improvements.
- **Portability and recovery:** moved checkout no-op 0.101 s; touching input mtimes under `hybrid` stays a no-op 0.101 s while `modified` rebuilds all pages in 0.50 s faithful / 0.45 s agent; interrupted Nift build resumes byte-identically; SIGINT during cold prepare and during forced exports both recover to the pre-interruption output hashes (`benchmarks/results/recovery.json`, `portability.json`).
- **Serving:** Python preview server 1,044 req/s faithful / 979 req/s agent at 16 clients, 421 / 393 MB/s, median 4.62 / 4.76 ms, 0 errors; HTML/assets ~0.6 ms, gzip search shard ~0.63 ms, API group index ~0.91 ms, nav JSON ~0.60 ms (local preview measurement, not a CDN benchmark).

### Upstream comparison summary (Round One baseline retained)

### Upstream comparison summary

| Collection | Upstream cold (s) | Upstream warm median (s) | Upstream cached no-op (s) | Upstream cached edit (s) | Upstream peak anon (MiB) | Nift full render 8 workers (s) | Nift target single page (ms internal) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Transformers | 378.3 | 346.5 | 58.8 | 51.3 | 11,201 | 5.00 | 35–62 |
| Diffusers | 87.7 | 88.3 | 20.3 | 28.1 | 3,722 | included in 5.00 | 35–62 |
| Hub docs | 40.3 | 40.6 | 13.8 | 22.4 | 2,472 | included in 5.00 | 35–62 |
| Hub Python SDK | 48.0 | 49.3 | 23.8 | 23.8 | 2,295 | included in 5.00 | 14 |
| Datasets | 39.1 | 39.0 | 13.7 | 22.5 | 2,289 | included in 5.00 | 35–62 |

## Correctness and known divergences

- Route parity: exact 100% route inventory match against built upstream HTML for all five collections; 1,750 documentation pages + home.
- Docstrings: 0 MDX-vs-rendered symbol count mismatches; 0 missing docstring anchors; 11,510 API symbols indexed. Upstream HTML ID coverage is 99.17% Transformers, 99.86% Hub, 99.93% Hub Python, 99.84% Diffusers and 98.11% Datasets; remaining differences are minor upstream naming/slug differences (e.g. malformed `****params**` and punctuation in headings).
- Links: 67,110 internal links checked; **81 broken path occurrences (51 unique targets)** remain, all classified as upstream links to pages absent from the pinned upstream source; **137 missing fragment occurrences (72 unique)** are tracked in `verification/link-audit.json` (64 upstream stale anchors, 34 upstream source same-page anchors, 19 translation anchor mismatches, 19 template/legacy anchors, 1 docstring anchor). 87/87 generated redirect targets resolve. No component/template token leaks.
- Additional verification: `verification/verify_api.py` (0 issues), `verification/audit_links.py`, `verification/negative_controls.py` (5/5 injected faults detected on faithful), browser suite (passes both), axe-core (0 WCAG A/AA violations on sampled pages both), and recovery/interruption checks (pass both).
- Upstream deficiencies recorded separately: malformed HTML comments in `falcon_h1` hiding two Docstrings; missing `</hfoptions>`/`</hfoption>` tags in `olmoe`/`blt`; object-repr memory addresses in docstring signatures (normalised by this migration to deterministic `0x...`); nine upstream pages lacking an `<h1>`; upstream cached builds are nondeterministic when external `objects.inv` fetches fail or object addresses change. Our pinned external inventories and address normalisation remove the external network/address nondeterminism for the migration.
- `KNOWN-DIVERGENCES.md` lists the full classification.

## Licence, attribution and independence

Upstream content and libraries are Apache-2.0 by Hugging Face; see `NOTICE.md`, `ATTRIBUTION.md` and `upstream/*/LICENSE`. Experiment scripts, templates and report material are provided under Apache-2.0 (`LICENSE`). Nift is a separate project. No Hugging Face issues, pull requests or contacts were created from this experiment.

## Infrastructure

Round Two used one temporary Linode `g8-dedicated-32-8` (8 dedicated vCPU, 32 GiB RAM) in Seattle (`us-sea`), instance `hug8r2` / `115151961`, created 2026-12-29T07:13:29Z and deleted 2026-12-29T11:31:58Z (4.308 h); estimated cost **$1.81** at $0.42/h (`benchmarks/results/linode-expenditure.json`). Round One used instance `115114395` (8.895 h, **$3.74**); combined campaign infrastructure estimate **$5.55**. No other instances were touched; unrelated active campaign instances were left running. All evidence was collected before deletion.
