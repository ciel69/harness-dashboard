// Owner test for the `entities/task` slice: the three fields legacy
// decorated onto every ledger row, computed on copies instead (Requirement
// 4.6). One `it` per rule of `rows.ts`:
//
//   * `isPriced` follows `costReported`, and a non-number is a wrong shape,
//     not a price;
//   * `specName` groups the three spellings of one spec path into one
//     directory name;
//   * `costGateRub` adds routine and deep gates, and stays `null` for a row
//     nobody priced - unknown, never zero;
//   * the payload is never written back: a recursively frozen ledger derives
//     without a throw, and the source rows gain no keys;
//   * the `computed` re-derives when the ledger reference moves, which is the
//     only change an immutable payload can make.

import { describe, expect, it } from "vitest";
import { ref } from "vue";

import { deriveTaskRow, deriveTaskRows, specNameOf, useTaskRows } from "./rows";

/** A golden-shaped row: the keys the real ledger writes, nothing invented. */
function row(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    key: "demo-showcase/1.1",
    task: "demo task",
    repo: "demo-showcase",
    spec: ".kiro/specs/demo-green/tasks.md",
    costReported: 1.75,
    costGateRoutineRub: 0.3,
    costGateDeepRub: 0.12,
    ...overrides,
  };
}

/** Freezes a value all the way down, the way a guarded transport could. */
function deepFreeze<T>(value: T): T {
  if (value !== null && typeof value === "object") {
    for (const key of Object.keys(value as Record<string, unknown>)) {
      deepFreeze((value as Record<string, unknown>)[key]);
    }
    Object.freeze(value);
  }
  return value;
}

describe("specNameOf: one directory per spec, three spellings", () => {
  it("groups the path spellings the ledger writes into one directory name", () => {
    expect(specNameOf(".kiro/specs/demo-green/tasks.md")).toBe("demo-green");
    expect(specNameOf("E:\\my-projects\\specs\\demo-green\\tasks.md")).toBe("demo-green");
    expect(specNameOf("e:/x/specs/demo-green/tasks.md")).toBe("demo-green");
  });

  it("answers '' for every spelling of no spec", () => {
    expect(specNameOf(null)).toBe("");
    expect(specNameOf("")).toBe("");
    expect(specNameOf("   ")).toBe("");
    expect(specNameOf(undefined)).toBe("");
    expect(specNameOf(42)).toBe("");
  });

  it("keeps a directory that ends like a file name", () => {
    // `specs/demo.v2` is a directory the producer named with a dot; only a
    // trailing file segment is dropped.
    expect(specNameOf(".kiro/specs/demo.v2/tasks.md")).toBe("demo.v2");
  });
});

describe("deriveTaskRow: the three legacy fields, on a copy", () => {
  it("prices a row on costReported and sums the gate bill", () => {
    const derived = deriveTaskRow(row());
    expect(derived.isPriced).toBe(true);
    expect(derived.specName).toBe("demo-green");
    expect(derived.costGateRub).toBeCloseTo(0.42);
    // The copy keeps every field the source row carried.
    expect(derived.task).toBe("demo task");
    expect(derived.key).toBe("demo-showcase/1.1");
  });

  it("treats a non-number costReported as a wrong shape, not a price", () => {
    for (const wrong of [null, 0, undefined, "1.75", "<volatile>", -3]) {
      expect(deriveTaskRow(row({ costReported: wrong })).isPriced).toBe(false);
    }
  });

  it("reads a missing gate half as zero, and an unpriced bill as null", () => {
    // Priced with only the deep half measured: routine reads as zero.
    expect(deriveTaskRow(row({ costGateRoutineRub: null })).costGateRub).toBeCloseTo(0.12);
    // Unpriced: the gate bill is unknown, not zero (Requirement 7.1).
    expect(deriveTaskRow(row({ costReported: 0, costGateRoutineRub: 9 })).costGateRub).toBeNull();
  });
});

describe("deriveTaskRows: the payload stays untouched", () => {
  it("derives a frozen ledger without a throw, and the rows gain no keys", () => {
    const frozen = deepFreeze([row(), row({ key: "demo-showcase/1.2", spec: null })]);
    const before = Object.keys(frozen[0]);
    // A write into a frozen row would throw; the derivation must not.
    const derived = deriveTaskRows(frozen);
    expect(derived).toHaveLength(2);
    expect(derived[0].isPriced).toBe(true);
    expect(derived[1].specName).toBe("");
    // The source rows are exactly what they were: no `isPriced` written in.
    expect(Object.keys(frozen[0])).toEqual(before);
    expect("isPriced" in frozen[0]).toBe(false);
    expect("specName" in frozen[0]).toBe(false);
    expect("costGateRub" in frozen[0]).toBe(false);
  });

  it("reads a non-record ledger element as an empty row, not as garbage", () => {
    // The golden's volatile sentinel is a bare string; spreading one would
    // index its characters, so it reads as a row with nothing in it.
    const derived = deriveTaskRows(["<volatile>", null, row()]);
    expect(derived).toHaveLength(3);
    expect(derived[0].isPriced).toBe(false);
    expect(derived[1].specName).toBe("");
    expect(derived[2].key).toBe("demo-showcase/1.1");
  });
});

describe("useTaskRows: one computed over the immutable ledger", () => {
  it("re-derives exactly when the ledger reference moves", () => {
    const ledger = ref<readonly unknown[]>([row()]);
    const rows = useTaskRows(ledger);
    expect(rows.value).toHaveLength(1);
    const first = rows.value[0];
    // A new payload object is the only change an immutable board can make.
    ledger.value = [row(), row({ key: "demo-showcase/1.3" })];
    expect(rows.value).toHaveLength(2);
    expect(rows.value[0]).not.toBe(first);
  });
});
