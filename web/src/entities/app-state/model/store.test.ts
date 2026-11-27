// Owner test for the `app-state` store and `guards.ts`: the board and its
// readers.
//
// Every behaviour the store owns lives here:
//
//   * a block frame merges by path and leaves the siblings it does not carry
//     (Requirement 4.3), and a frozen board is merged without an exception
//     (Requirement 4.6: the board is immutable, so nothing writes into it);
//   * `data` is a shallow ref whose value is replaced, not edited;
//   * the guards read `<volatile>` and a missing block as empty, never throw;
//   * the live half (item 3 of `live-dashboard`, Requirement 5.4): `applyBlock`
//     and `applyBoot` merge a block through `mergeSections` and then write
//     **both** `generatedAt` stamps themselves - `merge.ts` skips that key at
//     every level, so a stamp that arrives is never the one that lands. The
//     store owns the stamp; the blocks do not carry it.
//
// There is no snapshot read to test any more: a block arrives in the boot
// document or on `/api/live`, and that is all the store holds.
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";

import type { BlockFrame, Boot } from "../../../shared/api";

import { asArray, asNumber, isVolatile } from "./guards";
import { useAppState } from "./store";

/** Freezes every object and array in `value`, recursively. */
function deepFreeze<T>(value: T): T {
  if (value && typeof value === "object") {
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

beforeEach(() => {
  setActivePinia(createPinia());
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

  it("merges into a recursively frozen board without throwing", () => {
    const store = useAppState();
    // The held document is frozen all the way down: a merge that wrote into it
    // instead of building a new object would throw here.
    store.applyBlock(frame("a.b", deepFreeze({ summary: { window: 30 }, ledger: [{ key: "a" }] })));
    store.applyBlock(frame("c.d", { summary: { counts: { rows: 3 } } }));

    const payload = store.data as Record<string, unknown>;
    expect((payload.summary as Record<string, unknown>).window).toBe(30);
    expect((payload.summary as Record<string, unknown>).counts).toEqual({ rows: 3 });
    expect(payload.ledger).toEqual([{ key: "a" }]);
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

describe("data is replaced, not edited", () => {
  it("a new block is a new payload object; the old object is not touched", () => {
    const store = useAppState();
    store.applyBlock(frame("a.b", { summary: { x: 1 } }));
    const held = store.data;

    store.applyBlock(frame("c.d", { summary: { y: 2 } }));
    expect(store.data).not.toBe(held);
    expect(((held as Record<string, unknown>).summary as Record<string, unknown>).y).toBeUndefined();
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

  it("a missing block read through the store's own guards does not throw", () => {
    const store = useAppState();
    store.applyBlock(frame("a.b", { ledger: "<volatile>", summary: { counts: "<volatile>" } }));
    const payload = store.data as Record<string, unknown>;
    expect(store.asArray(payload.ledger)).toEqual([]);
    expect(store.asNumber(payload.missing)).toBeNull();
    expect(store.isVolatile((payload.summary as Record<string, unknown>).counts)).toBe(true);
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
