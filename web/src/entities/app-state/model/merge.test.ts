// Owner test for item 10's `merge.ts`: a partial answer folds in by path.
//
// The behaviours are Requirement 4.3's, each with its negative:
//
//   * `summary.cost` replaces only `summary.cost` - the sibling blocks of
//     `summary` survive (the negative: a shallow swap would erase them);
//   * a name without a dot is a top-level key and is replaced whole;
//   * `revision` moves to the answer's, while both `generatedAt` stamps stay -
//     the root one and `summary.generatedAt` (the negative: the answer carries
//     its own stamps, and a merge must not claim a snapshot it does not hold);
//   * the payload is immutable: a recursively frozen board merges without a
//     `TypeError`, and the board's own object is not written to;
//   * the answer is what is merged, not the names asked for: a key the answer
//     does not carry cannot appear on the board.

import { describe, expect, it } from "vitest";

import { mergeSections } from "./merge";

/** A board with two `summary` blocks and a top-level key. */
function board() {
  return {
    revision: 1,
    generatedAt: "2026-11-20T12:00:00Z",
    summary: {
      generatedAt: "2026-11-20T12:00:00Z",
      cost: { total: 10 },
      counts: { tasks: 3 },
    },
    ledger: [{ key: "a" }],
  };
}

/** Freezes every object and array in `value`, recursively. */
function deepFreeze<T>(value: T): T {
  if (value && typeof value === "object") {
    for (const child of Object.values(value as Record<string, unknown>)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

describe("mergeSections: a partial answer folds in by path", () => {
  it("summary.cost replaces only that block and keeps the siblings", () => {
    const before = board();
    const merged = mergeSections(before, {
      revision: 2,
      generatedAt: "2026-11-20T13:00:00Z",
      summary: { generatedAt: "2026-11-20T13:00:00Z", cost: { total: 99 } },
    });

    const summary = merged.summary as Record<string, unknown>;
    expect(summary.cost).toEqual({ total: 99 });
    // The negative: the other blocks of `summary` are still there.
    expect(summary.counts).toEqual({ tasks: 3 });
    expect(merged.ledger).toEqual([{ key: "a" }]);
  });

  it("updates revision and leaves both generatedAt stamps as the board had them", () => {
    const merged = mergeSections(board(), {
      revision: 2,
      generatedAt: "2026-11-20T13:00:00Z",
      summary: { generatedAt: "2026-11-20T13:00:00Z", cost: { total: 99 } },
    });
    expect(merged.revision).toBe(2);
    expect(merged.generatedAt).toBe("2026-11-20T12:00:00Z");
    expect((merged.summary as Record<string, unknown>).generatedAt).toBe("2026-11-20T12:00:00Z");
  });

  it("a name without a dot is a top-level key, replaced whole", () => {
    const merged = mergeSections(board(), { revision: 3, ledger: [{ key: "b" }] });
    expect(merged.ledger).toEqual([{ key: "b" }]);
    expect((merged.summary as Record<string, unknown>).cost).toEqual({ total: 10 });
  });

  it("merges a recursively frozen payload without throwing and does not mutate it", () => {
    const before = deepFreeze(board());
    const answer = deepFreeze({
      revision: 4,
      generatedAt: "2026-11-20T14:00:00Z",
      summary: { cost: { total: 7 } },
      ledger: [{ key: "c" }],
    });

    const merged = mergeSections(before, answer);
    expect((merged.summary as Record<string, unknown>).cost).toEqual({ total: 7 });
    expect(merged.ledger).toEqual([{ key: "c" }]);
    // The original objects are untouched, and the untouched child keeps its
    // reference (nothing was deep-copied).
    expect((before.summary as Record<string, unknown>).cost).toEqual({ total: 10 });
    expect((merged.summary as Record<string, unknown>).counts).toBe(
      (before.summary as Record<string, unknown>).counts,
    );
  });

  it("a key the answer does not carry cannot reach the board", () => {
    const merged = mergeSections(board(), { revision: 5, summary: { cost: { total: 1 } } });
    expect("reviews" in merged).toBe(false);
    expect((merged.summary as Record<string, unknown>).cost).toEqual({ total: 1 });
    expect((merged.summary as Record<string, unknown>).counts).toEqual({ tasks: 3 });
  });

  it("with no board, the answer is the board", () => {
    const answer = { revision: 6, generatedAt: "<volatile>", ledger: [] as unknown[] };
    expect(mergeSections(null, answer)).toEqual(answer);
    expect(mergeSections(null, null)).toEqual({});
    expect(mergeSections(undefined, { revision: 1 })).toEqual({ revision: 1 });
  });

  it("reaches a nested block by walking the answer's objects", () => {
    // `?sections=summary.cost` answers `{summary: {cost}}`; the walk descends
    // into `summary` rather than replacing it, and `ledger` stays untouched.
    const merged = mergeSections(board(), {
      revision: 7,
      generatedAt: "2026-11-20T15:00:00Z",
      summary: { cost: { total: 42 } },
    });
    expect((merged.summary as Record<string, unknown>).cost).toEqual({ total: 42 });
    expect((merged.summary as Record<string, unknown>).counts).toEqual({ tasks: 3 });
    expect(merged.ledger).toEqual([{ key: "a" }]);
  });
});
