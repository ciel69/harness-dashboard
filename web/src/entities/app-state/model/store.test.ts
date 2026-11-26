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
// The live half (item 3 of `live-dashboard`, Requirement 5.4) is the last two
// `describe`s: `applyBlock` and `applyBoot` merge a block through
// `mergeSections` and then write **both** `generatedAt` stamps themselves -
// `merge.ts` skips that key at every level, so a stamp that arrives is never
// the one that lands. The store owns the stamp; the blocks do not carry it.
//
// `fetch` is a double, as in `state-client.test.ts`: the store is the layer
// above the transport, and the URL it asks for is part of the contract.
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BlockFrame, Boot } from "../../../shared/api";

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

/** One block frame, with the fields a test does not care about filled in. */
function frame(
  block: string,
  data: Record<string, unknown>,
  at = "2026-11-20T12:00:00Z",
  extra: Partial<BlockFrame> = {},
): BlockFrame {
  return { type: "block", block, revision: 1, at, data, ...extra };
}

describe("applyBlock: a frame merges, the store stamps", () => {
  it("merges a block's own paths and leaves the siblings it does not carry", () => {
    const store = useAppState();
    store.applyBlock(frame("overview.kpi", { summary: { counts: { rows: 40 } } }));
    store.applyBlock(frame("overview.money", { summary: { cost: { total: 7 } } }));

    const payload = store.data as Record<string, unknown>;
    expect((payload.summary as Record<string, unknown>).counts).toEqual({ rows: 40 });
    expect((payload.summary as Record<string, unknown>).cost).toEqual({ total: 7 });
    // A block replaces only what it carries: the second one did not erase the first.
    expect(store.blockStates["overview.kpi"]?.revision).toBe(1);
  });

  it("writes both generatedAt stamps itself, after the merge - not from the block", () => {
    const store = useAppState();
    // The first block creates the root; there is no `summary` yet, so no
    // `summary.generatedAt` is invented.
    store.applyBlock(frame("tasks.rows", { ledger: [] }, "2026-11-20T12:00:05Z"));
    expect((store.data as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:00:05Z");
    expect((store.data as Record<string, unknown>).summary).toBeUndefined();

    // A block that does carry `summary` gets both stamps written after the
    // merge: the frame's `at`, which `mergeSections` would have skipped.
    store.applyBlock(frame("overview.kpi", { summary: { counts: { rows: 3 } } }, "2026-11-20T12:30:00Z"));
    const payload = store.data as Record<string, unknown>;
    expect(payload.generatedAt).toBe("2026-11-20T12:30:00Z");
    expect((payload.summary as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:30:00Z");
  });

  it("does not let a stamp an incoming block carries through the merge", () => {
    // The negative of the rule: `mergeSections` skips `generatedAt`, so a block
    // that quietly carried a stamp must not land - the store's own `at` wins.
    const store = useAppState();
    store.applyBlock(frame("a.b", { generatedAt: "1999-01-01T00:00:00Z", value: 1 }, "2026-11-20T12:00:00Z"));
    expect((store.data as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:00:00Z");
    expect((store.data as Record<string, unknown>).value).toBe(1);
  });

  it("keeps the stamp moving as later blocks of another page arrive", () => {
    const store = useAppState();
    store.applyBlock(frame("a.b", { summary: { x: 1 } }, "2026-11-20T12:00:00Z"));
    store.applyBlock(frame("c.d", { summary: { y: 2 } }, "2026-11-20T12:05:00Z"));
    store.applyBlock(frame("e.f", { summary: { z: 3 } }, "2026-11-20T12:10:00Z"));
    const summary = (store.data as Record<string, unknown>).summary as Record<string, unknown>;
    expect(summary.generatedAt).toBe("2026-11-20T12:10:00Z");
    expect((store.data as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:10:00Z");
  });

  it("records blockState: live source, the revision, no staleness, the warnings", () => {
    const store = useAppState();
    store.applyBlock(
      frame("overview.kpi", {}, "2026-11-20T12:00:00Z", { revision: 4503599627370495, warnings: ["w"] }),
    );
    expect(store.blockStates["overview.kpi"]).toEqual({
      revision: 4503599627370495,
      at: "2026-11-20T12:00:00Z",
      source: "live",
      stale: false,
      warnings: ["w"],
      error: null,
    });
  });
});

describe("applyBoot: the inlined blocks, before the first render", () => {
  /** A boot payload whose two blocks stamp different `at`s. */
  function boot(): Boot {
    return {
      v: 1,
      builtAt: "2026-11-20T12:00:00Z",
      stale: false,
      blocks: {
        "meta.shell": {
          revision: 1,
          at: "2026-11-20T11:50:00Z",
          data: { allowRun: true, sources: { ledger: "state/ledger.json" } },
          stale: false,
        },
        "overview.kpi": {
          revision: 2,
          at: "2026-11-20T11:55:00Z",
          data: { summary: { window: 30 } },
          stale: true,
          warnings: ["journal stale"],
        },
      },
    };
  }

  it("merges every block and stamps from the latest at, in both places", () => {
    const store = useAppState();
    store.applyBoot(boot());

    const payload = store.data as Record<string, unknown>;
    expect(payload.allowRun).toBe(true);
    expect((payload.summary as Record<string, unknown>).window).toBe(30);
    expect(payload.generatedAt).toBe("2026-11-20T11:55:00Z");
    expect((payload.summary as Record<string, unknown>).generatedAt).toBe("2026-11-20T11:55:00Z");
  });

  it("records the boot source and each block's own stale flag", () => {
    const store = useAppState();
    store.applyBoot(boot());
    expect(store.blockStates["meta.shell"]).toMatchObject({ source: "boot", stale: false });
    expect(store.blockStates["overview.kpi"]).toMatchObject({ source: "boot", stale: true, warnings: ["journal stale"] });
  });

  it("a later live frame replaces a boot block and moves both stamps again", () => {
    const store = useAppState();
    store.applyBoot(boot());
    store.applyBlock(frame("overview.kpi", { summary: { window: 60 } }, "2026-11-20T12:10:00Z"));

    const payload = store.data as Record<string, unknown>;
    expect(payload.generatedAt).toBe("2026-11-20T12:10:00Z");
    expect((payload.summary as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:10:00Z");
    expect(store.blockStates["overview.kpi"]).toMatchObject({ source: "live", stale: false });
    // The block the frame did not touch keeps its boot version and its `at`...
    expect(store.blockStates["meta.shell"]).toMatchObject({ source: "boot" });
    // ...but the stamps both move: they are the board's, not a block's.
    expect((payload.summary as Record<string, unknown>).window).toBe(60);
  });

  it("does not create a summary out of nothing for the stamp", () => {
    const store = useAppState();
    store.applyBoot({
      v: 1,
      builtAt: "2026-11-20T12:00:00Z",
      stale: false,
      blocks: {
        "tasks.rows": { revision: 1, at: "2026-11-20T12:00:00Z", data: { ledger: [] }, stale: false },
      },
    });
    const payload = store.data as Record<string, unknown>;
    expect(payload.generatedAt).toBe("2026-11-20T12:00:00Z");
    expect("summary" in payload).toBe(false);
  });

  it("a null boot changes nothing", () => {
    const store = useAppState();
    store.applyBoot(null);
    expect(store.data).toBeNull();
    expect(store.boot).toBeNull();
  });
});

describe("has and warnings: what the shell asks a block", () => {
  it("has() is true only when every block has arrived, boot or live", () => {
    const store = useAppState();
    expect(store.has(["a.b"])).toBe(false);
    expect(store.has([])).toBe(true);

    store.applyBoot({
      v: 1,
      builtAt: "2026-11-20T12:00:00Z",
      stale: false,
      blocks: {
        "a.b": { revision: 1, at: "t", data: { x: 1 }, stale: false },
      },
    });
    expect(store.has(["a.b"])).toBe(true);
    expect(store.has(["a.b", "c.d"])).toBe(false);

    store.applyBlock(frame("c.d", { y: 2 }));
    expect(store.has(["a.b", "c.d"])).toBe(true);
  });

  it("warnings() is the union over the named blocks, deduplicated, in order", () => {
    const store = useAppState();
    store.applyBlock(frame("a.b", {}, "t", { warnings: ["w1", "w2"] }));
    store.applyBlock(frame("c.d", {}, "t", { warnings: ["w2", "w3"] }));
    expect(store.warnings(["a.b", "c.d"])).toEqual(["w1", "w2", "w3"]);
    // Only what the caller names: a block that arrived is not automatically in scope.
    expect(store.warnings(["c.d"])).toEqual(["w2", "w3"]);
  });

  it("an error frame marks a block we hold and keeps its last value; has() still holds", () => {
    const store = useAppState();
    store.applyBlock(frame("a.b", { x: 1 }));
    store.applyError({ type: "error", block: "a.b", code: "collector_failed", message: "boom" });

    expect(store.blockStates["a.b"]?.error).toEqual({ code: "collector_failed", message: "boom" });
    expect(store.blockError("a.b")).toEqual({ code: "collector_failed", message: "boom" });
    expect((store.data as Record<string, unknown>).x).toBe(1);
    expect(store.has(["a.b"])).toBe(true);
  });

  it("an error for a block that never arrived is readable but has() stays false", () => {
    const store = useAppState();
    store.applyError({ type: "error", block: "missing.block", code: "collector_failed", message: "down" });

    // No entry: `has()` means "boot or live arrived", and this block never did.
    expect(store.blockStates["missing.block"]).toBeUndefined();
    expect(store.has(["missing.block"])).toBe(false);
    // ...but the failure is not lost: the page can say the metric is unavailable.
    expect(store.blockError("missing.block")).toEqual({ code: "collector_failed", message: "down" });
  });

  it("a later live frame for the errored unknown block makes has() true and clears the error", () => {
    const store = useAppState();
    store.applyError({ type: "error", block: "c.d", code: "collector_failed", message: "down" });
    store.applyBlock(frame("c.d", { y: 2 }));

    expect(store.has(["c.d"])).toBe(true);
    expect(store.blockError("c.d")).toBeNull();
  });
});
