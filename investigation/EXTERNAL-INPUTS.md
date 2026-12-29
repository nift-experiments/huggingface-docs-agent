# EXTERNAL-INPUTS.md

Inputs that could move independently were either pinned in the repository or neutralised.

| Input | Source | Version/revision | Captured hash | Date | Deterministic | Moves w/o Git | Creds | Cache boundary | Freeze |
|---|---|---|---|---|---|---|---|---|---|
| Upstream docs + library sources | GitHub (5 repos + doc-builder) | exact commits in `BASELINE.md` | git SHA | 2026-12-28 | yes | no (pinned) | no | vendored under `upstream/` | frozen |
| Cross-project doc link maps (`objects.inv`) | `https://huggingface.co/docs/<pkg>/main/en/objects.inv` | live `main` at capture | SHA-256 per package in `upstream/external-objects-inv/MANIFEST.json` | 2026-12-29 | yes once frozen | yes | no | `upstream/external-objects-inv/*.json` loaded by `extract_worker.py` | frozen |
| Python package versions | PyPI via `uv` | `requirements-*-frozen.txt` from `uv pip list` | recorded package versions | 2026-12-28/29 | yes within pinned env | yes | registry | per-collection env under `/root/env`; requirements saved in `benchmarks/evidence/upstream-install/` | pinned in envs + recorded |
| Nift binary | official v4.24.0 release | 4.24.0 | SHA-256 `43f8c776...7b92` | 2026-12-28 | yes | no (pinned) | no | binary on host | pinned by SHA |
| Converter dependencies | PyPI | pinned in `requirements.txt` (markdown 3.10.2, pymdown-extensions 12.1, Pygments 2.21.1, PyYAML 6.0.3, beautifulsoup4 4.14.3, lxml 6.0.2) | versions | 2026-12-29 | yes | no | registry | project `.venv` | pinned |
| Search index / exports | generated locally | from pinned sources | `benchmarks/results/*.json`, raw logs | 2026-12-29 | yes | n/a | no | `generated/`, `public/` | regenerated |
| Host Python/OS | Linode Ubuntu 24.04, Python 3.12.3 | recorded in `benchmarks/evidence/host-info.txt` | n/a | 2026-12-29 | environment | yes | no | temporary Linode (deleted) | recorded |

No upstream production HTML, live search service, external analytics or network-fetched assets are used during migration builds; upstream guide images referenced by absolute URLs remain external links as in upstream documentation. All temporary infrastructure was deleted after evidence capture.
