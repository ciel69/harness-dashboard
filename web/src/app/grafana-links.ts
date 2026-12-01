// The Grafana links the client's page carries, built from the one address the
// build inlined.
//
// R11.2 of otel-metrics: the base URL is written once, in `harness/config.py`,
// and reaches the client from there - the build asks Python for it and Vite's
// `define` substitutes it into `__GRAFANA_BASE__`, which this module reads
// behind a `typeof` guard. It is the legacy page's `config.js` in typed form:
// same identifier, same guard, same links, so a bundle that loses the inline
// loses these links with it (the manifest's `defines` is what records the
// substitution; the minified source is never parsed to find it).
//
// The page used to draw the agents/efficiency/logs/session screens itself. The
// stack carries the same numbers beside the spans that produced them, so what
// is left is a way in: the token dashboard with a session bound, and an Explore
// query over Tempo for one dispatch. A link that Grafana would answer 404 for
// is not emitted - a 404 reads as a broken page, not as "this panel moved".

/* The identifier Vite's `define` replaces (`web/vite.config.ts`). Outside the
 * bundler it is undeclared and `typeof` keeps that from throwing; the links are
 * then `null` and the page says Grafana is unreachable instead of inventing an
 * address. */
declare const __GRAFANA_BASE__: string | undefined;

export const grafanaBase: string | null =
  typeof __GRAFANA_BASE__ === "undefined" ? null : __GRAFANA_BASE__;

/* The Tempo datasource the stack provisions
 * (`ops/grafana/provisioning/datasources/datasources.yaml`). A dispatch trace
 * is not a dashboard panel: it is a Grafana *Explore* query over Tempo. */
export const TEMPO_DATASOURCE_UID = "tempo";

/* Dashboards that exist. Only `otel-tokens` is provisioned today; a uid
 * outside this set would be a 404 link. */
export const TOKENS_DASHBOARD = "otel-tokens";

/** A dashboard link with one variable bound, or `null` when unaddressable. */
export function dashboardUrl(dashboard: string, variable: string, value: string | null | undefined): string | null {
  if (!grafanaBase || !dashboard || !variable) return null;
  if (value === null || value === undefined || value === "") return null;
  const params = new URLSearchParams({ [`var-${variable}`]: String(value) });
  return `${grafanaBase}/d/${encodeURIComponent(dashboard)}?${params.toString()}`;
}

/** An Explore URL for one TraceQL query over Tempo, or `null` without a base. */
export function tempoExploreUrl(traceQL: string | null | undefined): string | null {
  if (!grafanaBase || !traceQL) return null;
  const left = {
    datasource: { type: "tempo", uid: TEMPO_DATASOURCE_UID },
    queries: [{ refId: "A", queryType: "traceql", query: traceQL }],
    // A dispatch is read days after it ran, so the window is the stack's
    // practical history rather than the last hour: `now-1h` opened the Explore
    // page on an empty result for every task older than an hour (measured
    // 30.11.2026 against a task closed the same morning).
    range: { from: "now-7d", to: "now" },
  };
  const params = new URLSearchParams({ left: JSON.stringify(left), schemaVersion: "1" });
  return `${grafanaBase}/explore?${params.toString()}`;
}

/** The trace link for a dispatch id, escaped inside the TraceQL literal. */
export function traceUrlForDispatch(dispatchId: string | null | undefined): string | null {
  if (!dispatchId) return null;
  return tempoExploreUrl(`{ .harness.dispatch_id = "${dispatchId.replace(/[\\"]/g, "\\$&")}" }`);
}

/** The token dashboard link with a session bound. */
export function tokensUrlForSession(sessionId: string | null | undefined): string | null {
  return dashboardUrl(TOKENS_DASHBOARD, "session_id", sessionId);
}

export interface GrafanaLink {
  readonly label: string;
  readonly href: string | null;
}

/** The links the page shows, with `null` for the ones it cannot address. */
export function grafanaLinks(sessionId: string | null | undefined, dispatchId: string | null | undefined): readonly GrafanaLink[] {
  return [
    { label: "tele.tokens", href: tokensUrlForSession(sessionId) },
    { label: "tele.trace", href: traceUrlForDispatch(dispatchId) },
  ];
}
