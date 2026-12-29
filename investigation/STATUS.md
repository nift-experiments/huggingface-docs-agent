# STATUS.md

Status: **complete** (2026-12-29). Repository `huggingface-docs-agent` builds cleanly from the pinned sources, verifies with acknowledged upstream link/translation divergences, and retains raw benchmark, install, upstream and browser evidence. The sibling implementation is `huggingface-docs`.

## Phases

| Phase | Status | Evidence |
| --- | --- | --- |
| 1 Baseline frozen | done | `BASELINE.md`, pinned commits and frozen `upstream/`, frozen `upstream/external-objects-inv/` |
| 2 Parity contract + fixtures | done | `PARITY-CONTRACT.md`, upstream HTML route/ID comparison in `verification/results/verify-report.json` |
| 3 Initial Nift structure + compatibility proof | done | `scripts/prepare.py`, `scripts/mdconvert.py`, `scripts/extract_worker.py`, `templates/page.html` |
| 4 Shared shells/templates | done | shared page/home templates, original CSS/JS, vendor KaTeX fonts |
| 5 Authored content | done | upstream Markdown/MDX sources retained under `upstream/`, 1,750 pages prepared |
| 6 Source compatibility | done | doc-builder MDX/autodoc retained; deterministic Python-Markdown conversion; frozen external link maps |
| 7 Route/content/render/browser/behaviour parity | done | 100% route coverage, 0 docstring count/anchor mismatches, Chromium browser suite passed (8/8 areas) |
| 8 Incremental correctness | done | `benchmarks/results/edit-scenarios.json`, SIGINT resume byte-identical; shared preparation pipeline byte-identical incremental vs clean on faithful sibling (`../huggingface-docs/benchmarks/results/equivalence.json`) |
| 9 Performance campaign | done | `benchmarks/results/nift-bench.json`, upstream benchmark evidence, 242.5 s shared component bottleneck documented |
| 10 Final parity revalidation | done | `verification/results/verify-report.json` after final build, browser reports |
| 11 Final benchmark campaign | done | repeated 3× runs in `benchmarks/results/`, raw logs in `benchmarks/raw/` |
| 12 Clean-checkout verification | done | `portability.py` moved checkout, mtime robustness, SIGINT resume byte-identical; full clean build and verification passed |
| 13 Handover / final report | done | `README.md`, `HANDOVER.md`, this status, lab report at `lab.nift.dev/sites/huggingface-docs/` |

## Architecture and campaign evidence

- Retained upstream `doc-builder` MDX/autodoc extraction and Python package introspection; replaced SvelteKit/Vite HTML rendering with deterministic Python HTML body preparation and Nift template composition. No upstream production HTML is consumed.
- Shared templates and generated route JSON keep collection/language boundaries explicit; generated static outputs are not committed.
- Worker scaling: 27.21 s (1), 13.68 s (2), 6.90 s (4), 5.00 s (8) for 1,751 pages; worker count 8 default.
- Incremental modes: hybrid no-op 0.051 s; hash no-op 0.252 s; modified no-op 0.051 s; hybrid survives mtime-only changes while modified rebuilds all pages. Recommended default: hybrid.
- Template engine: legacy chosen; VM-strict full build slower (6.15 s vs 5.00 s faithful, 5.70 s vs 4.95 s agent).
- Deferred optimisation: parameter-by-parameter Python-Markdown rendering in docstring conversion (~177 s full prep); converter fingerprint global invalidation (242.5 s shared component edit). Incremental flows are unaffected and remain ~5–10 s complete.

## Current

- Checkpoint: completion, uploaded to `nift-experiments/huggingface-docs-agent`.
- Known blockers: none blocking; inherited upstream link/anchor discrepancies disclosed in `KNOWN-DIVERGENCES.md`.
- Temporary Linode: deleted; receipt `benchmarks/results/linode-expenditure.json`.
