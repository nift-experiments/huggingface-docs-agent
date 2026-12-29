#!/usr/bin/env node
/* Browser-based functional verification for the Hugging Face Nift migrations. */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

function arg(name, def) {
  const i = process.argv.indexOf('--' + name);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : def;
}
const BASE = arg('base', 'http://127.0.0.1:18090').replace(/\/$/, '');
const OUT = arg('out', path.join(process.cwd(), 'verification', 'browser-report.json'));
const SHOTS = arg('shots', '');

(async () => {
  const EXE = arg('executable', process.env.CHROMIUM_PATH || '');
  const launchOpts = { headless: true, args: ['--no-sandbox'] };
  if (EXE) launchOpts.executablePath = EXE;
  const browser = await chromium.launch(launchOpts);
  const report = { base: BASE, checks: {}, errors: [], failed_requests: [], screenshots: [], assets: { search_gzip: 0, search_json: 0, nav_json: 0 }, started: new Date().toISOString() };
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 950 } });
  await ctx.route('**/*', route => { const u = route.request().url(); if (u.startsWith(BASE) || u.startsWith('data:') || u.startsWith('http://127.0.0.1') || u.startsWith('about:')) route.continue(); else route.abort(); });
  const page = await ctx.newPage();
  page.setDefaultTimeout(12000);
  const pageErrors = [];
  page.on('pageerror', e => pageErrors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error' && !/net::ERR_FAILED|Failed to load resource/.test(m.text())) pageErrors.push('console: ' + m.text()); });
  page.on('response', r => {
    const u = r.url();
    if (r.status() >= 400) report.failed_requests.push({ status: r.status(), url: u });
    if (r.status() === 200 && /\/search\/.*\.json\.gz(?:\?|$)/.test(u)) report.assets.search_gzip++;
    else if (r.status() === 200 && /\/search\/.*\.json(?:\?|$)/.test(u)) report.assets.search_json++;
    if (r.status() === 200 && /\/nav\/[^/]+\.json(?:\?|$)/.test(u)) report.assets.nav_json++;
  });

  async function goto(url, wait = 'domcontentloaded') {
    await page.goto(BASE + url, { waitUntil: wait });
    await page.waitForTimeout(150);
  }

  async function shot(name) {
    if (!SHOTS) return;
    fs.mkdirSync(SHOTS, { recursive: true });
    const p = path.join(SHOTS, name + '.png');
    await page.screenshot({ path: p, fullPage: false });
    report.screenshots.push(p);
  }

  // 1. Home
  try {
    await goto('/');
    const title = await page.title();
    const h1 = await page.locator('h1').first().innerText();
    const cards = await page.locator('.collection-card, .cards article').count();
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    const beforeTheme = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
    await page.locator('.theme-toggle').first().click();
    const afterTheme = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
    report.checks.home = { title, h1: h1.slice(0, 120), cards, background: bg, beforeTheme, afterTheme,
      pass: /Hugging Face/i.test(title) && cards >= 5 && bg !== 'rgba(0, 0, 0, 0)' && beforeTheme !== afterTheme };
    await shot('home');
  } catch (e) { report.errors.push('home: ' + e); report.checks.home = { pass: false }; }

  // 2. Guide page
  try {
    await goto('/docs/transformers/main/en/quicktour');
    await page.waitForFunction(() => document.querySelectorAll('#sidebar a').length > 50, { timeout: 6000 }).catch(() => {});
    const h1 = await page.locator('.prose h1').first().innerText();
    const textLen = (await page.locator('.prose').innerText()).length;
    const navLinks = await page.locator('#sidebar a').count();
    const codeBlocks = await page.locator('.code-block').count();
    const hasSearch = await page.locator('#search-input').count();
    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    report.checks.guide = { h1, textLen, navLinks, codeBlocks, hasSearch, background: bg,
      pass: /Quickstart/i.test(h1) && textLen > 2000 && navLinks > 100 && codeBlocks > 3 && hasSearch === 1 };
    await shot('guide');
  } catch (e) { report.errors.push('guide: ' + e); report.checks.guide = { pass: false }; }

  // 3. API reference page with docstrings/params
  try {
    await goto('/docs/huggingface_hub/main/en/package_reference/cache');
    const docstrings = await page.locator('.docstring').count();
    const params = await page.locator('.param-item').count();
    const sigLinks = await page.locator('.sig-param[href]').count();
    const firstAnchor = await page.locator('.doc-title[id]').first().getAttribute('id');
    report.checks.api = { docstrings, params, sigLinks, firstAnchor,
      pass: docstrings > 10 && params > 20 && sigLinks > 10 && !!firstAnchor };
    await shot('api');
  } catch (e) { report.errors.push('api: ' + e); report.checks.api = { pass: false }; }

  // 4. Search dialog and filtering
  try {
    await goto('/docs/transformers/main/en/quicktour');
    await page.locator('.search-open').first().click();
    await page.waitForSelector('#search-dialog:not([hidden])');
    await page.fill('#search-input', 'quicktour');
    await page.waitForFunction(() => document.querySelectorAll('#search-results .search-result').length > 0, { timeout: 8000 });
    const currentCount = await page.locator('#search-results .search-result').count();
    // global search: switch collection to all and uncheck scope, then search API symbol
    await page.uncheck('#search-scope-current');
    await page.selectOption('#search-collection', '');
    await page.fill('#search-input', 'try_to_load_from_cache');
    await page.waitForFunction(() => [...document.querySelectorAll('#search-results .search-result')].some(a => (a.getAttribute('href') || '').includes('huggingface_hub')), { timeout: 5000 });
    const allCount = await page.locator('#search-results .search-result').count();
    const firstHref = await page.locator('#search-results .search-result').first().getAttribute('href');
    const hrefs = await page.locator('#search-results .search-result').evaluateAll(els => els.map(e => e.getAttribute('href')));
    const hasHfHub = hrefs.some(h => (h || '').includes('huggingface_hub'));
    report.checks.search = { currentCount, allCount, firstHref, hasHfHub, pass: currentCount > 0 && allCount > 0 && hasHfHub };
  } catch (e) { report.errors.push('search: ' + e); report.checks.search = { pass: false }; }

  // 5. hfoptions tabs
  try {
    await goto('/docs/transformers/main/en/model_doc/olmoe');
    const tabs = page.locator('.hf-options .hf-tab');
    const nTabs = await tabs.count();
    await tabs.nth(1).click();
    const selected = await tabs.nth(1).getAttribute('aria-selected');
    const panels = page.locator('.hf-options .hf-option');
    const p0Hidden = await panels.nth(0).isHidden();
    const p1Visible = await panels.nth(1).isVisible();
    report.checks.tabs = { tabCount: nTabs, selected, firstHidden: p0Hidden, secondVisible: p1Visible,
      pass: nTabs >= 2 && selected === 'true' && p0Hidden && p1Visible };
  } catch (e) { report.errors.push('tabs: ' + e); report.checks.tabs = { pass: false }; }

  // 6. Math rendering via KaTeX
  try {
    await goto('/docs/transformers/main/en/cache_explanation');
    await page.waitForSelector('.katex', { timeout: 5000 }).catch(() => {});
    const katex = await page.locator('.katex').count();
    const mathEls = await page.locator('.math-inline, .math-display').count();
    report.checks.math = { mathEls, katex, pass: mathEls > 0 && katex > 0 };
  } catch (e) { report.errors.push('math: ' + e); report.checks.math = { pass: false }; }

  // 7. Markdown export and llms.txt availability
  try {
    await goto('/docs/transformers/main/en/quicktour');
    const mdHref = await page.locator('a[data-markdown-link]').first().getAttribute('href');
    const mdResp = await page.request.get(BASE + mdHref);
    const mdText = await mdResp.text();
    const llmsResp = await page.request.get(BASE + '/docs/transformers/main/en/llms.txt');
    const llmsText = await llmsResp.text();
    const apiResp = await page.request.get(BASE + '/api/index.json');
    report.checks.exports = { mdHref, mdStatus: mdResp.status(), mdHasHeading: /#\s+Quickstart/i.test(mdText),
      llmsStatus: llmsResp.status(), llmsHasEntries: /llms\.txt|\.md/.test(llmsText), apiStatus: apiResp.status(),
      pass: mdResp.status() === 200 && /#\s+Quickstart/i.test(mdText) && llmsResp.status() === 200 && apiResp.status() === 200 };
  } catch (e) { report.errors.push('exports: ' + e); report.checks.exports = { pass: false }; }

  // 7b. Redirect mapping and API v2 per-page endpoint
  try {
    const redir = await page.request.get(BASE + '/docs/hub/main/en/api-webhook', { maxRedirects: 0 });
    const apiPage = await page.request.get(BASE + '/api/huggingface_hub-en/package_reference/cache.json');
    const apiPageJson = await apiPage.json().catch(() => ({}));
    report.checks.redirects_api = { redirectStatus: redir.status(), redirectLocation: redir.headers()['location'] || '',
      apiPageStatus: apiPage.status(), apiPageSymbols: (apiPageJson.symbols || []).length,
      pass: (redir.status() === 301 || redir.status() === 302) && /webhooks/.test(redir.headers()['location'] || '') &&
            apiPage.status() === 200 && (apiPageJson.symbols || []).length > 10 };
  } catch (e) { report.errors.push('redirects_api: ' + e); report.checks.redirects_api = { pass: false }; }

  // 8. Mobile layout / sidebar toggle
  try {
    const mctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
    const mp = await mctx.newPage();
    await mp.goto(BASE + '/docs/transformers/main/en/quicktour', { waitUntil: 'load' });
    const toggle = mp.locator('.nav-toggle').first();
    const visible = await toggle.isVisible();
    await toggle.click();
    const open = await mp.locator('#sidebar').evaluate(el => el.classList.contains('open'));
    report.checks.mobile = { toggleVisible: visible, sidebarOpen: open, pass: visible && open };
    await mctx.close();
  } catch (e) { report.errors.push('mobile: ' + e); report.checks.mobile = { pass: false }; }

  report.pageErrors = pageErrors;
  report.failed_requests = report.failed_requests.filter(r => r.url.startsWith(BASE));
  report.finished = new Date().toISOString();
  report.assets_pass = report.assets.search_gzip > 0 && report.assets.nav_json > 0;
  report.pass = Object.values(report.checks).every(c => c.pass) && report.errors.length === 0 && report.failed_requests.length === 0 && report.assets_pass;
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify(report, null, 2));
  await browser.close();
  process.exit(report.pass ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
