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

- **Preparation (`scripts/prepare.py`, `scripts/mdconvert.py`, `scripts/extract_worker.py`).** The extract worker runs in each documented library's pinned Python environment and invokes doc-builder's exact Markdown/MDX, autodoc, anchor mapping and cross-link resolution. Per-page source, docstring-source and include dependencies are cached in `generated/cache/state/<collection>-<lang>.json`, so a change re-extracts only affected pages. `mdconvert.py` converts doc-builder MDX to deterministic HTML: Docstring signatures/parameters/returns/raises, `ExampleCodeBlock`, `Tip` callouts, `Added`/`Changed`/`Deprecated`, `hfoptions` tabs, framework tabs, inference snippets, notebook dropdowns, copy menus, Pygments code highlighting and KaTeX math. Generated page bodies, route contexts, navigation, metadata and search records are written under `generated/`; `content/` is optional and page bodies are injected from compact route JSON.
- **Nift publication (`templates/page.html`, `templates/home.html`).** One shared template renders the shell, navigation, breadcrumbs, TOC, previous/next links, language/collection selectors, theme switch, search dialog, code copy controls and structured metadata. `incremental-mode: hybrid` is the default; `build-threads: 8`. Legacy templating is retained because VM-strict was measured slower on this workload (see below).
- **Search and exports (`scripts/build_search.py`, `scripts/exports.py`).** Static per-collection/language JSON search indexes (title, headings, API symbol names and full page text) are loaded by a dependency-free vanilla JS dialog with collection and language filters. The export stage writes Markdown page exports (with an agent pointer), per-collection `llms.txt`, chunked `llms-full.txt` (pruned incrementally), `sitemap.xml`, and structured API JSON (`public/api/<collection>-<lang>.json` with stable symbol names, signatures, parameter descriptions, return types, raises and source links).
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

## Measured results (Linode G8 dedicated 8 vCPU / 32 GiB RAM, `us-sea`, Ubuntu 24.04, 2026-12-29)

All measurements are from the released Nift v4.24.0 binary on one host, sequentially, with raw JSON/log evidence in `benchmarks/results/` and `benchmarks/evidence/`.

- **Upstream doc-builder HTML builds (pinned docs, upstream supported HTML page cache and light dependency install):** cold builds: Transformers 378.3 s, Diffusers 87.7 s, Hub 48.0 s (hfhub) / 40.3 s (hub docs), Datasets 39.1 s; combined cold 593.5 s; warm full median combined 563.7 s. Peak cgroup anonymous memory 2.3–11.2 GiB; Transformers needed `NODE_OPTIONS=--max-old-space-size=16384` (default 4 GiB Node heap failed at ~317 s). Cached no-change rebuilds: Hub 13.8 s, hfhub 23.8 s, Datasets 13.7 s, Diffusers 20.3 s, Transformers 58.8 s; cached single-guide edits: 22.4–51.3 s.
- **Nift full render (prepared route contexts, no prebuild hook):** 1,751 pages in **5.00 s** with 8 workers (transformers/agent similar 4.95 s); scaling median 27.21 s (1 worker), 13.68 s (2), 6.90 s (4), **5.00 s (8)**; Nift peak RSS ~58 MiB (cgroup anon ~49 MiB) at 8 workers. VM-strict full build was slower (6.15 s faithful / 5.70 s agent) and a single small page was also slower, so legacy templating is recommended.
- **Complete clean publication pipeline (upstream doc-builder extraction + MDX conversion + Nift + search + Markdown/API/llms exports):** ~274 s faithful (prepare 214.5 s: extraction 34.6 s + conversion 177.3 s; Nift render ~5.0 s; exports 53.6 s) and ~273 s agent, compared with 593.5 s upstream cold (~2.2× faster) and with much lower memory. Conversion is currently the dominant stage (Python-Markdown rendering; per-parameter rendering in docstrings from pre-0.7 doc-builder sources is the main hotspot and a known optimisation opportunity). Output: 3,612 files, 384.7 MB faithful / 371.9 MB agent (agent ~3.3% smaller); 1,751 HTML pages and 1,750 Markdown exports each.
- **Incremental publication (faithful; agent is within noise):** no changes 4.85 s (prepare discover 2.88 s, Nift 0.04 s, search 0.43 s, exports 0.98 s); edit one Markdown guide 6.67 s total / 1 page rebuilt / Nift 0.07 s; edit 10 guides 7.22 s / 10 pages; modify one Python docstring 7.27 s (re-extracted 2 pages, Nift 0.04 s); add API symbol 6.57 s / remove API symbol 6.57 s; add documentation page 9.60 s (nav dependency invalidated the collection: 822 pages); delete page 9.86 s (821 pages); edit shared template 9.90 s (all 1,750 pages); edit navigation 8.39 s (820 collection pages); update one Japanese translation 6.71 s (1 page). A shared converter-component edit is global by design (1,750 pages re-converted/rebuilt; 242.5 s) and is the main limitation of the current shared-renderer architecture. The shared preparation pipeline was verified **byte-identical to an equivalent clean build** on the faithful sibling (`huggingface-docs/benchmarks/results/equivalence.json`, 3,586 non-asset files, 0 diff/missing/extra); the agent variant uses the same preparation with compact template/minified bodies and independently passed full verification and browser checks.
- **Native targeted Nift builds (Nift internal time; wall includes ~15–35 ms launch/measure overhead):** single guide 34.9 ms, API reference page 14.4 ms, complex API page 61.5 ms, hfoptions tabs page 35.5 ms, 10 explicit pages 18.8 ms, 100 explicit pages 460 ms. Compare upstream cached single-page edit 22.4–51.3 s.
- **Search and local serving:** per-collection/language JSON index total 34.6 MB; incremental search update after an edit ~0.45 s; Python preview server median latency 0.58–0.67 ms for HTML/assets, 12.1 ms for the ~25 MB Transformers search index, 14.4 ms for the ~26 MB API JSON; 16-client loopback throughput 233 req/s faithful / 275 req/s agent (~1.3–1.56 GB/s), zero errors. This is a local preview measurement, not a production CDN benchmark.
- **Portability and recovery:** moved checkout no-op 0.15 s; touching all input mtimes under `hybrid` remained a no-op (0.15 s) while `modified` rebuilt all 1,751 pages (4.89 s), demonstrating hybrid's content verification value; SIGINT mid-build cancelled safely (115 pages completed, 1,636 remaining; agent 111/1,640), and `nift build` resumed in 4.80 s with all 1,751 outputs byte-identical; transferred state to a second checkout/machine completed no-op in 0.14 s at ~15 MiB RSS; repeated no-op sessions ~50–100 ms.
- **Browser verification:** Chromium checks passed for both variants: home/cards/theme, guide rendering, API docstrings/parameters, search with collection filter, hfoptions tabs, KaTeX math, Markdown/llms/API exports and mobile sidebar toggle; no page JS errors, no same-origin failed requests. Screenshots and JSON reports are under `verification/`.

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
- Links: 998,147 internal links checked (faithful); **130 broken path occurrences (81 unique targets)** and **133 missing fragment occurrences** remain, all traced to upstream sources: partial-translation links to untranslated pages (the live HF site shows an English-redirect notice), stale relative/absolute links in upstream guides/docstrings (e.g. `../../generation_strategies`, `#training`, missing `multilingual`/`task_summary` pages) and malformed URLs such as `see https://...`. No component/template token leaks.
- Upstream deficiencies recorded separately: malformed HTML comments in `falcon_h1` hiding two Docstrings; missing `</hfoptions>`/`</hfoption>` tags in `olmoe`/`blt`; object-repr memory addresses in docstring signatures (normalised by this migration to deterministic `0x...`); nine upstream pages lacking an `<h1>`; upstream cached builds are nondeterministic when external `objects.inv` fetches fail or object addresses change. Our pinned external inventories and address normalisation remove the external network/address nondeterminism for the migration.
- `KNOWN-DIVERGENCES.md` lists the full classification.

## Licence, attribution and independence

Upstream content and libraries are Apache-2.0 by Hugging Face; see `NOTICE.md`, `ATTRIBUTION.md` and `upstream/*/LICENSE`. Experiment scripts, templates and report material are provided under Apache-2.0 (`LICENSE`). Nift is a separate project. No Hugging Face issues, pull requests or contacts were created from this experiment.

## Infrastructure

One temporary Linode `g8-dedicated-32-8` (8 dedicated vCPU, 32 GiB RAM, 320 GB SSD) in Seattle (`us-sea`), instance `115114395`, created 2026-12-28T21:13:11Z and deleted 2026-12-29T06:06:51Z (8.895 h); estimated cost **$3.74** at $0.42/h (`benchmarks/results/linode-expenditure.json`). No other instances were touched; unrelated active campaign instances were left running. All evidence was collected before deletion.
