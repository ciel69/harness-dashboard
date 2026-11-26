// The per-block view of the board: what the client knows about one block, and
// what the chrome says about it - as pure functions, so both answers are tested
// without a store, a socket or a component.
//
// A block is not "loaded" in the old sense. It arrives either from the boot
// block inlined into `index.html` (the first paint, no request) or as a live
// frame, and either one is replaced by a newer frame of the same id. The shell
// asks three questions of that state, one per exported function:
//
//   * **`has(state, ids)`** - every named block has arrived at all (boot or
//     live). This is the replacement for `data !== null` on a migrated page
//     (requirement 5.9): the page draws from the blocks it owns, and a board
//     that has not reached it yet draws its empty state instead of crashing.
//   * **`warningsOf(state)`** - the union of the warnings of the subscribed
//     blocks, in subscription order and without repeats. A block reports a
//     source it could not read; the shell's warn banner shows them together.
//   * **`bootAgeMs(boot, now)`** - how old the inlined boot block is. The
//     banner stays up while it is older than `BOOT_STALE_MS` or any embedded
//     block is itself stale (requirement 4.6); a first live frame replaces the
//     boot version of its block, which is what lets the banner come down.

/** Where a block's current value came from: the inlined boot block or a frame. */
export type BlockSource = "boot" | "live";

/** What the client knows about one block. */
export interface BlockState {
  /** The 53-bit revision of the value held; the `have` of a re-subscribe. */
  revision: number;
  /** The server's stamp of the value (`...Z`, ISO-8601). */
  at: string;
  /** Whether the value was inlined in `index.html` or arrived on the socket. */
  source: BlockSource;
  /** A boot value the server flagged, or a value older than `BOOT_STALE_MS`. */
  stale: boolean;
  /** The block's own warnings, as the boot block or the frame carried them. */
  warnings: readonly string[];
  /** The last `error` frame for this block, or `null` once a value arrives. */
  error: { code: string; message: string } | null;
}

/** The whole client-side view of the blocks, keyed by block id. */
export type BlockStates = Readonly<Record<string, BlockState>>;

/**
 * How old a boot block may be before the shell says so (requirement 4.6): the
 * server marks a block `stale` past the same 300 s, and the client's own clock
 * is the second opinion.
 */
export const BOOT_STALE_MS = 300 * 1000;

/**
 * True when every named block has a value - from the boot block or a frame.
 *
 * An empty `ids` list is `true`: a page that subscribes to nothing (the
 * `blocks: []` routes, which read `/api/otel/*` instead) has nothing to wait
 * for, and a migrated page with no blocks would otherwise never draw.
 */
export function has(states: BlockStates, ids: readonly string[]): boolean {
  return ids.every((id) => states[id] !== undefined);
}

/**
 * The warnings of the given blocks, in the order given, without repeats.
 *
 * `order` is the subscribed ids (the shell passes `[meta.shell, ...route.blocks]`),
 * so the banner lists what the open page asked for rather than every block the
 * client happens to hold - the scope requirement 4.6 names.
 */
export function warningsOf(states: BlockStates, order: readonly string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const id of order) {
    for (const warning of states[id]?.warnings ?? []) {
      if (seen.has(warning)) continue;
      seen.add(warning);
      out.push(warning);
    }
  }
  return out;
}

/**
 * Whether the shell must show the boot-stale banner.
 *
 * Two conditions, either one enough: the boot block itself is older than
 * `BOOT_STALE_MS` by the client's clock (`builtAt` unparseable counts as old -
 * a stamp nobody can read is not a promise of freshness), or any block the page
 * subscribed to is still showing a `stale` boot value. The moment the first
 * live frame replaces a block, that block stops counting; the banner is
 * therefore down as soon as the page's own blocks are live, without waiting for
 * the age.
 */
export function bootStale(
  boot: { builtAt: string; stale: boolean } | null,
  states: BlockStates,
  order: readonly string[],
  now: number,
): boolean {
  if (boot !== null && (boot.stale || bootAgeMs(boot.builtAt, now) > BOOT_STALE_MS)) return true;
  return order.some((id) => {
    const state = states[id];
    return state !== undefined && state.source === "boot" && state.stale;
  });
}

/** The boot block's age in milliseconds, or `Infinity` for a stamp it cannot read. */
export function bootAgeMs(builtAt: string, now: number): number {
  const built = Date.parse(builtAt);
  if (!Number.isFinite(built)) return Number.POSITIVE_INFINITY;
  return Math.max(0, now - built);
}