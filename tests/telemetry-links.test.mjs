// Owner test for the Grafana links (otel-metrics task 11). Run with
// `node tests/telemetry-links.test.mjs`; one line per check, exit 1 on the
// first failure.
//
// The page no longer draws the agents/efficiency/logs/session screens: it links
// into Grafana. Four properties matter and none is a matter of taste:
//
//   - every link opens in a new tab and cannot reach back (`rel="noopener"`);
//   - the base URL is declared once, in `harness/config.py`, and the build
//     inlines THAT value - the two are asserted equal, so they cannot drift;
//   - the port is 3300 (3000 on this host belongs to another project);
//   - no link is emitted for a dashboard that does not exist or an id that is
//     not bound, because Grafana answers 404 for both and a 404 reads as a
//     broken page.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';

/* The value `harness/config.py` declares, asked of Python itself - not a regex
 * over the source, which could agree with the source while the interpreter
 * would not. This is also the answer the build uses: Vite's `define` and the
 * manifest's `defines` both come from `scripts/grafana-base.mjs`, which runs
 * exactly this import. */
function pythonDeclared() {
  return execFileSync('py', ['-3', '-c', 'import harness.config as c; print(c.GRAFANA_BASE)'],
    { cwd: new URL('..', import.meta.url), encoding: 'utf8' }).trim();
}

/* What the build says it inlined: `defines` in the manifest it writes. It is
 * a summary, not the proof - the shipped bytes are asserted below - but a
 * manifest that forgets the key is a check that has nothing to read. */
const manifest = JSON.parse(readFileSync(new URL('../dist/build.json', import.meta.url), 'utf8'));
const recordedBase = (manifest.defines || {}).__GRAFANA_BASE__;
assert.ok(recordedBase, 'dist/build.json records no inlined GRAFANA_BASE: run npm run build');

/* `src/config.js` reads `__GRAFANA_BASE__`, which only the bundler substitutes.
 * A bare `node` import would leave it undeclared and the module would answer
 * `null` to every link question - correct for an unbuilt page, useless as a
 * test of the built one. The test therefore stands in for the bundler: it
 * declares the identifier to the manifest's value, so every check below runs
 * against the module as it ships. The checks then prove both that this value is
 * the one `harness/config.py` declares and that it is the one in `dist/app.js`. */
globalThis.__GRAFANA_BASE__ = recordedBase;

const { GRAFANA_BASE, dashboardUrl, tempoExploreUrl } = await import('../src/config.js');
const { state } = await import('../src/state.js');
const { renderTelemetry } = await import('../src/views/telemetry.js');

let checks = 0;
const check = (fn, name) => { fn(); checks += 1; console.log('ok   ' + name); };

/* What the bundle really carries, read from `dist/app.js` - the build this
 * repository now writes (Vite, `web/vite.config.ts`), not the esbuild bundle it
 * used to write. */
function bundle() {
  return readFileSync(new URL('../dist/app.js', import.meta.url), 'utf8');
}

/* The Grafana links the shipped bundle produces, found by running it.
 *
 * The bundle is an IIFE that mounts into `#app`, so the honest way to ask what
 * it carries is to give it a page and read the result: the base URL is
 * inlined, the links are assembled from it at runtime, and only an executed
 * bundle shows both halves. `jsdom` is already a dev dependency (vitest's
 * environment); a bundle built without the define mounts, but renders the
 * "unreachable" sentence instead of links, which is what makes this check fail
 * rather than pass over a missing inline. */
function shippedLinks() {
  const { JSDOM } = createRequire(import.meta.url)('jsdom');
  // The ids the panel binds, the way the page can provide them before the store
  // exists (task 12): attributes on the mount element. Without them the rows
  // say "no id" and there is nothing to link - so a bundle that lost the inline
  // and a bundle that only skipped the ids are distinguishable here.
  const dom = new JSDOM('<!doctype html><div id="app" data-session-id="ses_test" data-dispatch-id="d-test"></div>',
    { runScripts: 'dangerously' });
  // Run the bundle in the page's own realm: `window.eval` from outside would
  // evaluate in Node's, where there is no `document`. A `<script>` is how the
  // page actually loads it (`<script src="/app.js">`), so the IIFE finds the
  // globals a browser gives it and nothing else - a bundle that leaned on
  // `process` or on a bundler global would throw here exactly as it would in
  // the browser.
  const script = dom.window.document.createElement('script');
  script.textContent = bundle();
  dom.window.document.body.append(script);
  script.remove();
  const anchors = [...dom.window.document.querySelectorAll('a[href]')];
  const links = anchors.map((anchor) => ({
    href: anchor.getAttribute('href') || '',
    target: anchor.getAttribute('target'),
    rel: anchor.getAttribute('rel'),
  }));
  const text = (dom.window.document.body.textContent || '').replace(/\s+/g, ' ').trim();
  dom.window.close();
  return { links, text };
}

check(() => {
  const declared = pythonDeclared();
  assert.equal(recordedBase, declared, 'dist/build.json records a different base URL than harness/config.py declares');
  assert.equal(GRAFANA_BASE, declared, 'src/config.js resolves to a different base URL than harness/config.py declares');
}, 'the recorded define equals what harness/config.py declares');

check(() => {
  // The value is really in the shipped bytes, as the links the page renders:
  // with a session and a dispatch bound, both rows are Grafana URLs under the
  // inlined address. This runs the bundle in a page, so it proves the inline
  // reached the client and survives execution - a bundle built without it
  // renders "unreachable" and no links at all.
  const { links, text } = shippedLinks();
  assert.ok(text.includes(`Grafana: ${pythonDeclared()}`),
    'the bundle does not show the base URL it was built with: ' + text.slice(0, 200));
  assert.ok(!text.includes('unreachable'),
    'the bundle was built without the define - the client would have no Grafana links at all');
  assert.equal(links.length, 2, 'the panel renders two rows: ' + text.slice(0, 200));
  const token = links.find((link) => /\/d\/[^/]+\?var-/.test(link.href));
  const trace = links.find((link) => link.href.includes('/explore?'));
  assert.ok(token, 'the token dashboard link is missing: ' + JSON.stringify(links));
  assert.ok(trace, 'the trace link is missing: ' + JSON.stringify(links));
  assert.ok(token.href.startsWith(pythonDeclared() + '/d/'), 'the token link is not under the declared base');
  assert.ok(trace.href.startsWith(pythonDeclared() + '/explore?'), 'the trace link is not under the declared base');
  for (const link of links) {
    assert.equal(link.target, '_blank', 'a Grafana link opens a new tab: ' + link.href);
    assert.equal(link.rel, 'noopener', 'a Grafana link cannot reach back: ' + link.href);
  }
  assert.ok(!bundle().includes('__GRAFANA_BASE__'), 'the placeholder survived into dist/app.js unsubstituted');
}, 'the define reaches dist/app.js as links, and the base URL is no placeholder');

check(() => {
  // And the build that drops it is red: the guard is all a bundle carries when
  // the define is absent, so the shipped-bytes check above cannot pass over a
  // missing inline. This is the regression the move from esbuild to Vite caused
  // once already, so it is asserted rather than only measured once - the module
  // loaded outside the bundler answers `null` to every link question.
  assert.equal(typeof __GRAFANA_BASE__, 'string', 'the test stands in for the bundler with a string define');
  const guard = readFileSync(new URL('../src/config.js', import.meta.url), 'utf8');
  assert.match(guard, /typeof __GRAFANA_BASE__ === 'undefined' \? null : __GRAFANA_BASE__/,
    'src/config.js takes the value from the define behind a typeof guard');
}, 'the client reads the define through a typeof guard, null without a bundler');

check(() => {
  assert.equal(GRAFANA_BASE, pythonDeclared(), 'the module agrees with harness/config.py');
  assert.ok(!GRAFANA_BASE.endsWith(':3000'), 'not the default Grafana port');
}, 'the base follows harness/config.py and is not 3000 (another project owns it)');

check(() => {
  const url = dashboardUrl('otel-tokens', 'session_id', 'ses_abc');
  assert.equal(url, pythonDeclared() + '/d/otel-tokens?var-session_id=ses_abc');
}, 'the token link binds the session to the token dashboard');

check(() => {
  // No id, no link: a link to an unbound dashboard shows every session.
  assert.equal(dashboardUrl('otel-tokens', 'session_id', null), null);
  assert.equal(dashboardUrl('otel-tokens', 'session_id', ''), null);
  assert.equal(dashboardUrl('otel-tokens', 'session_id', undefined), null);
}, 'no id means no link');

check(() => {
  assert.equal(dashboardUrl('', 'session_id', 'ses_abc'), null);
  assert.equal(dashboardUrl('otel-tokens', '', 'ses_abc'), null);
}, 'a missing uid or variable means no link');

check(() => {
  const url = tempoExploreUrl('{ span.harness.dispatch_id = "d-1" }');
  assert.ok(url.startsWith(pythonDeclared() + '/explore?'), 'Explore, not a dashboard');
  const left = JSON.parse(new URL(url).searchParams.get('left'));
  assert.equal(left.datasource.uid, 'tempo', 'scoped to the provisioned Tempo datasource');
  assert.equal(left.queries[0].queryType, 'traceql');
  assert.ok(left.queries[0].query.includes('span.harness.dispatch_id'), 'carries the predicate');
  assert.ok(left.queries[0].query.includes('d-1'), 'carries the dispatch id');
}, 'the trace link is an Explore query over Tempo');

check(() => {
  // The one place rule: no client file carries its own address, and the address
  // is written in exactly one file in the repository (`harness/config.py`).
  const files = ['src/config.js', 'src/views/telemetry.js', 'src/main.js', 'src/state.js', 'index.html'];
  for (const file of files) {
    const text = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
    assert.ok(!/127\.0\.0\.1:\d+/.test(text), file + ' spells a host:port itself');
  }
  const configPy = readFileSync(new URL('../harness/config.py', import.meta.url), 'utf8');
  const spelled = configPy.match(/127\.0\.0\.1:\d+/g) || [];
  assert.equal(spelled.length, 1, 'harness/config.py spells the address ' + spelled.length + ' times');
}, 'the base URL is written only in harness/config.py');

check(() => {
  // Every link the page emits opens in a new tab, with no opener handle.
  const view = readFileSync(new URL('../src/views/telemetry.js', import.meta.url), 'utf8');
  assert.ok(view.includes('target="_blank"'), 'links open a new tab');
  assert.ok(view.includes('rel="noopener"'), 'links cannot reach back');
}, 'links open in a new tab with rel=noopener');

check(() => {
  // A dispatch id goes inside a TraceQL string literal. A quote or a backslash
  // in it must be escaped, or the literal ends early and the link is a syntax
  // error instead of a search.
  const hosts = {};
  const fake = () => ({ innerHTML: '', textContent: '', hidden: false });
  globalThis.document = {
    readyState: 'loading',
    addEventListener: () => {},
    getElementById: (id) => (hosts[id] = hosts[id] || fake()),
    querySelectorAll: () => [],
    querySelector: () => null,
    activeElement: null,
  };
  state.sessionId = null;
  for (const id of ['d-1', 'd-"x', 'd-\\y']) {
    state.dispatchId = id;
    renderTelemetry();
    const match = hosts['telemetry-body'].innerHTML.match(/href="([^"]*explore[^"]*)"/);
    assert.ok(match, 'a dispatch id produces a link');
    const url = match[1].replace(/&amp;/g, '&');
    const query = JSON.parse(new URL(url).searchParams.get('left')).queries[0].query;
    assert.ok(query.startsWith('{ span.harness.dispatch_id = "') && query.endsWith('" }'),
      `id ${JSON.stringify(id)} breaks the TraceQL literal: ${query}`);
    // The id as it appears inside the literal is escaped, not raw.
    if (id !== 'd-1') assert.ok(query.includes('\\'), `id ${JSON.stringify(id)} was not escaped`);
  }
  state.dispatchId = null;
}, 'a quote or backslash in a dispatch id is escaped in the TraceQL literal');


console.log(`\n${checks} checks passed`);
