// The one spelling of a request to this server.
//
// `shared/api` is the only segment allowed to reach the network
// (`scripts/check-fsd.mjs`, FETCH-HOME): a page or a widget asks a client in
// this folder, and the client asks here. Two things live in this file and
// nothing else does:
//
//   * `apiUrl` - a path plus an optional query, joined the one way
//     `/api/state?sections=...` and `/api/otel/query?query=...` are spelled, so
//     a caller that already carries its `?` does not end up with two;
//   * `RequestFailed` - a non-2xx answer turned into a throw, for the callers
//     that treat "not ok" as a fault rather than a value.
//
// `fetch` is called here exactly once, through `request()`. A client that
// needs ETag semantics (`state-client.ts`) or a documented status pair
// (`otel-client.ts`) still goes through it: the transport is one function, so
// "where does a request leave this app" has one answer.

/** A path and a query that may or may not already carry its `?`. */
export function apiUrl(path: string, query?: string | null): string {
  if (!query) return path;
  const tail = query.startsWith("?") ? query.slice(1) : query;
  if (tail === "") return path;
  return `${path}?${tail}`;
}

/** `URLSearchParams` with empty values dropped: an absent parameter is absent. */
export function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  return search.toString();
}

/** A non-2xx answer, carrying the status and whatever body came with it. */
export class RequestFailed extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown, message: string) {
    super(message);
    this.name = "RequestFailed";
    this.status = status;
    this.body = body;
  }
}

/**
 * The transport. One `fetch`, `cache: 'no-store'` by default because every
 * answer here is a board that moves: a cached `/api/state` would freeze the
 * tab, and a cached Prometheus answer would keep drawing yesterday.
 */
export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  return fetch(path, { cache: "no-store", ...init });
}

/** Parses a response body, tolerating an empty one (`{}` then, never a throw). */
export async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return {};
  }
}

/**
 * `request` + "the body of an ok answer", or `RequestFailed` with the status
 * and the parsed body. Used where the status is not part of the contract the
 * caller reads (a 403 from `POST /api/eval-run` is an error to show, not a
 * branch to take).
 */
export async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await request(path, init);
  const body = await readJson(response);
  if (!response.ok) {
    const detail = body && typeof body === "object" && "error" in body ? String((body as { error: unknown }).error) : "";
    throw new RequestFailed(response.status, body, detail || `${path} answered ${response.status}`);
  }
  return body as T;
}
