# Benchmarks and evidence

All scripts run against the repository root and write raw measurements/logs to `benchmarks/raw/` and summaries to `benchmarks/results/`.

- `nift_bench.py` — repeated full cold renders (workers 1/2/4/8, 3 runs each), hybrid/hash/modified no-op and dependency edit, targeted builds (1/10/100 pages, up to complex API/tabs pages), VM-strict vs legacy.
- `edit_scenarios.py` — incremental publication scenarios (no-op, 1/10 guides, docstring change, add/remove API symbol, add/delete page, shared template, navigation, translation, shared converter component).
- `equivalence.py` — byte-level comparison of incremental publication vs clean cold rebuild for representative edits.
- `portability.py` — moved checkout, mtime touch under hybrid/modified, SIGINT interruption + resume hash equivalence, repeated agent-style sessions.
- `serve_bench.py` — local clean-URL preview server latency/throughput over HTML/assets/search/API endpoints.
- `measure.py` — cgroup-aware `/usr/bin/time` measurement wrapper.


## Results (2026-12-29, Linode G8 dedicated 8 vCPU / 32 GiB, `us-sea`)

Summaries in `results/`; raw JSON/logs in `raw/`; upstream doc-builder builds, frozen requirements/install times, host info and dependency footprints in `evidence/`; infrastructure receipt in `results/linode-expenditure.json`.

- Nift 1,751-page full render: **5.00 s** at 8 workers (27.21 s/1, 13.68 s/2, 6.90 s/4), ~58 MiB peak RSS, ~49 MiB cgroup anon median.
- Complete clean pipeline: prepare 214.5 s (extraction 34.6 s + conversion 177.3 s) + Nift 5.0 s + search 0.5 s + exports 53.6 s ≈ 274 s vs upstream cold 593.5 s / warm 563.7 s; output 384.7 MB (faithful) / 371.9 MB (agent).
- Incremental complete publication: no-op 4.85 s; one guide 6.67 s (1 page); 10 guides 7.22 s; docstring 7.27 s; API add/remove 6.57 s; add/delete page 9.60/9.86 s; template 9.90 s; nav 8.39 s; translation 6.71 s; shared converter 242.5 s.
- Targeted Nift internal: 14–62 ms per page; 100 pages 460 ms.
- Incremental vs clean: byte-identical (`equivalence.json`), 3,586 non-asset files, 0 diffs.
- Portability/recovery: moved checkout no-op 0.15 s; mtime touch hybrid no-op 0.15 s vs modified rebuild 4.89 s; interrupted resume 4.80 s, byte-identical; cross-machine checkout no-op 0.14 s.
- Serving: 0.58–0.67 ms median HTML/assets, 12–14 ms for multi-MB search/API JSON; 233–275 req/s loopback at 16 workers.

## Final verification round (Round Three, 2026-12-29)

- `r3/upstream.sh` — upstream complete cold publication matrix (five collections + four Diffusers translation builds, 3 runs; warm-up run excluded).
- `r3/matrix.py` — interleaved upstream/Nift cold matrix, 5 no-change runs each, 5 Nift-only legacy renders each; captures cgroup memory and output manifests.
- `r3/analysis_r1_eager.py` / `r3/analysis_vm.py` — controlled Round One vs Round Two Nift-only comparison, eager server-nav control on final architectures, and paired legacy vs VM-strict benchmark with output equivalence.
- Raw final-round evidence: `benchmarks/evidence-r3/`; summaries: `benchmarks/results/r3-*.json`; detailed report: `investigation/ROUND3.md`.
- Fresh final metrics: upstream median **655.9 s** (3 runs); Nift complete cold median **99.34 s faithful / 99.57 s agent** (5 runs) → **6.60× / 6.59×**; Nift-only legacy **0.508 / 0.506 s**; no-change **0.4038 / 0.4036 s**; VM-strict **0.355 / 0.354 s** with byte-identical output.

