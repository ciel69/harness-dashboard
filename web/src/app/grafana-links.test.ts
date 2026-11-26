// Owner test for the Grafana links on the Vue side: the typed twin of the
// legacy page's `config.js` that the shipped bundle carries.
//
// The property under test is one sentence from R11.2 of otel-metrics - the base
// URL is written once, in `harness/config.py`, and reaches the client from
// there - and the parts of it a unit test can hold are the guard and the link
// shapes: without a base every link is `null` (not an invented address), with
// one every link is under it, an unbound dashboard is never linked, and an id
// that would break the TraceQL literal is escaped rather than interpolated raw.
//
// That the value the build substitutes is the one `harness/config.py` declares
// is `tests/test_build_vue.py`'s job: it builds once and asserts the manifest's
// `defines.__GRAFANA_BASE__`. The shipped page does not read that define - it
// asks `GET /api/otel/config` for the base (`useGrafanaBase`, requirement 6.5) -
// so this module is not on the page's path: the checks below own the guard and
// the URL shapes, and the manifest's `defines` is where the build records what
// it substituted.

import { afterEach, describe, expect, it, vi } from "vitest";

const BASE = "http://127.0.0.1:3300";

/** Load the module with `__GRAFANA_BASE__` bound the way the bundler binds it. */
async function load(inlined: string | undefined) {
  vi.resetModules();
  const scope = globalThis as { __GRAFANA_BASE__?: string };
  if (inlined === undefined) delete scope.__GRAFANA_BASE__;
  else scope.__GRAFANA_BASE__ = inlined;
  return import("@/app/grafana-links");
}

afterEach(() => {
  delete (globalThis as { __GRAFANA_BASE__?: string }).__GRAFANA_BASE__;
});

describe("grafana-links", () => {
  it("takes the base from the define the bundler substitutes", async () => {
    const links = await load(BASE);
    expect(links.grafanaBase).toBe(BASE);
  });

  it("answers null to every link question outside the bundler", async () => {
    const links = await load(undefined);
    expect(links.grafanaBase).toBeNull();
    expect(links.tokensUrlForSession("ses_abc")).toBeNull();
    expect(links.traceUrlForDispatch("d-1")).toBeNull();
    expect(links.grafanaLinks("ses_abc", "d-1").every((row) => row.href === null)).toBe(true);
  });

  it("binds the session to the token dashboard under the inlined base", async () => {
    const links = await load(BASE);
    expect(links.tokensUrlForSession("ses_abc"))
      .toBe(`${BASE}/d/otel-tokens?var-session_id=ses_abc`);
  });

  it("emits no token link without a session id", async () => {
    const links = await load(BASE);
    for (const empty of [null, undefined, ""]) {
      expect(links.tokensUrlForSession(empty)).toBeNull();
    }
  });

  it("builds the trace link as an Explore query over Tempo", async () => {
    const links = await load(BASE);
    const url = links.traceUrlForDispatch("d-1");
    expect(url).toBeTruthy();
    expect(url!.startsWith(`${BASE}/explore?`)).toBe(true);
    const left = JSON.parse(new URL(url!).searchParams.get("left")!);
    expect(left.datasource.uid).toBe("tempo");
    expect(left.queries[0].queryType).toBe("traceql");
    expect(left.queries[0].query).toContain("d-1");
  });

  it("escapes a quote or backslash in a dispatch id inside the TraceQL literal", async () => {
    const links = await load(BASE);
    for (const id of ["d-\"x", "d-\\y"]) {
      const url = links.traceUrlForDispatch(id);
      expect(url).toBeTruthy();
      const query = JSON.parse(new URL(url!).searchParams.get("left")!).queries[0].query;
      // The literal must still open and close with a quote of its own.
      expect(query.startsWith('{ span.harness.dispatch_id = "')).toBe(true);
      expect(query.endsWith('" }')).toBe(true);
      // And the raw id must not appear inside it - it was escaped.
      expect(query).not.toContain(id);
    }
  });

  it("lists both rows with their link or their absence", async () => {
    const links = await load(BASE);
    const withIds = links.grafanaLinks("ses_abc", "d-1");
    expect(withIds.map((row) => row.label)).toEqual(["tele.tokens", "tele.trace"]);
    expect(withIds.every((row) => row.href !== null)).toBe(true);
    const without = links.grafanaLinks(null, null);
    expect(without.every((row) => row.href === null)).toBe(true);
  });
});
