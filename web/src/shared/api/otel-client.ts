// The OTEL queries, and the one error that means "the stack is not there".
//
// The page draws numbers that live in Prometheus, reached through this
// server's proxy. Three answers are fundamentally different and the UI treats
// them differently (design D4):
//
//   * `success` with series    - draw them;
//   * `success` with no series - **empty**: the stack is up and has nothing to
//     say, which is a state with its own sentence;
//   * "cannot answer"          - **unavailable**: **any 5xx** - 502/504 from the
//     proxy (the upstream is unreachable or silent) and a producer's own 500,
//     503 or 501, which this proxy passes through verbatim - or no connection
//     at all. An unreachable Prometheus reported as "empty" would read as "you
//     spent nothing", which is a lie about money, and reported as "your query
//     is wrong" it is a lie about the reader.
//
// Only `OtelUnavailableError` exists for that third case, and every transport
// failure is raised as it. A **4xx** is the only class that is about the query:
// a bad PromQL from Prometheus itself, or the proxy's own validation, comes
// back as the parsed `status: "error"` body, which the caller may or may not
// branch on.

import type { OtelConfig, OtelQueryOutcome, OtelQueryResult } from "./contracts";

import { apiUrl, query, readJson, request } from "./http";

const QUERY_PATH = "/api/otel/query";
const RANGE_PATH = "/api/otel/query_range";
const CONFIG_PATH = "/api/otel/config";

/** The statuses the proxy uses for "the upstream is not answering". */
export const UNAVAILABLE_STATUSES = [502, 504] as const;

/** "The metric stack cannot answer" - never the same thing as "no data". */
export class OtelUnavailableError extends Error {
  /** The proxy's status, or 0 for a network failure with no answer at all. */
  readonly status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "OtelUnavailableError";
    this.status = status;
  }
}

/** True for any error the range views should read as `unavailable`. */
export function isOtelUnavailable(error: unknown): error is OtelUnavailableError {
  return error instanceof OtelUnavailableError;
}

/**
 * A 502/504 is the proxy saying the stack is down; a 4xx is Prometheus talking.
 *
 * These two statuses are the proxy's own statement and are handled for every
 * caller. The rest of the 5xx class is the producer's, verbatim: the console
 * reads it as the same "the stack cannot answer" in `otelQueryOutcome`, which
 * is where a typed query needs the distinction.
 */
function assertAnswered(status: number, path: string): void {
  if ((UNAVAILABLE_STATUSES as readonly number[]).includes(status)) {
    throw new OtelUnavailableError(`${path} answered ${status}: the metric stack is unavailable`, status);
  }
}

/**
 * One request to the proxy. Every transport-level failure - no network, a
 * thrown `fetch`, an aborted read - becomes `OtelUnavailableError`; anything
 * that carried a status is handed back to the caller to interpret.
 */
async function ask(path: string): Promise<{ status: number; body: OtelQueryResult }> {
  let response: Response;
  try {
    response = await request(path);
  } catch (error) {
    throw new OtelUnavailableError(`cannot reach ${path}: ${(error as Error)?.message ?? String(error)}`, 0);
  }
  assertAnswered(response.status, path);
  let body: unknown;
  try {
    body = await readJson(response);
  } catch (error) {
    throw new OtelUnavailableError(`cannot read ${path}: ${(error as Error)?.message ?? String(error)}`, response.status);
  }
  return { status: response.status, body: (body ?? {}) as OtelQueryResult };
}

function withParams(path: string, params: Record<string, string | number | null | undefined>): string {
  const tail = query(params);
  return apiUrl(path, tail);
}

/**
 * `GET /api/otel/query` - one instant answer. `time` is seconds since the
 * epoch, as Prometheus counts them; omitted, the stack uses its own now.
 */
export async function otelQuery(expr: string, time?: number): Promise<OtelQueryResult> {
  const { body } = await ask(withParams(QUERY_PATH, { query: expr, time }));
  return body;
}

/** `GET /api/otel/query_range` - a matrix over `[start, end]` at `step` seconds. */
export async function otelQueryRange(
  expr: string,
  range: { start: number; end: number; step: number },
): Promise<OtelQueryResult> {
  const { body } = await ask(
    withParams(RANGE_PATH, { query: expr, start: range.start, end: range.end, step: range.step }),
  );
  return body;
}

/**
 * One console query: an instant answer by default, a range one when a window is
 * given.
 *
 * The two functions above return the body alone, which is right for a view that
 * draws curated queries: their `empty` and their `unavailable` are the only two
 * readings, and a refused query is a bug in a builder, not a state. The console
 * is the opposite case - a human types the expression, so a refusal is a normal
 * outcome and its *sentence* is the most valuable thing on the screen. This
 * keeps it: the proxy's validation message or Prometheus's own parse error comes
 * back as a value instead of disappearing into a body nobody reads.
 *
 * 502/504 and a dead transport stay `OtelUnavailableError`: "the stack is not
 * there" is a different sentence from "your query is wrong", and only the first
 * one is about the stack. **So is any other 5xx.** The proxy forwards the
 * upstream's status verbatim (`harness/app/handlers/otel.py`), so a Prometheus
 * 500/503/501 reaches this function looking like an answer with a refused
 * shape; it is still the stack failing, so it is raised, never parsed into a
 * refusal.
 */
export async function otelQueryOutcome(
  expr: string,
  range?: { start: number; end: number; step: number },
): Promise<OtelQueryOutcome> {
  const path =
    range === undefined
      ? withParams(QUERY_PATH, { query: expr })
      : withParams(RANGE_PATH, {
          query: expr,
          start: range.start,
          end: range.end,
          step: range.step,
        });
  const { status, body } = await ask(path);
  // The status, not the body, decides who is speaking. 5xx is the stack: the
  // proxy's own 502/504 (already raised by `ask`), and the producer's verbatim
  // 500/503/501 - the second is easy to mistake for a refusal because it
  // carries an `error` text, and that mistake tells a reader their query is
  // wrong when nothing about it was.
  if (status >= 500) {
    const detail = typeof body.error === "string" ? body.error.trim() : "";
    throw new OtelUnavailableError(
      detail === "" ? `${path} answered ${status}` : `${path} answered ${status}: ${detail}`,
      status,
    );
  }
  // A 4xx status and a `status: "error"` body are the same statement - the
  // query was refused - and `error` is the producer's own words in both shapes.
  if (status >= 200 && status <= 299 && body.status !== "error") {
    return { kind: "answer", result: body };
  }
  return {
    kind: "refused",
    refusal: { status, message: typeof body.error === "string" ? body.error.trim() : "" },
  };
}

/**
 * `GET /api/otel/config` - the dashboard's address. A stack that cannot answer
 * is reported the same way as everywhere else: `OtelUnavailableError`, never a
 * made-up base.
 */
export async function otelConfig(): Promise<OtelConfig> {
  const path = CONFIG_PATH;
  let response: Response;
  try {
    response = await request(path);
  } catch (error) {
    throw new OtelUnavailableError(`cannot reach ${path}: ${(error as Error)?.message ?? String(error)}`, 0);
  }
  assertAnswered(response.status, path);
  if (!response.ok) {
    throw new OtelUnavailableError(`${path} answered ${response.status}`, response.status);
  }
  const body = (await readJson(response)) as Partial<OtelConfig> | null;
  const base = body?.grafanaBase;
  if (typeof base !== "string" || base === "") {
    throw new OtelUnavailableError(`${path} carries no grafanaBase`, response.status);
  }
  return { grafanaBase: base };
}
