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

/* `src/config.js` reads `__GRAFANA_BASE__`, which only the build substitutes.
 * A bare `node` import would leave it undeclared and the module would answer
 * `null` to every link question - correct for an unbuilt page, useless as a
 * test of the built one. The test therefore stands in for esbuild: it declares
 * the identifier to the same value the build inlined, so every check below runs
 * against the module as it ships. The first real check then proves that value
 * is the one `harness/config.py` declares. */
const manifest = JSON.parse(readFileSync(new URL('../dist/build.json', import.meta.url), 'utf8'));
const inlinedBase = (manifest.defines || {}).__GRAFANA_BASE__;
assert.ok(inlinedBase, 'dist/build.json records no inlined GRAFANA_BASE: run npm run build');
globalThis.__GRAFANA_BASE__ = inlinedBase;

const { GRAFANA_BASE, dashboardUrl, tempoExploreUrl } = await import('../src/config.js');
const { state } = await import('../src/state.js');
const { renderTelemetry } = await import('../src/views/telemetry.js');

let checks = 0;
const check = (fn, name) => { fn(); checks += 1; console.log('ok   ' + name); };

/* The value `harness/config.py` declares, asked of Python itself - not a regex
 * over the source, which could agree with the source while the interpreter
 * would not. */
function pythonDeclared() {
  return execFileSync('py', ['-3', '-c', 'import harness.config as c; print(c.GRAFANA_BASE)'],
    { cwd: new URL('..', import.meta.url), encoding: 'utf8' }).trim();
}

/* What the build actually shipped: recorded in the manifest it writes. */
function inlinedValue() {
  return (JSON.parse(readFileSync(new URL('../dist/build.json', import.meta.url), 'utf8')).defines || {}).__GRAFANA_BASE__;
}

check(() => {
  const declared = pythonDeclared();
  assert.equal(inlinedValue(), declared, 'the bundle inlines a different base URL than harness/config.py declares');
  assert.equal(GRAFANA_BASE, declared, 'src/config.js resolves to a different base URL than harness/config.py declares');
}, 'the inlined bundle value equals what harness/config.py declares');

check(() => {
  // And the value is really in the shipped bytes, not only in the manifest.
  const bundle = readFileSync(new URL('../dist/app.js', import.meta.url), 'utf8');
  assert.ok(bundle.includes(pythonDeclared()), 'the declared base URL is absent from dist/app.js');
  assert.ok(!bundle.includes('__GRAFANA_BASE__'), 'the placeholder survived into the bundle unsubstituted');
}, 'the placeholder is substituted in dist/app.js');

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
