# PARITY-CONTRACT.md

What "parity" means for this migration.

- [x] route parity — exact route inventory match against upstream HTML for all 5 collections (820 Transformers, 286 Hub, 53 Hub Python, 411 Diffusers en, 63 Datasets; 100%), checked by `verification/verify.py`.
- [x] generated-file parity — deterministic clean vs incremental publication byte-identical (`benchmarks/results/equivalence.json`), plus Markdown/llms/API/sitemap/search exported for every page.
- [x] content parity — upstream Markdown/MDX content retained; MDX `<Docstring>` counts equal rendered symbol counts on every page (0 mismatches); 0 missing docstring anchors; upstream HTML ID coverage 98.1–99.9%.
- [x] browser/visual parity (viewports: desktop 1440×950 and mobile 390×844 in Chromium 1243) — `verification/browser_check.js` passed all 8 areas on both variants; screenshots in `verification/screenshots/`.
- [x] runtime/interactive behaviour — search with collection/language filters, theme toggle, hfoptions tabs, KaTeX, mobile sidebar, Markdown/llms/API endpoints verified.
- [x] keyboard/accessibility behaviour — semantic headings, skip link, aria labels/roles, tab keyboard handlers, focus styles retained; automated browser checks plus accessibility-oriented markup review.
- [ ] redirects — legacy `/docs/<package>/...` paths normalised in generated links to `/docs/<package>/main/<lang>/...`; upstream `_redirects.yml` server redirects are not emulated (documented in `KNOWN-DIVERGENCES.md`).
- [x] search/indexing — per-collection/language JSON search indexes cover every page; incremental updates verified on guide/docstring/page/API/translation edits.
- [x] downloads/exports — Markdown page exports (`*.md`), `llms.txt`, chunked `llms-full.txt`, `sitemap.xml`, structured `api/*.json` verified by script and browser.

Equality rule per item: semantic parity for rendered documentation, exact route inventory and deterministic generated output after normalising upstream Python object-repr memory addresses and freezing external link inventories.

- Allowed divergences: see `KNOWN-DIVERGENCES.md` (inherited upstream stale links/anchors, partial translation coverage, minor slug differences, deterministic address display).
- Parity command(s): `verification/verify.py --upstream-root <upstream-html-root>`; `node verification/browser_check.js`; `scripts/build.py --cold && scripts/build.py` with `benchmarks/equivalence.py`.
- Reference used for comparison: upstream doc-builder HTML in `/root/upstream-out` (host deleted; verification report retained in `verification/results/verify-report.json`).
