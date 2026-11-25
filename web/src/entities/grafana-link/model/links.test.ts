// Owner test for item 9's `entities/grafana-link`: the links, and the base
// composable.
//
// Two properties carry the behaviour. The first is a round trip: whatever
// `exploreUrl` encodes, `parseExploreUrl` must read back unchanged - for a
// PromQL expression with braces and quoted labels and for a TraceQL predicate
// with quotes, for a default window and for an explicit one. The second is that
// the base is *never* invented: `tokensDashboardUrl` binds a variable only for a
// real id, an id that holds `&`, `"` or a space survives encode and parse, and
// the composable asks `/api/otel/config` exactly once and keeps `null` on a
// rejection instead of throwing.
//
// `otelConfig` is mocked at the segment boundary (`@/shared/api`) so the test
// owns both the answer and the call count; the fake base below is the only
// address the test knows, and no real one is written anywhere.

import { beforeEach, describe, expect, it, vi } from "vitest";

const otelConfig = vi.fn();

vi.mock("@/shared/api", () => ({ otelConfig: (...args: unknown[]) => otelConfig(...args) }));

// Imported after the mock so the module sees the double.
const { exploreUrl, parseExploreUrl, tokensDashboardUrl, traceQlBySession, traceQlByTask } = await import(
  "./links"
);
const { useGrafanaBase, resetGrafanaBase } = await import("./useGrafanaBase");

const BASE = "https://grafana.example/";

/** Flush the microtask queue so a resolved/rejected promise lands in the ref. */
const settle = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

const PROMQL = 'sum by (currency) (rate(gen_ai_cost_total{subsystem="producer",currency="RUB"}[5m]))';
const TRACEQL = '{ span.harness.task_key = "dd-2-1" && name = "invoke_agent" }';

beforeEach(() => {
  otelConfig.mockReset();
  resetGrafanaBase();
});

describe("exploreUrl round trip", () => {
  it("reads a PromQL pane back unchanged", () => {
    const parsed = parseExploreUrl(exploreUrl(BASE, { datasource: "prom", expr: PROMQL }));
    expect(parsed).toEqual({ datasource: "prom", expr: PROMQL, from: "now-1h", to: "now" });
  });

  it("reads a TraceQL pane back unchanged, quotes and braces included", () => {
    const parsed = parseExploreUrl(
      exploreUrl(BASE, { datasource: "tempo", expr: TRACEQL, from: "now-6h", to: "now" }),
    );
    expect(parsed).toEqual({ datasource: "tempo", expr: TRACEQL, from: "now-6h", to: "now" });
  });

  it("puts one pane under the documented base path", () => {
    const url = exploreUrl(BASE, { datasource: "prom", expr: PROMQL });
    expect(url.startsWith(`${BASE}/explore?`)).toBe(true);
    expect(new URL(url).searchParams.get("schemaVersion")).toBe("1");
    expect(new URL(url).searchParams.get("orgId")).toBe("1");
    expect(Object.keys(JSON.parse(new URL(url).searchParams.get("panes")!))).toHaveLength(1);
  });

  it("refuses a URL with no pane rather than inventing a query", () => {
    expect(() => parseExploreUrl(`${BASE}/explore?schemaVersion=1`)).toThrow();
  });
});

describe("tokensDashboardUrl", () => {
  it("has no var-session_id without a session", () => {
    expect(tokensDashboardUrl(BASE)).toBe(`${BASE}/d/otel-tokens`);
    expect(tokensDashboardUrl(BASE, "")).toBe(`${BASE}/d/otel-tokens`);
  });

  it("binds a non-empty session id", () => {
    expect(tokensDashboardUrl(BASE, "ses_abc")).toBe(`${BASE}/d/otel-tokens?var-session_id=ses_abc`);
  });

  it("survives an id holding &, a quote and a space", () => {
    const id = 'a&b"c d';
    const bound = new URL(tokensDashboardUrl(BASE, id)).searchParams.get("var-session_id");
    expect(bound).toBe(id);
  });
});

describe("trace predicates", () => {
  it("escapes a quote so the literal cannot close early", () => {
    const query = traceQlByTask('t-"x');
    expect(query.startsWith('{ span.harness.task_key = "')).toBe(true);
    expect(query.endsWith('" }')).toBe(true);
    expect(query).not.toContain('t-"x');
    expect(traceQlBySession("ses_1")).toBe('{ span.session_id = "ses_1" }');
  });
});

describe("useGrafanaBase", () => {
  it("holds the base after otelConfig answers", async () => {
    otelConfig.mockResolvedValue({ grafanaBase: BASE });
    const base = useGrafanaBase();
    expect(base.value).toBeNull();
    await settle();
    expect(base.value).toBe(BASE);
  });

  it("stays null and does not throw when otelConfig rejects", async () => {
    otelConfig.mockRejectedValue(new Error("stack down"));
    const base = useGrafanaBase();
    await settle();
    expect(base.value).toBeNull();
  });

  it("loads the config once for all callers", async () => {
    otelConfig.mockResolvedValue({ grafanaBase: BASE });
    useGrafanaBase();
    useGrafanaBase();
    await settle();
    expect(otelConfig).toHaveBeenCalledTimes(1);
  });
});
