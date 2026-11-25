// `mergeSections` - folds a `?sections=` answer into the board we hold.
//
// A partial answer (`GET /api/state?sections=summary.cost`) is a document of
// its own: it carries `revision` and `generatedAt` as stamps plus **only** the
// keys that were asked for (`harness/views/sections.py`, `select_sections`). The
// page must not lose the rest of the board over it, so the answer is merged,
// not swapped in.
//
// The rules, and why each one exists:
//
//   * **The merge walks the answer key by key.** Where both sides hold a plain
//     object the walk recurses, so `summary.cost` reaches `summary.cost` and
//     leaves `summary.counts`, `summary.build` and every other sibling in
//     place. A shallow `{...old, ...answer}` would wipe the whole `summary`
//     because the answer's `summary` carries one block; a `?sections=` answer
//     therefore arrives as `{summary: {cost: …}}` and is folded into the held
//     `summary`, not used as its replacement.
//   * **A non-object on either side replaces the value.** An array, a string,
//     a number or a `null` is a value, not a container (`ledger` is an array
//     and is replaced whole).
//   * **A name without a dot is a top-level key** - the walk simply starts at
//     the root; `ledger` replaces `ledger`.
//   * **`generatedAt` never moves** - not the root one and not
//     `summary.generatedAt`. It is a stamp of the snapshot the board was built
//     at (`views/sections.py` sends it with every answer), and a partial read is
//     not a new snapshot; moving it would make the page claim a freshness it
//     does not have. `revision`, by contrast, is the answer's identity, not a
//     section, so it always comes from the answer.
//
// Nothing is mutated: every object on the walk is copied into a fresh one whose
// untouched children are the **same references** as before. That matters twice
// - Requirement 4.6 keeps the payload immutable, and the store's `shallowRef`
// needs a new root reference to notice the change - and it also means a payload
// that arrived recursively frozen (`Object.freeze`) merges without a
// `TypeError`, because no existing object is ever written to.

/** The shape a board has, as far as merging cares: JSON objects under the root. */
export type StatePayload = Record<string, unknown>;

/** The stamp every level may carry; a merge leaves each one where it was. */
const STAMP = "generatedAt";

/** Whether `value` can carry keys that are copied rather than replaced. */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * `incoming` folded into `held` at one level. Both plain objects recurse,
 * anything else is replaced by `incoming`; `generatedAt` keeps the held value
 * at every level it appears.
 */
function mergeValue(held: unknown, incoming: unknown): unknown {
  if (!isRecord(held) || !isRecord(incoming)) return incoming;
  const merged: Record<string, unknown> = { ...held };
  for (const [key, value] of Object.entries(incoming)) {
    if (key === STAMP) continue;
    merged[key] = mergeValue(held[key], value);
  }
  return merged;
}

/**
 * Folds a partial answer into the board. `board` is what we hold (`null` for
 * "nothing yet": the answer then *is* the board, stamps included).
 *
 * The result is always a new object; the input is never written to.
 */
export function mergeSections(
  board: StatePayload | null | undefined,
  answer: StatePayload | null | undefined,
): StatePayload {
  const incoming: StatePayload = isRecord(answer) ? answer : {};
  // Nothing held: there is no older stamp to keep, so the answer is the board.
  if (!isRecord(board)) return { ...incoming };

  const merged: StatePayload = { ...board };
  for (const [key, value] of Object.entries(incoming)) {
    if (key === STAMP) continue;
    merged[key] = mergeValue(board[key], value);
  }
  return merged;
}
