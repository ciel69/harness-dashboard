// The header indicator's rule: three states of the transport, as pure functions.
//
// This lives in `entities/app-state` rather than in the component that draws it
// for one reason: `shared` may not reach up into `entities`, and the rule is a
// question about the board - the same kind of question `bootStale` and `has`
// already answer here. The badge (`shared/ui/top-bar`) only formats what these
// functions return; the composable that samples the socket lives there too.
//
// **The state describes the connection, not whether an event happened.** A
// socket that is open is live even when nothing has changed since the page was
// built: the data's own age is visible in the moment the badge prints, so the
// indicator does not need a second, scarier word for "no frame yet". The
// previous fourth state, `cache`, claimed that the server's copy was being
// caught up by live data - and it appeared on a perfectly healthy socket
// whenever the boot document aged past the threshold, which is what made the
// owner reject the word. From requirement 3 and design.md "Свежесть данных":
//
//   * `live` - the socket is open. Nothing else is asked;
//   * `connecting` - the socket is not open yet and the 500 ms grace window
//     after the shell mounted has not closed;
//   * `offline` - the socket is still not open past that window.
//
// `bootStale` keeps its other job - marking that the value on screen is still
// the boot document's or a block the server itself flagged - and is the source
// of `[data-boot-stale]`; it no longer chooses the state.
//
// The **moment** is a separate question, and its chain is bound to whether the
// value is *readable*, not to which state won:
//
//   1. `boot.builtAt`, when a boot document exists and `Date.parse` accepts it;
//   2. otherwise the newest `at` among the subscribed blocks (`meta.shell`
//      included - the shell always subscribes it, so `blocks: []` routes read
//      it too);
//   3. otherwise `null` - the caller prints nothing, never `0`, never "1970",
//      never "just now".
//
// An unreadable `builtAt` is never printed, at any state: the local formatter
// returns a non-ISO string as the text it was, so the string would leak into
// the header.

import type { BlockStates } from "./block-state";

/** The three states of the indicator; the value of `data-freshness`. */
export type FreshnessState = "connecting" | "live" | "offline";

/** How long the shell waits before calling a closed socket offline. */
export const CONNECT_GRACE_MS = 500;

/** The boot document, as far as the indicator cares. */
export interface FreshnessBoot {
  builtAt: string;
  stale: boolean;
}

/** Whether `builtAt` is a stamp the moment's chain may print. */
export function readableBuiltAt(boot: FreshnessBoot | null): boolean {
  if (boot === null) return false;
  return Number.isFinite(Date.parse(boot.builtAt));
}

/**
 * The newest `at` among `order`, or `null` when none of them holds a value.
 *
 * ISO-8601 `...Z` stamps compare correctly as strings (the store's own
 * `latestStamp` relies on the same), so nothing is parsed here.
 */
export function newestAt(states: BlockStates, order: readonly string[]): string | null {
  let newest: string | null = null;
  for (const id of order) {
    const at = states[id]?.at;
    if (typeof at !== "string" || at === "") continue;
    if (newest === null || at > newest) newest = at;
  }
  return newest;
}

/**
 * The moment the data carries, as the raw stamp the caller formats:
 * `boot.builtAt` when readable, else the newest block stamp, else `null`.
 */
export function momentStamp(
  boot: FreshnessBoot | null,
  states: BlockStates,
  order: readonly string[],
): string | null {
  if (readableBuiltAt(boot)) return (boot as FreshnessBoot).builtAt;
  return newestAt(states, order);
}

/**
 * Which of the three states applies, from the socket's answer and the time
 * since the shell mounted.
 *
 * An open socket is `live` at any age of the data: a frame that has not moved
 * is still a live connection, and the moment says how fresh the value is. A
 * closed socket is `connecting` for the first 500 ms - the first step of the
 * reconnect schedule - and `offline` after it.
 */
export function freshnessState(socketOpen: boolean, elapsedMs: number): FreshnessState {
  if (socketOpen) return "live";
  return elapsedMs > CONNECT_GRACE_MS ? "offline" : "connecting";
}
