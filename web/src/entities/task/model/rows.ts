// The ledger rows, plus the three fields the legacy client decorated onto them.
//
// Legacy wrote `isPriced`, `specName` and `costGateRub` straight into every
// row of `state.data.ledger` (`decorateRows`, src/main.js) - a mutation of the
// payload the board owns. Requirement 4.6 closes that door: the payload is a
// document the client reads, and its derived fields are computed, never
// written back. So this slice reads `ledger[]` and answers *new* row objects:
// the spread copies, the three fields are added on the copy, and a row that
// arrived recursively frozen neither throws nor gains a key (the owner test
// freezes one to prove it).
//
// The three rules are the legacy ones, sentence by sentence:
//
//   * `isPriced` - `(costReported || 0) > 0`. A row without a priced billing is
//     unknown, not free, and everything money-related hangs off this one flag.
//     The store's guard rule applies: a numeric *string* is a wrong shape, not
//     a measurement, so only a real number prices a row.
//   * `specName` - the directory a spec path names, because the ledger writes
//     one spec three ways (`E:\...\specs\x\tasks.md`, `e:/x/tasks.md`,
//     `.kiro/specs/x/tasks.md`) and the filter must group by the directory,
//     not the raw path.
//   * `costGateRub` - routine plus deep gates, and `null` for an unpriced row:
//     the gate bill of a task nobody priced is unknown, not zero.

import { computed, type ComputedRef, type Ref } from "vue";

/** One ledger row as the board carries it: a document the server owns. */
export type TaskRow = Record<string, unknown>;

/** The three fields legacy decorated onto every row, computed here instead. */
export interface DerivedFields {
  /** A priced billing exists; unknown money is gated on this flag. */
  isPriced: boolean;
  /** The spec's directory name, `''` when the row names no spec. */
  specName: string;
  /** Routine plus deep gate rubles, or `null` for an unpriced row. */
  costGateRub: number | null;
}

/** A ledger row plus the derived fields: what the page and the panel read. */
export type DerivedTaskRow = TaskRow & DerivedFields;

/** Whether a value can carry keys a copy would keep. */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A real positive number - the one spelling of "this billing is priced". */
function isPositive(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value > 0;
}

/** The number, or `0` for anything the ledger does not measure. */
function zeroOr(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/**
 * The directory a spec path names - the same normalisation `serve.py` applies.
 *
 * One spec arrives three ways (`E:\...\specs\x\tasks.md`, `e:/x/tasks.md`,
 * `.kiro/specs/x/tasks.md`), so the group-by key is the last directory, not
 * the raw path. A trailing file segment (anything with a dot) is dropped;
 * `''` answers for every spelling of "no spec".
 */
export function specNameOf(spec: unknown): string {
  if (typeof spec !== "string" || spec.trim() === "") return "";
  const parts = spec.trim().split(/[\\/]+/).filter((part) => part !== "" && part !== ".");
  if (parts.length === 0) return "";
  if (parts[parts.length - 1].includes(".")) parts.pop();
  return parts.length > 0 ? parts[parts.length - 1] : "";
}

/**
 * One row with the derived fields added - on a copy.
 *
 * The source row is never written to: the spread reads it, the three fields
 * are set on the new object, and a frozen row answers instead of throwing.
 * A ledger element that is not a record (a `<volatile>` sentinel, a bare
 * string) reads as an empty row rather than being spread thin.
 */
export function deriveTaskRow(row: unknown): DerivedTaskRow {
  const source: TaskRow = isRecord(row) ? row : {};
  const isPriced = isPositive(source["costReported"]);
  return {
    ...source,
    isPriced,
    specName: specNameOf(source["spec"]),
    costGateRub: isPriced ? zeroOr(source["costGateRoutineRub"]) + zeroOr(source["costGateDeepRub"]) : null,
  };
}

/** Every row of a ledger, derived; the ledger itself is left untouched. */
export function deriveTaskRows(ledger: readonly unknown[]): DerivedTaskRow[] {
  return ledger.map((row) => deriveTaskRow(row));
}

/**
 * The derived rows as one `computed` over the board's ledger.
 *
 * The payload is immutable (Requirement 4.6), so every change arrives as a
 * new array reference; the `computed` re-derives exactly then, and never
 * caches a stale derivation against a ledger that moved.
 */
export function useTaskRows(ledger: Ref<readonly unknown[]>): ComputedRef<DerivedTaskRow[]> {
  return computed(() => deriveTaskRows(ledger.value));
}
