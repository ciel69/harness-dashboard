'use strict';

/* Where the owner's Grafana lives, and the one place it is spelled.
 *
 * The dashboard is a static page: `scripts/build.mjs` inlines `GRAFANA_BASE`
 * into `dist/app.js`, so the constant reaches the browser without a server hop
 * and without a second literal anywhere in `src/`. `harness/config.py` holds the
 * Python-side file names; a Python constant cannot reach a static page, so the
 * base URL lives on the client side only.
 *
 * Port **3300**, not Grafana's default 3000: 3000 on this machine belongs to an
 * unrelated `nestjs-app` project, so the stack was moved to 3300
 * (`ops/otel/compose.yaml`, Grafana service). A link to 3000 would reach a
 * different program, which is why the port is written here once and nowhere else.
 */

export const GRAFANA_BASE = 'http://127.0.0.1:3300';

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
 * "this panel moved".
 */
export function dashboardUrl(uid, variable, value) {
  if (!uid || !variable) return null;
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
  const left = { datasource: { type: 'tempo', uid: TEMPO_DATASOURCE_UID }, queries: [{ refId: 'A', queryType: 'traceql', query: traceQL }], range: { from: 'now-1h', to: 'now' } };
  const params = new URLSearchParams({ left: JSON.stringify(left), schemaVersion: '1' });
  return `${GRAFANA_BASE}/explore?${params.toString()}`;
}
