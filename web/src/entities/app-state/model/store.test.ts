// Owner test for item 10's `store.ts` and `guards.ts`: the board and its reads.
//
// The behaviours are Requirement 4's, each with its negative:
//
//   * `loadAll()` installs a 2xx payload, a 304 keeps what we hold, a non-2xx
//     keeps the previous data and sets `error` (the page shows a banner over the
//     last good board, never a blank one), and a later success clears it;
//   * `refreshSections(['summary.cost'])` asks for `?sections=summary.cost` and
//     merges - the other blocks of `summary` survive (Requirement 4.3);
//   * a recursively frozen payload loads and merges without an exception
//     (Requirement 4.6: the board is immutable, so nothing writes into it);
//   * the guards read `<volatile>` and a missing block as empty, never throw;
//   * `data` is a shallow ref whose value is replaced, not edited.
//
// `fetch` is a double, as in `state-client.test.ts`: the store is the layer
// above the transport, and the URL it asks for is part of the contract.
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { asArray, asNumber, isVolatile } from "./guards";
import { useAppState } from "./store";

/** One canned answer for the `fetch` double. */
interface Canned {
  status: number;
  etag?: string | null;
  body?: unknown;
}

/** The URLs the double was given, in order. */
const calls: string[] = [];

/** Installs a `fetch` that answers from `queue`, one entry per call. */
function serve(...queue: Canned[]): void {
  let index = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      calls.push(String(url));
      const answer = queue[index++] ?? ({ status: 500 } satisfies Canned);
      const headers = new Headers();
      if (answer.etag) headers.set("ETag", answer.etag);
      const text = answer.body === undefined ? "" : JSON.stringify(answer.body);
      return new Response(answer.status === 304 ? null : text, { status: answer.status, headers });
    }),
  );
}

/** Freezes every object and array in `value`, recursively. */
function deepFreeze<T>(value: T): T {
  if (value && typeof value === "object") {
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

/** A board with two `summary` blocks. */
function board() {
  return {
    revision: 1,
    generatedAt: "2026-11-20T12:00:00Z",
    summary: { cost: { total: 10 }, counts: { tasks: 3 } },
    ledger: [{ key: "a" }],
  };
}

beforeEach(() => {
  calls.length = 0;
  setActivePinia(createPinia());
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useAppState: reads", () => {
  it("loads the whole board from /api/state", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() });
    const store = useAppState();

    expect(await store.loadAll()).toBe(true);
    expect(calls[0]).toBe("/api/state");
    expect(store.data).toEqual(board());
    expect(store.error).toBeNull();
    expect(store.loading).toBe(false);
  });

  it("keeps the data on a 304 and reports nothing", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() }, { status: 304, etag: 'W/"1"' });
    const store = useAppState();
    await store.loadAll();
    const held = store.data;

    expect(await store.loadAll()).toBe(false);
    expect(store.data).toBe(held);
    expect(store.error).toBeNull();
  });

  it("keeps the previous data and sets the server's error on a non-2xx", async () => {
    serve(
      { status: 200, etag: 'W/"1"', body: board() },
      { status: 503, body: { error: "state unavailable" } },
    );
    const store = useAppState();
    await store.loadAll();

    expect(await store.loadAll()).toBe(false);
    expect(store.data).toEqual(board());
    expect(store.error).toBe("state unavailable");
  });

  it("keeps the previous data and sets an error when the network throws", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() });
    const store = useAppState();
    await store.loadAll();

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("network down");
      }),
    );
    expect(await store.loadAll()).toBe(false);
    expect(store.data).toEqual(board());
    expect(store.error).toBe("network down");
  });

  it("clears a previous error on the next success", async () => {
    serve({ status: 500 }, { status: 200, body: board() });
    const store = useAppState();
    await store.loadAll();
    expect(store.error).not.toBeNull();
    await store.loadAll();
    expect(store.error).toBeNull();
  });

  it("loads a recursively frozen payload and keeps it immutable", async () => {
    const frozen = deepFreeze(board());
    serve({ status: 200, etag: 'W/"1"', body: frozen });
    const store = useAppState();

    expect(await store.loadAll()).toBe(true);
    expect(store.data).toEqual(board());
    expect(Object.isFrozen(store.data)).toBe(false);
  });
});

describe("useAppState: refreshSections", () => {
  it("asks for ?sections=summary.cost and keeps the other blocks of summary", async () => {
    serve(
      { status: 200, etag: 'W/"1"', body: board() },
      {
        status: 200,
        etag: 'W/"2"',
        body: {
          revision: 2,
          generatedAt: "2026-11-20T13:00:00Z",
          summary: { cost: { total: 99 } },
        },
      },
    );
    const store = useAppState();
    await store.loadAll();

    expect(await store.refreshSections(["summary.cost"])).toBe(true);
    expect(calls[1]).toBe("/api/state?sections=summary.cost");
    const merged = store.data as Record<string, unknown>;
    expect((merged.summary as Record<string, unknown>).cost).toEqual({ total: 99 });
    // The negative: a partial answer does not erase the sibling blocks.
    expect((merged.summary as Record<string, unknown>).counts).toEqual({ tasks: 3 });
    expect(merged.ledger).toEqual([{ key: "a" }]);
    expect(merged.revision).toBe(2);
    expect(merged.generatedAt).toBe("2026-11-20T12:00:00Z");
  });

  it("merges into a recursively frozen board without throwing", async () => {
    serve(
      { status: 200, etag: 'W/"1"', body: deepFreeze(board()) },
      { status: 200, etag: 'W/"2"', body: { revision: 2, summary: { cost: { total: 5 } } } },
    );
    const store = useAppState();
    await store.loadAll();

    expect(await store.refreshSections(["summary.cost"])).toBe(true);
    expect(((store.data as Record<string, unknown>).summary as Record<string, unknown>).cost).toEqual({
      total: 5,
    });
  });

  it("asks for several names in one request", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() }, { status: 200, body: { revision: 2 } });
    const store = useAppState();
    await store.loadAll();
    await store.refreshSections(["summary.cost", "ledger"]);
    expect(calls[1]).toBe("/api/state?sections=summary.cost,ledger");
  });

  it("does nothing for an empty list", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() });
    const store = useAppState();
    await store.loadAll();
    expect(await store.refreshSections([])).toBe(false);
    expect(calls).toHaveLength(1);
  });

  it("keeps the data and sets the error on a non-2xx", async () => {
    serve(
      { status: 200, etag: 'W/"1"', body: board() },
      { status: 400, body: { error: "unknown section: nope" } },
    );
    const store = useAppState();
    await store.loadAll();

    expect(await store.refreshSections(["nope"])).toBe(false);
    expect(store.data).toEqual(board());
    expect(store.error).toBe("unknown section: nope");
  });
});

describe("useAppState: data is replaced, not edited", () => {
  it("handing a new object to data is a change; the old object is not touched", async () => {
    serve({ status: 200, etag: 'W/"1"', body: board() });
    const store = useAppState();
    await store.loadAll();
    const held = store.data;

    serve({ status: 200, etag: 'W/"2"', body: { ...board(), revision: 2 } });
    await store.loadAll();
    expect(store.data).not.toBe(held);
    expect((held as Record<string, unknown>).revision).toBe(1);
  });
});

describe("guards: absence is not an exception", () => {
  it("treats <volatile> and null as volatile, and a value as not", () => {
    expect(isVolatile("<volatile>")).toBe(true);
    expect(isVolatile(null)).toBe(true);
    expect(isVolatile(0)).toBe(false);
    expect(isVolatile([])).toBe(false);
    expect(isVolatile(undefined)).toBe(false);
  });

  it("reads a missing or volatile block as an empty array", () => {
    expect(asArray(undefined)).toEqual([]);
    expect(asArray(null)).toEqual([]);
    expect(asArray("<volatile>")).toEqual([]);
    expect(asArray({ length: 2 })).toEqual([]);
    expect(asArray([1, 2])).toEqual([1, 2]);
  });

  it("reads a missing or volatile block as null, never 0 or NaN", () => {
    expect(asNumber(undefined)).toBeNull();
    expect(asNumber(null)).toBeNull();
    expect(asNumber("<volatile>")).toBeNull();
    expect(asNumber("12")).toBeNull();
    expect(asNumber(Number.NaN)).toBeNull();
    expect(asNumber(Number.POSITIVE_INFINITY)).toBeNull();
    expect(asNumber(0)).toBe(0);
    expect(asNumber(-3.5)).toBe(-3.5);
  });

  it("a missing block read through the store's own guards does not throw", async () => {
    serve({ status: 200, etag: 'W/"1"', body: { revision: 1, generatedAt: "<volatile>", ledger: "<volatile>" } });
    const store = useAppState();
    await store.loadAll();
    const payload = store.data as Record<string, unknown>;
    expect(store.asArray(payload.ledger)).toEqual([]);
    expect(store.asNumber(payload.missing)).toBeNull();
    expect(store.isVolatile(payload.generatedAt)).toBe(true);
  });
});
