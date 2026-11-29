// Owner test for `otel-client.ts`: the one classification the console makes
// about an HTTP status.
//
// The proxy forwards the upstream's status verbatim
// (`harness/app/handlers/otel.py`), so the status alone has to say who is
// speaking:
//
//   * a **4xx** is the query - the proxy's validation or Prometheus's own parse
//     error - and it comes back as a `refused` value with the producer's exact
//     words, because that text is where the mistake is;
//   * a **5xx** is the stack - the proxy's 502/504, or a producer's own
//     500/503/501 - and it is `OtelUnavailableError`, never a refusal. The
//     regression this file pins: a 503 once arrived as «запрос отклонён», which
//     told the reader their expression was wrong while the stack was down.
//
// `fetch` is the only double: the client's own status branch is the thing under
// test, so the transport is stubbed at the one function that calls it.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { isOtelUnavailable, OtelUnavailableError, otelQueryOutcome } from "./otel-client";

/** One answer from the proxy: a status and the body it carried. */
function answers(status: number, body: unknown): void {
  vi.mocked(fetch).mockResolvedValue({
    status,
    ok: status >= 200 && status <= 299,
    json: async () => body,
  } as unknown as Response);
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("otelQueryOutcome: the status decides who is speaking", () => {
  it("negative: a producer's 503 is unavailable, never a refusal", async () => {
    answers(503, { status: "error", errorType: "unavailable", error: "upstream is restarting" });

    const failure: unknown = await otelQueryOutcome("up").catch((error: unknown) => error);

    expect(isOtelUnavailable(failure)).toBe(true);
    const unavailable = failure as OtelUnavailableError;
    expect(unavailable.status).toBe(503);
    // The upstream's own words travel with the error: the panel's notice and the
    // log then say the same thing.
    expect(unavailable.message).toContain("upstream is restarting");
  });

  it("a 400 is still a refusal, with the producer's own words", async () => {
    // Prometheus's own refusal: the parser's sentence is the whole value of the
    // state, so it is passed through trimmed and unwrapped, never rewritten.
    answers(400, {
      status: "error",
      errorType: "bad_data",
      error: " parse error at char 5: unexpected end of input ",
    });

    const outcome = await otelQueryOutcome("sum by");

    expect(outcome.kind).toBe("refused");
    if (outcome.kind !== "refused") throw new Error("unreachable");
    expect(outcome.refusal).toEqual({
      status: 400,
      message: "parse error at char 5: unexpected end of input",
    });

    // The proxy's own validation carries the same class, in its own shape.
    answers(400, { error: "query must not be empty", kind: "otel" });
    const proxy = await otelQueryOutcome("");
    if (proxy.kind !== "refused") throw new Error("expected a refusal");
    expect(proxy.refusal).toEqual({ status: 400, message: "query must not be empty" });
  });

  it("a 200 with a series is an answer, not a refusal", async () => {
    answers(200, {
      status: "success",
      data: { resultType: "vector", result: [{ metric: { agent: "build" }, value: [1, "2"] }] },
    });

    const outcome = await otelQueryOutcome("up");

    expect(outcome.kind).toBe("answer");
    if (outcome.kind !== "answer") throw new Error("unreachable");
    expect(outcome.result.data?.result).toHaveLength(1);
  });
});
