# Round Two optimisation and verification (agent)

This document summarises the Round Two changes made on top of the Round One migration without modifying Nift core (v4.24.0).

## Implementation
- Converter (`scripts/mdconvert.py`): shared/reused Markdown singleton, whole-list docstring parameter renderer, nested-list/Tip correctness fixes, dedent/combined restore/comment stripping, upstream redirect lookup and fallback resolution, absolute `/docs` links for out-of-scope projects.
- Preparation (`scripts/prepare.py`, `scripts/extract_daemon.py`): persistent forked daemon per pinned Python environment; feature-scoped converter fingerprints (base + docstring/tip/code/links); fast stat/hash no-op index with `--verify-hashes`; unchanged-group/context skipping; lazy shared nav JSON; sharded search record updates.
- Search (`scripts/build_search.py`): 8 shards per group with plain+gzip outputs, per-shard source hashing and persisted cache state fixed to avoid in-place mutation; manifest v2.
- Exports (`scripts/exports.py`, `scripts/build.py`): parallel Markdown export, per-group incremental `llms` pruning, compact API v2 index + per-page JSON, redirect output, asset copy/prune caches.
- Client/server (`public/assets/site.js`, `scripts/serve.py`): client nav from shared JSON, gzip shard search via `DecompressionStream`, 301 redirects and translation fallback, accessibility enhancements.
- Verification (`verification/`): API v2 validator, independent link/fragment classifier, negative-control injection suite, expanded browser checks (nav/gzip/redirect/API page), axe accessibility audit.

## Final results (Linode G8 8 vCPU / 32 GiB, us-sea)
- Cold pipeline: 99.5 s faithful / 98.8 s agent (Round One 274/273 s; upstream 593.5 s).
- No-op 0.40 s wall; guide 2.67 s; docstring 2.57 s; API add/remove 2.47 s; page add/delete 2.32/1.92 s; template 1.01 s; nav 1.57 s; translation 2.57 s; shared converter component 62.9 s.
- Search gzip total 6.32 MB (plain 34.6 MB); API v2 compact Transformers index ~1.2 MB; 87 upstream redirects generated.
- Correctness: 1,751 HTML pages; 11,510 symbols with 0 API issues; 67,110 internal links checked; remaining 81 broken path occurrences/51 unique and 137 fragment occurrences/72 unique classified as inherited; 0 diff equivalence on 4,663 files both architectures; 5/5 negative controls; browser pass both; axe 0 violations on sampled pages both; recovery/interruption pass both.

## Evidence
Raw benchmark logs and JSON: `benchmarks/evidence-r2/`; results: `benchmarks/results/`; verification JSON: `verification/`. Round One evidence remains under `benchmarks/evidence/`.
