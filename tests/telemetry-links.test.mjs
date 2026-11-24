// Owner test for the Grafana links (otel-metrics task 11). Run with
// `node tests/telemetry-links.test.mjs`; one line per check, exit 1 on the
// first failure.
//
// The page no longer draws the agents/efficiency/logs/session screens: it links
// into Grafana. Three properties matter and none is a matter of taste:
//
//   - every link opens in a new tab and cannot reach back (`rel="noopener"`);
//   - the base URL is spelled once, in `src/config.js`, and is 3300 (3000 on this
//     machine belongs to another project);
//   - no link is emitted for a dashboard that does not exist or an id that is
//     not bound, because Grafana answers 404 for both and a 404 reads as a
//     broken page.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const { GRAFANA_BASE, dashboardUrl, tempoExploreUrl } = await import('../src/config.js');

let checks = 0;
const check = (fn, name) => { fn(); checks += 1; console.log('ok   ' + name); };

check(() => assert.equal(GRAFANA_BASE, 'http://127.0.0.1:3300'), 'the base is 127.0.0.1:3300');

check(() => {
  assert.ok(!GRAFANA_BASE.endsWith(':3000'), 'not the default Grafana port');
}, 'the base is not 3000 (another project owns it)');

check(() => {
  const url = dashboardUrl('otel-tokens', 'session_id', 'ses_abc');
  assert.equal(url, 'http://127.0.0.1:3300/d/otel-tokens?var-session_id=ses_abc');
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
  assert.ok(url.startsWith('http://127.0.0.1:3300/explore?'), 'Explore, not a dashboard');
  const left = JSON.parse(new URL(url).searchParams.get('left'));
  assert.equal(left.datasource.uid, 'tempo', 'scoped to the provisioned Tempo datasource');
  assert.equal(left.queries[0].queryType, 'traceql');
  assert.ok(left.queries[0].query.includes('span.harness.dispatch_id'), 'carries the predicate');
  assert.ok(left.queries[0].query.includes('d-1'), 'carries the dispatch id');
}, 'the trace link is an Explore query over Tempo');

check(() => {
  // The one place rule: no other module spells the base URL.
  const files = ['src/views/telemetry.js', 'src/main.js', 'src/state.js', 'index.html'];
  for (const file of files) {
    const text = readFileSync(new URL('../' + file, import.meta.url), 'utf8');
    assert.ok(!/127\.0\.0\.1:\d+/.test(text), file + ' spells a host:port itself');
  }
}, 'the base URL is spelled in src/config.js alone');

check(() => {
  // Every link the page emits opens in a new tab, with no opener handle.
  const view = readFileSync(new URL('../src/views/telemetry.js', import.meta.url), 'utf8');
  assert.ok(view.includes('target="_blank"'), 'links open a new tab');
  assert.ok(view.includes('rel="noopener"'), 'links cannot reach back');
}, 'links open in a new tab with rel=noopener');

console.log(`\n${checks} checks passed`);
