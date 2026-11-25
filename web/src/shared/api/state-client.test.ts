// Owner test for item 5's `state-client.ts`: the ETag cache, per query key.
//
// The behaviours are the legacy client's, and each one has a negative case:
// a 304 is a validation of what we hold (`{status: 304, json: null}`); the tag
// is remembered **per key** and never sent for another key; a non-2xx answer
// stores no tag; a 2xx without a tag forgets the old one; `forgetTags()` makes
// the next read unconditional.
//
// `fetch` is a double here, because the client is exactly the layer between
// `fetch` and the caller and mocking at that seam is what makes the request
// headers assertable. The URL the client asks for is asserted too: the legacy
// client appended the query to `/api/state` itself.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchState, forgetTags, tagFor } from "./state-client";

/** One canned answer for the `fetch` double. */
interface Canned {
  status: number;
  etag?: string | null;
  body?: unknown;
}

/** The requests the double was given, in order. */
const calls: { url: string; headers: Record<string, string> }[] = [];

/** Installs a `fetch` that answers from `queue`, one entry per call. */
function serve(...queue: Canned[]): void {
  let index = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), headers: { ...((init?.headers ?? {}) as Record<string, string>) } });
      const answer = queue[index++] ?? { status: 500 };
      const headers = new Headers();
      if (answer.etag) headers.set("ETag", answer.etag);
      const text = answer.body === undefined ? "" : JSON.stringify(answer.body);
      return new Response(answer.status === 304 ? null : text, { status: answer.status, headers });
    }),
  );
}

beforeEach(() => {
  calls.length = 0;
  forgetTags();
});

afterEach(() => {
  vi.unstubAllGlobals();
  forgetTags();
});

describe("fetchState: the board and its tag", () => {
  it("stores a 2xx answer's tag and sends it back as If-None-Match", async () => {
    serve({ status: 200, etag: 'W/"7"', body: { revision: 7 } }, { status: 200, etag: 'W/"7"', body: { revision: 7 } });

    const first = await fetchState();
    expect(first).toEqual({ status: 200, etag: 'W/"7"', json: { revision: 7 } });
    expect(calls[0].headers["If-None-Match"]).toBeUndefined();

    await fetchState("", undefined);
    expect(calls[1].headers["If-None-Match"]).toBe('W/"7"');
    // The URL is the one path the server routes.
    expect(calls[1].url).toBe("/api/state");
  });

  it("answers a 304 with {status: 304, json: null} - nothing was read", async () => {
    serve({ status: 200, etag: 'W/"7"', body: {} }, { status: 304, etag: 'W/"7"' });

    await fetchState();
    const second = await fetchState();

    expect(second.status).toBe(304);
    expect(second.json).toBeNull();
    expect(second.etag).toBe('W/"7"');
  });

  it("keeps the tags of two query keys apart", async () => {
    serve(
      { status: 200, etag: 'W/"100"', body: { revision: 100 } },
      { status: 200, etag: 'W/"100-cost"', body: { revision: 100, summary: {} } },
      { status: 304, etag: 'W/"100"' },
      { status: 304, etag: 'W/"100-cost"' },
    );

    await fetchState();
    await fetchState("?sections=summary.cost");
    expect(calls[0].url).toBe("/api/state");
    expect(calls[1].url).toBe("/api/state?sections=summary.cost");

    // Each key validates against its own tag - a whole-board tag sent for a
    // section read would be answered 304 with the wrong body.
    await fetchState();
    await fetchState("?sections=summary.cost");
    expect(calls[2].headers["If-None-Match"]).toBe('W/"100"');
    expect(calls[3].headers["If-None-Match"]).toBe('W/"100-cost"');
    expect(tagFor()).toBe('W/"100"');
    expect(tagFor("?sections=summary.cost")).toBe('W/"100-cost"');
  });
});

describe("fetchState: what must not be remembered", () => {
  it("stores no tag for a non-2xx answer, even one that carries a tag", async () => {
    serve({ status: 500, etag: 'W/"500-error"', body: { error: "boom" } }, { status: 200, etag: 'W/"1"', body: {} });

    const failed = await fetchState();
    expect(failed.status).toBe(500);
    expect(tagFor()).toBeNull();

    await fetchState();
    expect(calls[1].headers["If-None-Match"]).toBeUndefined();
  });

  it("a 4xx keeps the previous tag rather than replacing it with the error's", async () => {
    serve(
      { status: 200, etag: 'W/"7"', body: {} },
      { status: 400, etag: 'W/"bad"', body: { error: "bad sections" } },
      { status: 200, etag: 'W/"7"', body: {} },
    );

    await fetchState();
    await fetchState();
    expect(tagFor()).toBe('W/"7"');

    await fetchState();
    expect(calls[2].headers["If-None-Match"]).toBe('W/"7"');
  });

  it("forgets the key's tag when a 2xx answer carries none", async () => {
    serve({ status: 200, etag: 'W/"7"', body: {} }, { status: 200, etag: null, body: {} }, { status: 200, body: {} });

    await fetchState();
    await fetchState();
    // The server said this answer cannot be validated: nothing may be sent.
    expect(tagFor()).toBeNull();

    await fetchState();
    expect(calls[2].headers["If-None-Match"]).toBeUndefined();
  });

  it("forgetTags() clears every key, so the next read is unconditional", async () => {
    serve(
      { status: 200, etag: 'W/"1"', body: {} },
      { status: 200, etag: 'W/"2"', body: {} },
      { status: 200, etag: 'W/"3"', body: {} },
      { status: 200, etag: 'W/"4"', body: {} },
    );

    await fetchState();
    await fetchState("?sections=summary.spend");
    forgetTags();
    expect(tagFor()).toBeNull();
    expect(tagFor("?sections=summary.spend")).toBeNull();

    await fetchState();
    await fetchState("?sections=summary.spend");
    expect(calls[2].headers["If-None-Match"]).toBeUndefined();
    expect(calls[3].headers["If-None-Match"]).toBeUndefined();
  });

  it("never caches on a request failure - a thrown fetch leaves the map alone", async () => {
    serve({ status: 200, etag: 'W/"7"', body: {} });
    await fetchState();

    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new TypeError("network down");
    }));
    await expect(fetchState()).rejects.toThrow("network down");

    expect(tagFor()).toBe('W/"7"');
  });
});
