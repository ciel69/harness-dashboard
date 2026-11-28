// The three states of a block, from the two signals the store offers.
//
// Requirement 17.3 names them and this module is the only place the rule is
// written:
//
//   * `store.has([id]) === false` and `store.blockError(id) === null`
//     -> **loading**. The block has not arrived; the section waits and prints no
//        count at all (the heading shows `DASH` rather than "0 of N").
//   * `store.has([id]) === false` and `store.blockError(id) !== null`
//     -> **failed**. The server answered a frame of type `error`; the section
//        says which block failed and with which code, and offers no retry of
//        its own.
//   * `store.has([id]) === true`
//     -> **loaded**. Whatever the section shows next (rows, or an empty state
//        because of a filter) is the section's own business.
//
// Two signals, three states, no fourth: a block that arrived *and* reported an
// error keeps its data (the store keeps the last good value) - that is
// `loaded`, and the error rides along as a line, not as a replacement.

/** The three states a section may be in, before it looks at the rows. */
export type BlockPhase = "loading" | "failed" | "loaded";

/** An error frame, as the store keeps it. */
export interface BlockFailure {
  code: string;
  message: string;
}

/** What the signal function returns: the phase and, when failed, the failure. */
export interface BlockStatus {
  phase: BlockPhase;
  /** The block's last error frame, or `null`. Kept for `loaded` too. */
  error: BlockFailure | null;
}

/**
 * The phase of one block.
 *
 * `has` is `store.has([id])` and `error` is `store.blockError(id)` - the two
 * readings requirement 17.3 names - so a caller never re-implements the
 * store's own precedence between "holds a value" and "reported a failure".
 */
export function blockState(has: boolean, error: BlockFailure | null): BlockStatus {
  if (has) return { phase: "loaded", error };
  return error === null ? { phase: "loading", error: null } : { phase: "failed", error };
}

/**
 * The section heading's counter: `"3 of 12"` for a loaded block, `DASH` before
 * it arrives.
 *
 * A real zero is printed as a zero (requirement 17.1's exception - a count is
 * not a measurement); an unknown total is not a zero and prints the dash. The
 * connector is a parameter so the caller can use its catalogue's word without
 * this module holding a second copy of it.
 */
export function countedLabel(
  phase: BlockPhase,
  rows: number,
  total: number | null,
  connector: string,
  dash: string,
): string {
  if (phase !== "loaded" || total === null) return dash;
  return `${rows} ${connector} ${total}`;
}
