// The Grafana links, as pure string functions over one base address.
//
// Three things a page does with the stack: open a query in *Explore* (PromQL
// over the metrics datasource, TraceQL over Tempo), open the token dashboard,
// and - as the one piece of link text that is not a URL - point a trace query
// at one task or one session. The base is never written here: it arrives as an
// argument, because the address is written once in `harness/config.py` and
// reaches the client from the server (`otelConfig()`).
//
// The Explore URL is Grafana's own model, and the JSON inside it *is* the
// contract: `parseExploreUrl` reads back exactly what `exploreUrl` wrote, so a
// task, a session or a query with `&`, `"`, `{` or a space round-trips through
// encode and decode untouched. Everything lives in one pane, because the page
// opens one query at a time.

/** The two datasources the stack provisions - `prom` for metrics, `tempo` for traces. */
export type ExploreDatasource = "prom" | "tempo";

/** One query to open in Explore. `from`/`to` are Grafana relative times. */
export interface ExploreQuery {
  datasource: ExploreDatasource;
  expr: string;
  from?: string;
  to?: string;
}

/** What `parseExploreUrl` reads back: the pane's datasource, query and range. */
export interface ParsedExplore {
  datasource: string;
  expr: string;
  from: string;
  to: string;
}

/** The default window when a caller names none - the design's `now-1h` / `now`. */
const DEFAULT_FROM = "now-1h";
const DEFAULT_TO = "now";

/** The query language each datasource speaks, as Grafana's Explore spells it. */
const QUERY_TYPES: Record<ExploreDatasource, string> = {
  prom: "promql",
  tempo: "traceql",
};

/**
 * `<base>/explore?schemaVersion=1&panes=<encoded JSON>&orgId=1`, one pane.
 *
 * The pane is keyed by a single letter (`A`), as Grafana's own Explore state
 * is; `queries` holds one query with `refId: "A"`, and the range sits beside
 * it. `panes` is `encodeURIComponent(JSON.stringify(panes))`, not a bare
 * `URLSearchParams` value, because `&` inside a TraceQL predicate must survive
 * as data.
 */
export function exploreUrl(base: string, p: ExploreQuery): string {
  const from = p.from ?? DEFAULT_FROM;
  const to = p.to ?? DEFAULT_TO;
  const pane = {
    datasource: p.datasource,
    queries: [{ refId: "A", expr: p.expr, queryType: QUERY_TYPES[p.datasource] }],
    range: { from, to },
  };
  const panes = encodeURIComponent(JSON.stringify({ A: pane }));
  const org = encodeURIComponent("1");
  const schema = encodeURIComponent("1");
  return `${base}/explore?schemaVersion=${schema}&panes=${panes}&orgId=${org}`;
}

/**
 * The inverse of `exploreUrl`: the first pane's datasource, expression and
 * range. A URL that carries no pane is a caller error, and it throws rather
 * than answering with an invented query.
 */
export function parseExploreUrl(url: string): ParsedExplore {
  const panesRaw = new URL(url).searchParams.get("panes");
  if (panesRaw === null) {
    throw new Error("explore URL carries no panes");
  }
  const panes = JSON.parse(panesRaw) as Record<string, unknown>;
  const first = Object.values(panes)[0] as
    | {
        datasource?: unknown;
        queries?: { expr?: unknown }[];
        range?: { from?: unknown; to?: unknown };
      }
    | undefined;
  const datasource = String(first?.datasource ?? "");
  const expr = String(first?.queries?.[0]?.expr ?? "");
  const from = String(first?.range?.from ?? "");
  const to = String(first?.range?.to ?? "");
  return { datasource, expr, from, to };
}

/**
 * `<base>/d/otel-tokens`, with `?var-session_id=<encoded>` only for a session
 * that is actually bound - an empty or absent id is a dashboard without a
 * filter, not a link to a filtered dashboard.
 */
export function tokensDashboardUrl(base: string, sessionId?: string): string {
  const dashboard = `${base}/d/otel-tokens`;
  if (sessionId === undefined || sessionId === "") return dashboard;
  return `${dashboard}?var-session_id=${encodeURIComponent(sessionId)}`;
}

/**
 * The predicate that finds one task's spans in Tempo. The key is escaped for
 * the TraceQL string literal so a quote or backslash cannot close it early.
 *
 * The attribute path is written **unprefixed** (`.harness.task_key`), not as
 * `span.harness.task_key`: `span.` restricts the lookup to the span scope, and
 * the harness writes this key as a resource attribute on part of its spans, so
 * the prefixed form silently matched nothing. Measured 30.11.2026 against Tempo
 * 2.10: `{ span.harness.task_key = "harness-dashboard/sb2" }` -> 0 traces,
 * `{ .harness.task_key = "harness-dashboard/sb2" }` -> 5 over the same window.
 */
export const traceQlByTask = (key: string): string => `{ .harness.task_key = "${escapeLiteral(key)}" }`;

/** The predicate that finds one session's spans in Tempo (unprefixed, as above). */
export const traceQlBySession = (id: string): string => `{ .session_id = "${escapeLiteral(id)}" }`;

/** Backslash-escape the two characters that end a TraceQL string literal. */
function escapeLiteral(value: string): string {
  return value.replace(/[\\"]/g, "\\$&");
}
