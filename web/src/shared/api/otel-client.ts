// The OTEL queries, and the one error that means "the stack is not there".
//
// The page draws numbers that live in Prometheus, reached through this
// server's proxy. Three answers are fundamentally different and the UI treats
// them differently (design D4):
//
//   * `success` with series    - draw them;
//   * `success` with no series - **empty**: the stack is up and has nothing to
//     say, which is a state with its own sentence;
//   * "cannot answer"          - **unavailable**: 502/504 from the proxy (the
//     upstream is unreachable or silent), or no connection at all. An
//     unreachable Prometheus reported as "empty" would read as "you spent
//     nothing", which is a lie about money.
//
// Only `OtelUnavailableError` exists for that third case, and every transport
// failure is raised as it. A 4xx from Prometheus itself (a bad PromQL) is the
// stack answering, so it is *not* unavailable: it comes back as the parsed
// `status: "error"` body, which the caller may or may not branch on.

import type { OtelConfig, OtelQueryResult } from "./contracts";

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

/** A 502/504 is the proxy saying the stack is down; a 4xx is Prometheus talking. */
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
