'use strict';

/* Where the owner's Grafana lives.
 *
 * It is NOT spelled here. `harness/config.py` declares `GRAFANA_BASE` once, and
 * `scripts/build.mjs` reads that assignment and inlines it as `__GRAFANA_BASE__`
 * - esbuild replaces the identifier below with the string literal at bundle
 * time. So there is one written address in the repository, in Python, and the
 * static page cannot drift from it.
 *
 * Built outside the bundler (a bare `node` import of this file, as the owner
 * test does), the identifier is undeclared and `typeof` keeps that from being a
 * ReferenceError; the value is then `null` and `dashboardUrl`/`tempoExploreUrl`
 * return no link rather than inventing an address. A page served without a
 * build is a page whose links are simply not formed - not a page that quietly
 * points somewhere unverified.
 *
 * Port **3300**, not Grafana's default 3000: that is the Python default, and it
 * is 3300 because 3000 on this host belongs to an unrelated `nestjs-app`.
 */

/* eslint-disable no-undef */
export const GRAFANA_BASE = typeof __GRAFANA_BASE__ === 'undefined' ? null : __GRAFANA_BASE__;
/* eslint-enable no-undef */

/* The Tempo datasource the stack provisions (`ops/grafana/provisioning/
 * datasources/datasources.yaml`). A dispatch trace is not a dashboard panel:
 * the dashboards carry no trace pane, so the trace is a Grafana *Explore*
 * query over Tempo, which is where a trace actually lives.
 */
export const TEMPO_DATASOURCE_UID = 'tempo';

/* A dashboard link with one dashboard variable bound.
 *
 * Returns `null` when there is nothing to bind (no id), so a caller renders a
 * sentence instead of a link to a dashboard it cannot address. It does not
 * invent a uid: the set of dashboards that exist is small, and a uid Grafana
 * does not serve answers 404, which reads as a broken link rather than as
 * "this panel moved". It also returns `null` when no base URL was inlined.
 */
export function dashboardUrl(uid, variable, value) {
  if (!GRAFANA_BASE || !uid || !variable) return null;
  if (value === null || value === undefined || value === '') return null;
  const params = new URLSearchParams({ [`var-${variable}`]: String(value) });
  return `${GRAFANA_BASE}/d/${encodeURIComponent(uid)}?${params.toString()}`;
}

/* A Grafana Explore URL for one TraceQL query over Tempo.
 *
 * The shape is Grafana's own Explore state: `left` is a JSON object, one
 * `queryType=traceql` query in it. The query text is the predicate from
 * `design.md`, "Ссылки, которые строит наш дашборд":
 * `{ span.harness.dispatch_id = "<id>" }`.
 */
export function tempoExploreUrl(traceQL) {
  if (!GRAFANA_BASE) return null;
  const left = { datasource: { type: 'tempo', uid: TEMPO_DATASOURCE_UID }, queries: [{ refId: 'A', queryType: 'traceql', query: traceQL }], range: { from: 'now-1h', to: 'now' } };
  const params = new URLSearchParams({ left: JSON.stringify(left), schemaVersion: '1' });
  return `${GRAFANA_BASE}/explore?${params.toString()}`;
}
