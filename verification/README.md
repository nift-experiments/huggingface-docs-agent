# Verification

Run from the repository root:

```sh
.venv/bin/python verification/verify.py --upstream-root /path/to/upstream-html
node verification/browser_check.js --base http://127.0.0.1:8000 --out verification/results/browser-report.json --executable /path/to/chromium
python3 scripts/serve.py --port 8000
```

`verify.py` checks exact route inventory, API/search/manifest counts, MDX `<Docstring>` vs rendered symbol counts, docstring anchors, token/component leaks, every internal link/fragment, and upstream HTML route + ID coverage. `browser_check.js` (Playwright/Chromium) exercises the home page, guide rendering, API docstrings/params, search dialog and collection filter, hfoptions tabs, KaTeX math, Markdown/llms/API exports and mobile sidebar. Results and screenshots are stored in `results/` and `screenshots/`.

Final retained result: 1,750 documentation pages + home (1,751 HTML), 100% route coverage for all 5 collections, 0 MDX/docstring count mismatches, 0 missing docstring anchors, 0 token leaks, 11,510 API symbols; 130 upstream-stale internal link occurrences and 133 upstream-stale fragment references remain (all inherited; see `investigation/KNOWN-DIVERGENCES.md`). Chromium browser suite: 8/8 checks passed for both variants.
