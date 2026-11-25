// `GET /api/state` - the board, with the ETag cache the legacy client kept.
//
// This is a port of `src/api.js`, and the cache is the part of it that is easy
// to get subtly wrong, so it is restated here as the contract it is:
//
//   * the tag is remembered **per query key** - `''` for the whole board,
//     `?sections=summary.cost` for a partial read. One key's tag is never sent
//     for another's request: the server's ETag is the payload's `revision`,
//     and a 304 to a different `?sections=` would hand back the wrong body.
//   * `If-None-Match` is sent only when a tag for that key is known.
//   * a **304** answers `{status: 304, etag, json: null}`: nothing was read, so
//     `json` is null and the caller keeps what it has. It is a successful
//     cache validation, not an error and not an empty board.
//   * a **non-2xx** answer is returned with its status and body and stores
//     **no tag** - not even when the response happens to carry one. An error
//     page's tag would be sent next time as "I already have the board".
//   * a 2xx **without** an ETag forgets the key's old tag: the server said this
//     answer cannot be validated, so the next request must ask for it whole.
//
// `forgetTags()` is the "reload" frame: the whole map goes, and the next read
// is unconditional.

import type { ApiAnswer } from "./contracts";

import { apiUrl, request } from "./http";

/** One `/api/state` answer. `json` is null exactly on the 304 path. */
export interface StateAnswer<T = unknown> extends ApiAnswer<T> {}

const STATE_PATH = "/api/state";

/** The tag per query key. `''` is the whole board, `'?sections=…'` a slice. */
const tags = new Map<string, string>();

export async function fetchState<T = unknown>(
  query?: string | null,
  options?: RequestInit,
): Promise<StateAnswer<T>> {
  const key = query || "";
  const headers: Record<string, string> = {};
  const known = tags.get(key);
  if (known) headers["If-None-Match"] = known;

  const response = await request(apiUrl(STATE_PATH, key), { ...options, headers });
  const etag = response.headers.get("ETag");

  if (response.status === 304) {
    // A 304 is the validation of what we hold: the tag is the server's when
    // it sent one, and our own otherwise.
    return { status: 304, etag: etag || known || null, json: null };
  }

  let json: T | null = null;
  try {
    json = (await response.json()) as T;
  } catch {
    json = null;
  }

  if (response.ok) {
    if (etag) tags.set(key, etag);
    else tags.delete(key);
  }

  return { status: response.status, etag, json };
}

/** Drops every remembered tag: the next read is unconditional. */
export function forgetTags(): void {
  tags.clear();
}

/** Whether a tag is remembered for a key - the tests' window into the map. */
export function tagFor(query?: string | null): string | null {
  return tags.get(query || "") ?? null;
}
