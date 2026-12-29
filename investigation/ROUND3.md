# Final verification round — Round Three (2026-12-29)

This document records the final controlled verification campaign on a fresh Linode G8 dedicated host (8 vCPUs, 32 GiB RAM, us-sea; instance `hug8r3` / `115170912`). No Nift core changes and no further open-ended optimisation were undertaken. All measurements use the official Nift v4.24.0 Linux binary (SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`) and the existing pinned upstream revisions and migration architectures.

## Methodology and measurement boundaries

- **Same host and interleaving:** upstream full publication and Nift cold builds were interleaved in rounds (upstream run N → faithful cold run N → agent cold run N for N=1..3; then faithful/agent cold runs 4–5). All services/daemons were stopped before each measured run; extract daemons were killed before each cold build.
- **Cold definition:** upstream cold = fresh empty `--build_dir`, no HTML page cache, dependency installation excluded (all environments pre-installed and warmed with one unmeasured full upstream pass); Nift cold = `scripts/build.py --cold` from clean `generated/`, `.nift/` derived state and generated `public/` artifacts, dependency installation excluded, extract daemon restarted. **OS filesystem page cache was left warm** for both workloads; no `drop_caches` was issued, so these are clean-application-snapshot/clean-output builds rather than cache-dropped disk-cold builds.
- **Scope parity:** after a warm-up observation that Diffusers has 117 extra committed translation pages, upstream was measured across **all nine language sets** (English collection builds plus separate `ja`, `ko`, `pt`, `zh` Diffusers builds), producing 1,750 documentation HTML/Markdown pages. Nift publishes the same 1,750 docs pages plus home (1,751 HTML) and additional search, API v2, sitemap, redirect, llms and Markdown exports. Upstream combined time is the sum of five collection publications (nine separate doc-builder invocations: Transformers, Diffusers-en, Diffusers-ja, Diffusers-ko, Diffusers-pt, Diffusers-zh, Hub, Hub Python, Datasets) within each run; upstream peak memory is the maximum of the sequential collection builds, not their sum.
- **Run counts:** 3 upstream complete cold runs; 5 faithful Nift complete cold runs; 5 agent Nift complete cold runs; 5 faithful Nift-only cold renders; 5 agent Nift-only cold renders; 5 complete no-change runs per architecture.
- **Memory:** consistent `benchmarks/measure.py` wrapper using GNU `time -v` peak process RSS (`max_rss_kib`) and sampled cgroup memory (`cg_peak_anon_mib`, `cg_peak_current_mib`) for every workload.
- **Verification:** refreshed `verification/verify.py` (including fresh upstream HTML route/ID comparisons), `verify_api.py`, and `audit_links.py` on both final trees after the matrix; output digest comparison across cold runs and Nift-only renders.

## Complete cold publication matrix

| Workload | Runs | Median | Min | Max | Stdev |
|---|---:|---:|---:|---:|---:|
| Upstream doc-builder complete cold publication (all five collections, all 9 language sets) | 3 | **655.9 s** | 649.3 s | 658.7 s | 4.83 s |
| Faithful Nift complete cold publication | 5 | **99.34 s** | 99.27 s | 99.60 s | 0.14 s |
| Agent Nift complete cold publication | 5 | **99.57 s** | 99.50 s | 99.70 s | 0.09 s |
| Faithful Nift-only cold render | 5 | **0.508 s** | 0.506 s | 0.508 s | 0.001 s |
| Agent Nift-only cold render | 5 | **0.506 s** | 0.506 s | 0.507 s | 0.0007 s |
| Faithful complete no-change publication | 5 | **0.4038 s** | 0.4037 s | 0.4042 s | 0.0002 s |
| Agent complete no-change publication | 5 | **0.4036 s** | 0.4031 s | 0.4040 s | 0.0003 s |

- **Complete-publication speedup vs upstream:** **6.60× faithful**, **6.59× agent** (median upstream 655.9 s / median Nift complete cold). The previous ~6× figure is updated from the fresh measurements; the upstream baseline is now re-measured on the same host and scope, not historical.
- Upstream per-collection cold wall medians (min–max): Transformers 336.32 s (333.31–340.36); Diffusers all five languages 187.73 s (187.56–188.91) [en 86.80, ja 23.10, ko 28.46, pt 22.65, zh 27.19 medians]; Hub docs 40.40 s (40.36–40.57); Hub Python 48.99 s (47.95–53.26); Datasets 39.49 s (39.08–39.64). Aggregate peak anon memory 11,294 MiB / peak process RSS 10.4 GiB; Nift complete pipeline median cgroup anon 760 MiB (faithful) / 760 MiB (agent), peak current ~1.37 GiB, peak process RSS ~262 MiB.
- Faithful complete-cold stage medians: extraction 36.22 s, MDX→HTML conversion 46.37 s, navigation 0.275 s, route contexts 2.084 s, **Nift rendering 0.482 s**, search 1.360 s, exports 10.973 s. Complete wall 99.34 s. **Nift accounts for ~0.49% of complete publication time** (0.482/99.34); extraction + conversion (~82.6 s) dominate. Further Nift renderer optimisation therefore has very limited end-to-end leverage.
- Agent complete-cold stage medians: extraction 36.26 s, conversion 46.47 s, Nift 0.462 s (0.46% of 99.57 s), search 1.359 s, exports 10.959 s.
- Output: final asset rule excludes Python interpreter cache (`__pycache__`/`.pyc`); final smoke builds produce 4,686 files / 284.7 MB faithful and 281.9 MB agent, 1,751 HTML each. Raw matrix runs 2–5 had 4,689 files because three `__pycache__` files created by first extraction were copied as assets before the cleanup rule; excluding those three cache files, all five cold manifests are byte-identical (faithful digest `ccb290209d1d...`; agent `7cb18a836733...`). Nift-only renders reproduce the cold HTML outputs exactly. See `benchmarks/evidence-r3/` for raw JSON/logs.
- Upstream output: 1,750 HTML / 1,750 Markdown docs across nine language builds (matching Nift's 1,750 docs pages; Nift adds home + search/API/llms/etc.).

## Nift-only ~10× render improvement explained

Controlled same-host comparison using the Round One migration commit (`3dea9a4` faithful / `20420a6` agent) prepared on the same host versus final Round Two code:

| Variant | Route context total | HTML output | Template | Nift-only median (5 runs) | Relative |
|---|---:|---:|---|---:|---:|
| Round One faithful (server-rendered nav) | 112.12 MB | 219.08 MB | 6,515 B, injects nav file + loops 820/collection items | 4.948 s | 1.00× |
| Round Two faithful (client-side shared nav) | 112.19 MB | 113.14 MB | 6,367 B, no nav inject/loop; `nav_url` only | 0.508 s | **9.74× faster** |
| Round Two faithful with nav loop restored (controlled) | same contexts | 219.08 MB | eager-nav template | 4.947 s | matches Round One |
| Round One agent | 111.18 MB | 206.27 MB | 5,491 B, nav inject/loop | 4.899 s | 1.00× |
| Round Two agent | 111.23 MB | 110.36 MB | 5,419 B, no nav inject/loop | 0.506 s | **9.67× faster** |
| Round Two agent with nav loop restored | same contexts | 206.35 MB | eager-nav template | 4.897 s | matches Round One |

- Route context sizes, body totals (~102.27 MB both), nav JSON files (9 files, 445,978 B) and worker count (8) are essentially unchanged between rounds. The template is only ~150 B smaller and has the same logical sections.
- The controlled eager-nav control restores the Round One server-side nav loop in the Round Two template without changing contexts, and **reproduces the entire ~4.4 s difference**: 4.947 s vs 0.508 s faithful; 4.897 s vs 0.506 s agent. HTML output is ~48% smaller because 1,751 pages no longer embed repeated navigation markup.
- Supported conclusion: the approximately 10× Nift-only improvement is overwhelmingly attributable to **removing per-page server-side navigation injection/rendering and moving navigation to shared client-side JSON** (eliminating nav file injection, 1,751 repeated nav loops and ~100 MB of repeated HTML output), not to context-size reduction, worker count, template-engine changes or a different Nift version. Some secondary gains from smaller template/output and reduced memory (~50 MiB → ~25 MiB cgroup anon) are consistent with the same architectural change.

## Template engine comparison (legacy vs VM-strict)

Paired five-run ABBA-style test on final Round Two architectures, same prepared state, same 8 threads, `NIFT_VM_TEMPLATES=1` (strict admission) with `NIFT_TEMPLATE_STATS`; legacy is default `NIFT_VM_TEMPLATES` unset. Both remove Nift state/HTML before every run.

| Architecture | Legacy median | VM-strict median | Render speedup | Output equality | VM admission/fallback |
|---|---:|---:|---:|---|---|
| Faithful | 0.5062 s | **0.3554 s** | 1.42× (-29.8%) | 5/5 pairs byte-identical (1,751 HTML) | 1,751/1,751 admitted, 0 fallbacks, 0 errors |
| Agent | 0.5055 s | **0.3539 s** | 1.43× (-30.0%) | 5/5 pairs byte-identical (1,751 HTML) | 1,751/1,751 admitted, 0 fallbacks, 0 errors |

- VM stats: 9 template compilations, 1,742 cache hits, 1,751 VM executions per pair; compile total ~17–19 ms, execution total ~1.33–1.35 s across worker threads.
- **Updated recommendation:** VM-strict is now the fastest verified renderer for this simplified Round Two template and passed strict admission + full byte equivalence; it is a reasonable opt-in for full rebuilds (`NIFT_VM_TEMPLATES=require` or project `template-engine: vm-strict`). However, because Nift is only ~0.5% of complete publication (~99 s), the ~0.15 s saving is ~0.15% end-to-end and changes no headline result. Legacy remains Nift's default and is the safer compatibility fallback; either engine is acceptable for this workload. NHM London differs because its large template-heavy 7.2M-page project amortizes VM compilation over many pages and spends a large fraction of time inside Nift, giving large end-to-end gains; Hugging Face has a small 1,751-route render stage dominated by Python conversion/extraction. Round One's old nav-loop template also showed VM slower (6.15 vs 5.00 s), confirming that template structure determines the crossover.

## Correctness qualifications after fresh verification

- Routes: 1,750 manifest documentation pages + home = 1,751 HTML; 0 missing/unknown; 100% route coverage against fresh upstream HTML for all 5 collections (1,633 English routes) and all translated routes verified by own route set.
- **11,510 API symbols with verified generated API anchors:** all API v2 pages/anchors checked: 7,886 Transformers + 684 Hub Python + 2,448 Diffusers-en + 12 Diffusers-ko + 2 Diffusers-zh + 478 Datasets = 11,510; `anchor_ok` 11,510, `anchor_missing` 0, index/page issues 0. This verifies generated API anchors and structured API payloads; it does **not** claim every documentation hyperlink/fragment is valid.
- **81 inherited broken-path occurrences (51 unique target paths):** all classified `upstream_link_to_missing_page` — targets absent from the pinned upstream source (stale upstream links/removals); none are missing Nift routes.
- **137 inherited missing-fragment occurrences (51 unique `path#fragment` pairs / 72 affected page+fragment pairs):** classified as 64 upstream stale anchors, 34 upstream source same-page anchors, 19 upstream translation anchor mismatches, 19 template/legacy anchors and 1 docstring/template anchor. Disclosed, not hidden.
- Redirect mappings: 87/87 generated redirect targets resolve. `verify_api.py`: 0 issues. `audit_links.py` confirms no generated/route-level broken link category beyond inherited upstream targets.
- Fresh upstream HTML ID coverage: Transformers 99.55%, Hub 99.86%, Hub Python 99.93%, Diffusers 99.92%, Datasets 98.33% (aggregate 96,015/96,383 = 99.62%).
- Upstream defects corrected or mitigated by the migration: malformed/unclosed `hfoptions`/`hfoption` and self-closing div blocks balanced/rendered; nondeterministic Python object-repr addresses in docstring signatures normalised to `0x...`; nested docstring parameter lists and Tip rendering corrected; inherited legacy links normalized and 87 upstream redirects generated with English fallback for untranslated routes; malformed trailing-bracket link target repaired when valid; frozen `objects.inv` inventories remove external-fetch nondeterminism. Remaining upstream defects (malformed hidden comments in `falcon_h1`, nine pages lacking `<h1>`, partial translations, stale upstream links/anchors) are retained/disclosed in `KNOWN-DIVERGENCES.md`.
- Browser/axe evidence from Round Two remains applicable to the byte-identical rendered output; fresh verification script passes all structural/API/link checks. Negative controls (5/5 faults detected) and incremental-vs-clean equivalence (4,663 files, 0 diff) retained from Round Two.

## Infrastructure and evidence

- Round Three temporary Linode: `hug8r3` (`115170912`), G8 dedicated 8 vCPU / 32 GiB / us-sea; created 2026-12-29T12:17:11Z and deleted 2026-12-29T14:33:20Z (2.269 h), estimated **US$0.95** at $0.42/h. Round One `$3.74` + Round Two `$1.81` + Round Three `$0.95` = **US$6.50** estimated infrastructure expenditure (temporary compute only; excludes engineering time, local workstations, networking, storage/artifacts and taxes). All campaign Linodes (`115114395`, `115151961`, `115170912`) were deleted; no unrelated instances were touched.
- Raw evidence: `benchmarks/evidence-r3/matrix/` (all measured JSON/logs, upstream outputs manifest, analysis results, VM stats), `benchmarks/evidence-r3/verification/` (fresh reports), `benchmarks/r3/` (matrix, attribution, VM scripts), `benchmarks/results/r3-*.json`. Retained Round Two evidence remains in `benchmarks/evidence-r2/`; Round One upstream evidence in `benchmarks/evidence/`.
