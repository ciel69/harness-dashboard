// Defensive readers for a payload block.
//
// The board is a document the server owns, and a block of it can be absent,
// `null`, of another type, or the string `<volatile>` - the golden fixture
// replaces every value that moves between reads with exactly that string
// (`tests/fixtures/golden/state.json`). A page that read such a block with
// `payload.summary.cost.total.toFixed(2)` would print `NaN` or throw and take
// the whole view down; Requirement 4.5 asks instead for an empty value and a
// `—`, and the panel beside it must keep rendering.
//
// So: three readers, one rule each, and **none of them throws**.
//
//   * `isVolatile(value)` - true for the `<volatile>` string and for `null`,
//     the two spellings of "this block is not a measurement".
//   * `asArray(value)` - the value if it is an array, else `[]`.
//   * `asNumber(value)` - the value if it is a finite number, else `null`.
//     `null` rather than `0`: absence is not a measurement of zero
//     (Requirement 7.1's rule, one layer down).
//
// A numeric string is deliberately **not** parsed: the payload carries numbers
// as numbers, and a string is one more way for a block to be the wrong shape.

/** The sentinel the server (and the golden) writes where a value would move. */
export const VOLATILE = "<volatile>";

/** True when a block means "nothing is known here": `null` or `<volatile>`. */
export function isVolatile(value: unknown): boolean {
  return value === null || value === VOLATILE;
}

/** The value as an array; anything that is not one reads as empty. */
export function asArray<T = unknown>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

/** The value as a finite number; anything else reads as `null`, never `0`. */
export function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
