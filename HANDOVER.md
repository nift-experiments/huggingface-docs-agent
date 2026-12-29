# HANDOVER.md
v0.0.8

This is a living handover for working effectively in a Nift project.

Canonical version:

https://nift.dev/HANDOVER.md

Check the version at the top of this file against the canonical copy when the
project is old, unfamiliar, or behaving differently from the current Nift
documentation.

To replace this file with the latest canonical version:

```sh
curl -fsSL https://nift.dev/HANDOVER.md -o HANDOVER.md
```

If this project has project-specific additions, preserve or reapply them when
updating the canonical handover.

This project uses Nift as part of its website build process.

Nift is the project's build-time templating and dependency layer. It does not determine what the website is about or what other technologies the project should use.

Keep the existing project architecture and use the project's normal HTML, CSS, JavaScript, frameworks, backend, and other tooling where appropriate.

Do not introduce Nift-specific machinery where ordinary web tooling is the clearer solution.

## Start here

Before making substantial changes:

1. Inspect `.nift/config.json` and `.nift/tracked.json`.
2. Inspect the existing `content/`, `templates/`, and output structure.
3. Read this project's `README.md` and other project-specific documentation.
4. Run:

```sh
nift status
```

During normal development, build frequently:

```sh
nift build
```

Use this throughout a task, not only at the end. Rebuild after meaningful
changes so Nift can surface template, path, dependency, configuration, and
tracking errors while the cause is still obvious.

In particular, run `nift build` immediately after editing
`.nift/config.json` or `.nift/tracked.json`.

Use:

```sh
nift status
```

when you want to inspect what Nift considers stale and why.

Successful `nift build` output may include indented `↳ ...` lines explaining
why a page was considered stale and rebuilt, such as a missing generated output
or a changed dependency. These are rebuild reasons, not errors. Actual build
failures are reported as errors and cause the build to fail.

Do not delete or recreate `.nift/`.

## Nift's core template model

Most Nift websites need very little Nift-specific syntax.

The three primitives you will use most often are:

```text
@content
@input(...)
@path(...)
```

`@content` inserts the tracked page's content into its template.

```html
<main>
    @content
</main>
```

`@content` should execute exactly once across the rendered template/input graph
for a tracked page. It is normally placed in the page's template; the tracked
content file supplies the content inserted there.

Content files may still use other Nift syntax when needed. If page text needs
to display Nift syntax literally, prefix the active sigil with `\` rather than
leaving it as template syntax:

```html
<code>\@content</code>
<code>\@path('about')</code>
<code>\$[title]</code>
```

This applies whenever `@...`, `$[...]`, or other Nift syntax is intended as
literal output rather than something Nift should execute or resolve.

`@input(...)` inserts a reusable file and automatically makes it a dependency of the output using it.

```html
@input('templates/header.html')

<main>
    @content
</main>

@input('templates/footer.html')
```

### Structured JSON and markup sources

Use name-first `@json` when a template needs immutable structured data:

```text
@json(name, path)
@json(name, schema-path, path)
@json(name, schema-name, path)
@json(name){...}
@json(name, schema-path){...}
@json(name, schema-name){...}
```

Inline bodies are evaluated as Nift templates before JSON parsing. A schema
name refers to an earlier JSON binding. Data and schema files are automatic
dependencies and paths must stay inside the project.

Use `@markup(format){...}` or `@markup(format, path)` for Markdown (`md`),
AsciiDoc (`adoc`) or reStructuredText (`rst`). Nift evaluates template syntax in
the source first, Markup++ converts it once, and the resulting HTML is appended
without being parsed as Nift syntax again. File sources and host-resolved
AsciiDoc/RST includes are automatic dependencies.

`@path(...)` creates project-aware links to tracked pages and local assets.

Nift has additional features including metadata, JSON data, loops, conditionals, pagination, contracts, and explicit dependencies. Use them when the project actually needs them; do not use advanced features merely because they exist.

When writing expressions inside constructs such as `@if(...)`, refer to values directly rather than wrapping them in `$[...]`. For example:

```html
@if(name == 'about'){...}
```

Use `$[...]` when resolving or rendering a value into output, for example `$[title]`. Consult the expressions and control-flow documentation when using more advanced expression syntax.

## Internal links: use `@path`

Use `@path(...)` for internal links.

This applies to:

- links between pages;
- stylesheets;
- JavaScript;
- images and other local assets where Nift should know the relationship.

For pages, link to the **tracked page name**, not its generated file.

```html
<nav>
    <a href="@path('/')">Home</a>
    <a href="@path('about')">About</a>
    <a href="@path('docs')">Docs</a>
    <a href="@path('contact')">Contact</a>
</nav>
```

Do this:

```html
<a href="@path('about')">About</a>
```

Do not do this:

```html
<a href="@path('about.html')">About</a>
```

and do not hard-code the generated output path:

```html
<a href="about.html">About</a>
```

The tracked page name is the stable project identity. Its output filename or location may change independently.

CSS and JavaScript includes should also use `@path(...)`:

```html
<link rel="stylesheet" href="@path('public/assets/style.css')">
<script src="@path('public/assets/app.js')"></script>
```

Do not calculate relative paths such as:

```html
<link rel="stylesheet" href="../../assets/style.css">
```

Using `@path` lets Nift resolve the correct output-relative path and check the project relationship during the build.

## Project configuration

`.nift/config.json` contains project-level Nift configuration.

`.nift/tracked.json` describes tracked pages and their metadata, including things such as their content, template, and output relationships.

By default, ordinary CSS, JavaScript, images, fonts and other static assets live
directly in the configured output tree (normally `public/`) and do not have
entries in `.nift/tracked.json`. Edit those files in place. This keeps Nift's
tracked graph focused on content that Nift actually renders and avoids duplicate
source/output copies for files that need no build-time transformation.

Track an asset only when Nift genuinely needs to generate it from content,
templates or build-time data. Template-less tracked entries remain available for
that advanced case; they are not the default asset workflow.

These files are part of the project and should evolve with its structure.

If you add, remove, or reorganise pages, templates, outputs, deployment settings, or other Nift-managed structure, inspect the relevant `.nift` configuration and update it where necessary.

A project can opt into VM templating persistently with `"template-engine": "vm"` (fallback for unsupported templates) or `"vm-strict"` (require admission). `legacy` remains the default. An explicit `NIFT_VM_TEMPLATES` environment setting wins over the project config for that invocation. Do not change the template engine just to work around an unsupported template, and do not assume the VM is active unless the project or invocation explicitly selects it; check `NIFT_TEMPLATE_STATS` when evidence of VM execution is required.

Choose incremental mode deliberately in `.nift/config.json`: use `modified` for a local persistent checkout, and `hash` or `hybrid` when the project may move between machines, CI jobs, agents or fresh checkouts. `hybrid` uses compact metadata fingerprints plus content-hash verification and is usually the best choice for collaborative cross-machine work. `hybrid-exp` is retained as a backwards-compatible alias for `hybrid`.

Do not treat `.nift/` as disposable generated state.

Do not invent `.nift/tracked.json` fields or assume arbitrary fields become
`$[...]` metadata. When you need tracking behaviour or metadata that is not
already demonstrated by the project, consult the tracked-files and metadata
documentation rather than guessing.

## Output directory

Do not assume the generated website always lives in `public/`.

A normal Nift project may use `public/`, but deployment targets can use a different output structure appropriate to the platform.

Inspect `.nift/config.json` before making assumptions about output paths.

Edit Nift-managed page sources rather than their generated output. Edit untracked
static assets directly in the configured output tree, unless the project
documents another tool or source directory as their owner.

## Pagination

Pagination has several related pieces across `.nift/tracked.json`, page
content, pagination templates, and generated page links. Do not infer its full
behaviour from this handover.

If working with pagination, read the dedicated documentation first:

https://nift.dev/docs/pagination.html

Preserve the project's existing pagination structure unless the task actually
requires changing it, and run `nift build` frequently while doing so.

## Other stacks and tools

Nift does not need to own the whole application.

A project may use Nift alongside tools such as Vite, React, Vue, Svelte, TypeScript, Go, Node, Python, PHP, serverless functions, or other systems.

Keep responsibilities separated:

- use Nift for build-time composition, tracked relationships, and dependencies;
- use the neighbouring tool for the job it is designed to do.

Do not replace an existing stack with Nift-specific code simply to make more of the project use Nift.

## Before finishing

Run:

```sh
nift build
nift status
```

The build should succeed and `nift status` should report the project up to date.
Spot-check generated output when changes affect paths, templates, tracked
relationships, or deployment structure.

## Documentation

Nift documentation:

https://nift.dev/docs.html

When unfamiliar with the project, prioritise:

1. Getting started — https://nift.dev/docs/getting-started.html
2. the three-primitives/template-language material;
3. paths and tracked files, especially `@path`;
4. project structure;
5. `.nift/config.json` and `.nift/tracked.json`;
6. incremental builds and CLI commands.

Then read feature documentation only when the task requires it, for example:

- JSON and control flow;
- pagination;
- contracts;
- minification;
- deployment targets;
- integration with other application stacks.

Prefer documented Nift behaviour and the existing project structure over guessing based on another website generator or framework.
## Current project handover — huggingface-docs-agent

- Status: complete engineering migration, optimisation investigation, repeated benchmarks, verification, browser checks, portability/recovery, evidence and lab report (2026-12-29).
- Pinned upstreams: Transformers `4c65d3e7`, hub-docs `1744f025`, huggingface_hub `21e0940d`, diffusers `c15a6b0e`, datasets `adb6f8cb` (all Apache-2.0); doc-builder `6ab3f886`; frozen cross-project link inventories under `upstream/external-objects-inv/`.
- Nift v4.24.0, binary SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`.
- Corpus: 1,750 documentation pages (1,633 unique English + 117 partial Diffusers translations), 1,751 HTML routes including home, 11,510 documented API symbols; 3,612 output files (384.7 MB faithful / 371.9 MB agent).
- Recommended configuration: `incremental-mode: hybrid`, `build-threads: 8`, legacy template engine (VM-strict was slower: 6.15 s vs 5.00 s full render faithful, 5.70 s vs 4.95 s agent). Hybrid survived mtime-only changes as a no-op while `modified` rebuilt all 1,751 pages.
- Key measured results: Nift 1,751-page render 5.00 s/58 MiB peak RSS; complete clean pipeline ~274 s vs 593.5 s upstream cold (~2.2x); single-guide incremental total 6.67 s; Python docstring edit 7.27 s; targeted single page 14–62 ms internal; search 34.6 MB with ~0.45 s updates; SIGINT resume 4.80 s and byte-identical; incremental vs clean byte-identical verified on the shared preparation pipeline in the faithful sibling (`../huggingface-docs/benchmarks/results/equivalence.json`).
- Verification: 100% route parity against upstream HTML for all 5 collections; 0 MDX/docstring count mismatches; 0 missing docstring anchors; 0 token leaks; 130 upstream-stale internal link occurrences and 133 upstream-stale fragment references remain and are classified in `investigation/KNOWN-DIVERGENCES.md`; Chromium browser suite passed all 8 functional areas for both variants.
- Evidence: `benchmarks/results/` (JSON), `benchmarks/raw/` (logs/raw measurements), `benchmarks/evidence/upstream/` (upstream benchmark results/logs), `benchmarks/evidence/upstream-install/` (install times/footprints/frozen requirements), `verification/results/` and `verification/screenshots/`. Infrastructure receipt: `benchmarks/results/linode-expenditure.json` ($3.74 estimated; instance 115114395 deleted).
- Known limitations: docstring conversion is the dominant full-build stage (~177 s) due per-parameter rendering; shared converter edits invalidate the entire corpus (242.5 s complete); 117 translated pages are the partial upstream translations; 130/133 upstream link/anchor issues are inherited stale links; local Python serving is a preview measurement, not production CDN evidence.


## Round Two handover — agent (2026-12-29)

- Status: complete Round Two performance/correctness campaign; Round One history above retained.
- Key optimisations: shared Markdown parser/whole-list docstring renderer and nested-list/Tip fixes in `mdconvert.py`; persistent forked `extract_daemon.py`; feature-scoped converter fingerprints; stat/hash fast no-op prepare; lazy shared nav JSON with client rendering; 8-shard gzip search indexes with fixed persisted cache state; incremental context/search/exports caches; parallel Markdown exports, pruned `llms` feeds, compact API v2 with per-page files; cached/pruned site assets; upstream `_redirects.yml` generation and translation/redirect fallbacks in `serve.py`; accessibility CSS/JS improvements.
- Frozen verification results: `verification/report.json` (routes/docstrings/links/API/search/redirects), `verification/api-report.json` (0 issues, 11,510 symbols), `verification/link-audit.json` (all 81 remaining broken-path occurrences/51 targets and 137 fragment occurrences/72 targets classified as upstream/template inherited), `verification/negative-controls.json` (5/5 injected faults caught on faithful), `verification/results/browser-report.json` (all functional checks pass both), `verification/results/axe-report.json` (0 WCAG A/AA violations on four sampled pages both).
- Frozen measurements: cold 99.5 s faithful / 98.8 s agent; no-op 0.40 s wall; guide edit 2.67 s; docstring edit 2.57 s; add/delete page 2.32/1.92 s; template 1.01 s; nav 1.57 s; shared component 62.9 s; incremental-vs-clean equivalence true on 4,663 non-asset files both; portability/recovery pass; serve benchmark 1,044/979 req/s and 421/393 MB/s; raw evidence under `benchmarks/evidence-r2/`, summary JSON under `benchmarks/results/`.
- Verification commands added: `verification/verify_api.py`, `verification/audit_links.py`, `verification/negative_controls.py`, `verification/verify.py`, `verification/browser_check.js`, `benchmarks/equivalence.py`, `benchmarks/recovery.py`.
- Known limitations carried forward: 81 upstream-stale broken link occurrences and 137 upstream/template fragment mismatches remain inherited; 117 partial Diffusers translations; single-guide edit target <2 s not reached (~2.67 s); shared converter edits remain global (~62.9 s); local Python serving is a preview metric, not production CDN evidence.
- Infrastructure: campaign instance `hug8r2` (`115151961`, G8 32 GiB, us-sea) used for all Round Two work; created 2026-12-29T07:13:29Z, deleted 2026-12-29T11:31:58Z (4.308 h), estimated $1.81 at $0.42/h; receipt in `benchmarks/results/linode-expenditure.json`. Combined with Round One ($3.74), total campaign infrastructure estimate is $5.55.

## Final verification round — Round Three (agent, 2026-12-29)

- Fresh same-host controlled matrix on `hug8r3`: upstream complete cold 3 runs median **655.921 s** (range 649.289–658.698); faithful complete cold 5 runs median **99.341 s** (99.268–99.598); agent complete cold 5 runs median **99.574 s** (99.498–99.704); speedups **6.60× / 6.59×** vs fresh upstream. Nift-only legacy medians **0.508 s** faithful / **0.5063 s** agent; complete no-change medians **0.4038 s / 0.4036 s**.
- Upstream scope includes all nine language sets (1,750 documentation HTML/Markdown pages; five collection publications, nine doc-builder invocations per combined run); Nift also emits home + search/API/llms/sitemap/redirects/nav exports. Peak upstream anon memory 11,294 MiB / RSS 10.4 GiB; Nift complete cgroup anon median 760 MiB (peak current ~1.37 GiB; process RSS ~262 MiB).
- Stage medians faithful: extraction 36.22 s, conversion 46.37 s, nav 0.275 s, contexts 2.084 s, **Nift 0.482 s (~0.49% of complete)**, search 1.360 s, exports 10.973 s. Agent: extraction 36.26 s, conversion 46.47 s, Nift 0.462 s (0.46%).
- **Render improvement attribution:** Round One Nift-only medians 4.948 s faithful / 4.899 s agent vs Round Two 0.508 s / 0.506 s (~9.7×). Context sizes unchanged (112.12→112.19 MB faithful; 111.18→111.23 MB agent), body totals unchanged (~102.27 MB), nav JSON unchanged (445,978 B), template nearly same size; restoring server-side nav injection/loop in Round Two template reproduces 4.947 s / 4.897 s and 219.08 MB / 206.35 MB HTML (vs 113.14 MB / 110.36 MB lazy). ~90%+ of gain is removing per-page nav server rendering via shared client-side nav JSON.
- **Template engine:** paired legacy vs VM-strict (`NIFT_VM_TEMPLATES=1`) 5 pairs each: faithful 0.5062→0.3554 s (-29.8%, 1.42×), agent 0.5055→0.3539 s (-30.0%, 1.43×); 5/5 pairs byte-identical (1,751 HTML), 1,751/1,751 admitted, 0 fallbacks/errors. Updated recommendation: VM-strict is now fastest for this simplified template and reasonable opt-in for full builds, but saves only ~0.15 s (~0.15%) of the complete pipeline; legacy remains default/compatibility fallback. NHM benefits much more because its large template-heavy 7.2M-page project amortizes VM compilation and spends a larger share in Nift.
- **Fresh correctness:** 1,751 HTML routes, 100% upstream route coverage (1,633 English + 1,750 docs including translations), API 0 issues / 11,510 symbols with verified generated API anchors; explicitly distinct from **81 inherited broken-path occurrences (51 unique targets)** and **137 inherited missing-fragment occurrences (51 unique path#fragment targets / 72 page+fragment pairs)**; fresh upstream HTML ID coverage 99.55/99.86/99.93/99.92/98.33%; 87/87 redirects resolve. Browser/axe/negative-control/equivalence evidence retained from Round Two; fresh verification reports in `benchmarks/evidence-r3/verification/`.
- **Output verification/hygiene:** raw cold runs: run 1 produced 4,686 files; runs 2–5 produced 4,689 because three Python `__pycache__` files created by first extraction were copied as docs assets. `scripts/build.py` now skips `__pycache__`/`.pyc`/`.pyo`; excluding those three cache files all five cold manifests are byte-identical (faithful `ccb290209d1d…`, agent `7cb18a836733…`), and post-cleanup smoke builds produced 4,686 files with identical digests and passed verification.
- **Evidence:** `benchmarks/evidence-r3/`, `benchmarks/results/r3-*.json`, scripts in `benchmarks/r3/`. Infrastructure: Round Three temporary `hug8r3` (`115170912`) deleted; see combined expenditure below in `README.md`/`ROUND3.md`.

