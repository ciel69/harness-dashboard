// The header indicator's rule: four states and one moment, as pure functions.
//
// This lives in `entities/app-state` rather than in the component that draws it
// for one reason: `shared` may not reach up into `entities`, and the rule is a
// question about the board - the same kind of question `bootStale` and `has`
// already answer here. The badge (`shared/ui/top-bar`) only formats what these
// functions return; the composable that samples the socket lives there too.
//
// From requirement 3 and design.md "Свежесть данных":
//
//   * `offline` - the socket has not been open for longer than the 500 ms grace
//     window after the shell mounted. It beats `cache`, because "from the server
//     cache" promises that live data is catching up, and a closed socket makes
//     that promise false.
//   * `live` - the socket is open and no subscribed block is boot-stale.
//   * `cache` - a boot document exists and is stale (its own `stale` flag, its
//     age past `BOOT_STALE_MS`, or a subscribed block still carrying a stale
//     boot value).
//   * `connecting` - everything else: the grace window, before the socket has
//     had a chance to open, and the one unreachable cell the requirements name
//     (`boot === null` while `bootStale` is true cannot happen).
//
// The **moment** is a separate question, and its chain is bound to whether the
// value is *readable*, not to which state won:
//
//   1. `boot.builtAt`, when a boot document exists and `Date.parse` accepts it;
//   2. otherwise the newest `at` among the subscribed blocks (`meta.shell`
//      included - the shell always subscribes it, so `blocks: []` routes read
//      it too);
//   3. otherwise `null` - the caller prints `DASH`, never `0`, never "1970",
//      never "just now".
//
// An unreadable `builtAt` is never printed, at any state: `shortDateTime`
// returns a non-ISO string unchanged, so the string would leak into the header.

import { bootAgeMs, bootStale, type BlockStates } from "./block-state";

/** The four states of the indicator; the value of `data-freshness`. */
export type FreshnessState = "connecting" | "live" | "cache" | "offline";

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
 * Which of the four states applies, given the socket's answer and the time
 * since the shell mounted.
 */
export function freshnessState(
  boot: FreshnessBoot | null,
  states: BlockStates,
  order: readonly string[],
  socketOpen: boolean,
  elapsedMs: number,
  now: number,
): FreshnessState {
  if (!socketOpen && elapsedMs > CONNECT_GRACE_MS) return "offline";
  const stale = bootStale(boot, states, order, now);
  if (socketOpen && !stale) return "live";
  if (boot !== null && stale) return "cache";
  return "connecting";
}

/**
 * The boot's age in whole seconds for the `cache` caption, or `null` when it
 * cannot be measured (no boot, or a stamp nobody can parse).
 *
 * `null` is what makes the caller print `DASH`: the shell used to print `0 s`
 * here, and that claimed a freshness it could not measure.
 */
export function freshAgeSeconds(boot: FreshnessBoot | null, now: number): number | null {
  if (boot === null) return null;
  const ms = bootAgeMs(boot.builtAt, now);
  return Number.isFinite(ms) ? Math.round(ms / 1000) : null;
}
