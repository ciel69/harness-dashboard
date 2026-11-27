// The board, as a Pinia store - the one copy of it in the client.
//
// Everything above `entities` (pages, widgets, features) reads the board here
// and nothing fetches it itself: "where does a page get its data" has one
// answer, and the answer is this store. The transport stays in `shared/api`
// (the live client carries the block frames, `contracts` owns their shape);
// there is no snapshot read and no pull path any more - a block arrives on
// `/api/live`, either inlined in the boot document or pushed as a frame.
//
// The rules that keep the board honest:
//
//   * **A block replaces only what it carries.** A frame goes through
//     `mergeSections`, which is a fold by path, so a page's block never erases
//     a sibling's.
//   * **The store writes the stamps.** `mergeSections` skips `generatedAt` at
//     every level - a partial document is not a new snapshot - so the store
//     writes both stamps itself, after the merge, from the frame's `at`.
//   * **`data` is a `shallowRef`.** The payload is a document that is never
//     edited in place (Requirement 4.6): derived fields are `computed` in the
//     page, not written into `ledger[]`. A deep `ref` would make every row of
//     the ledger a reactive object and pay for proxy traps on reads nobody
//     observes; a shallow one makes a change exactly "a new payload object",
//     which is also what the merge produces.
//
// The guards (`asArray`, `asNumber`, `isVolatile`) are returned by the store
// as well as exported from the slice, so a page that already has the store does
// not need a second import for the readers of a block.

import { defineStore } from "pinia";
import { shallowRef } from "vue";

import type { BlockError, BlockFrame, Boot } from "../../../shared/api";

import { bootAgeMs, bootStale, has, warningsOf } from "./block-state";
import type { BlockState, BlockStates } from "./block-state";
import { asArray, asNumber, isVolatile } from "./guards";
import { mergeSections } from "./merge";
import type { StatePayload } from "./merge";

/** The store's id. Named once so a test reset and the app agree on it. */
export const APP_STATE_ID = "app-state";

/** The stamp key `mergeSections` deliberately never moves, at every level. */
const STAMP = "generatedAt";

/**
 * The `generatedAt` stamp of the latest applied block: the maximum `at` over the
 * blocks of one `applyBlock`/`applyBoot`. `...Z` ISO stamps compare correctly
 * as strings, so no parsing is needed.
 */
function latestStamp(ats: readonly string[]): string | null {
  let stamp: string | null = null;
  for (const at of ats) {
    if (typeof at !== "string" || at === "") continue;
    if (stamp === null || at > stamp) stamp = at;
  }
  return stamp;
}

/**
 * Writes both `generatedAt` stamps **after** the merge.
 *
 * `mergeSections` skips the key at every level - a partial answer is not a new
 * snapshot, and `merge.test.ts` pins that - so the stamp cannot arrive through
 * the merge. It is still the client's to write (requirement 5.4): `SpendChart`,
 * `CostChart` and `provider-spend.ts` read it to place "now" on the page. The
 * summary stamp is only written when a summary object exists: the store never
 * creates a `summary` out of nothing.
 */
function stampBoard(merged: StatePayload, stamp: string | null): StatePayload {
  if (stamp === null) return merged;
  const next: StatePayload = { ...merged, [STAMP]: stamp };
  const summary = merged["summary"];
  if (summary !== null && typeof summary === "object" && !Array.isArray(summary)) {
    next["summary"] = { ...(summary as Record<string, unknown>), [STAMP]: stamp };
  }
  return next;
}

export const useAppState = defineStore(APP_STATE_ID, () => {
  /** The board. A new object on every change; never edited in place. */
  const data = shallowRef<StatePayload | null>(null);
  /** What the client holds per block: revision, source, staleness, warnings. */
  const blockStates = shallowRef<BlockStates>({});
  /**
   * Error frames for blocks that never arrived, keyed by id.
   *
   * A block entry means "we hold a value" (`has()` reads it, the stale banner
   * reads its source), so an error alone must not create one. The failure is
   * still kept here, which is what lets the page say the metric is unavailable.
   * A value for the same id clears the entry.
   */
  const missingErrors = shallowRef<Record<string, { code: string; message: string }>>({});
  /** The inlined boot block, once `readBoot`/`applyBoot` has seen one. */
  const boot = shallowRef<Boot | null>(null);
  /** The instant the boot banner was last computed against, for its age. */
  const clock = shallowRef<number>(0);

  /** One block's state, folded into the map without touching the others. */
  function setBlock(id: string, state: BlockState): void {
    blockStates.value = { ...blockStates.value, [id]: state };
  }

  /** Drops a remembered error once the block delivers a value. */
  function clearMissingError(id: string): void {
    if (missingErrors.value[id] === undefined) return;
    const next = { ...missingErrors.value };
    delete next[id];
    missingErrors.value = next;
  }

  /**
   * Folds one live block frame into the board (requirement 5.4).
   *
   * `frame.data` goes through `mergeSections` - it has the old document's paths,
   * so a block only replaces its own `carries` and leaves every sibling alone -
   * and then the `generatedAt` stamps are written by this store, after the
   * merge, from the frame's `at`. `blockState[id]` records what arrived:
   * `source: "live"`, the revision the socket sent, no staleness, and the
   * frame's own warnings. A later frame of the same block replaces this one.
   */
  function applyBlock(frame: BlockFrame): void {
    const merged = mergeSections(data.value, frame.data);
    data.value = stampBoard(merged, latestStamp([frame.at]));
    clearMissingError(frame.block);
    setBlock(frame.block, {
      revision: frame.revision,
      at: frame.at,
      source: "live",
      stale: false,
      warnings: frame.warnings ?? [],
      error: null,
    });
  }

  /**
   * The root and `summary` stamps of a board as they are: `null` when neither
   * level carries one.
   */
  function stampsOf(board: StatePayload | null): string[] {
    if (board === null) return [];
    const out: string[] = [];
    const root = board[STAMP];
    if (typeof root === "string") out.push(root);
    const summary = board["summary"];
    if (summary !== null && typeof summary === "object" && !Array.isArray(summary)) {
      const inner = (summary as Record<string, unknown>)[STAMP];
      if (typeof inner === "string") out.push(inner);
    }
    return out;
  }

  /**
   * Folds the boot block in, before the first render (requirement 4.5).
   *
   * Every embedded block is merged in registry (i.e. document) order and the
   * stamps move to the latest of their `at`s, exactly as `applyBlock` does; the
   * only differences are `source: "boot"`, each block's own `stale` flag, and a
   * `boot` record the shell ages for its banner. A `null` boot (a missing or
   * malformed payload) is a no-op: the socket is then the whole source.
   */
  function applyBoot(payload: Boot | null): void {
    if (payload === null) return;
    let merged: StatePayload = data.value ?? {};
    const ats: string[] = [];
    for (const [id, block] of Object.entries(payload.blocks ?? {})) {
      merged = mergeSections(merged, block.data);
      ats.push(block.at);
      clearMissingError(id);
      setBlock(id, {
        revision: block.revision,
        at: block.at,
        source: "boot",
        stale: block.stale === true,
        warnings: block.warnings ?? [],
        error: null,
      });
    }
    // The root stamp never goes backwards: a document built before the first
    // live frame (the `#/money` landing case) is stamped with its own `at`
    // when that is newer than what we already hold, and keeps what we hold
    // otherwise. `summary` is never created just to carry a stamp.
    data.value = stampBoard(merged, latestStamp([...stampsOf(merged), ...ats]));
    boot.value = payload;
    clock.value = Date.now();
  }

  /**
   * Records a block `error` frame; the last good value is kept untouched.
   *
   * A block we hold keeps its entry and gains the error. A block that has
   * never delivered anything does **not** get one: an entry in `blockStates`
   * means "we hold a value" (`has()` and the boot-stale banner both read it),
   * and a placeholder with `source: "boot", stale: true` would claim a boot
   * value we never received - and make the banner blame the boot. The failure
   * is kept in `missingErrors` instead, so it stays readable through
   * `blockError()` while `has()` remains false.
   */
  function applyError(frame: BlockError): void {
    if (frame.block === undefined) return;
    const failure = { code: frame.code, message: frame.message };
    const held = blockStates.value[frame.block];
    if (held === undefined) {
      missingErrors.value = { ...missingErrors.value, [frame.block]: failure };
      return;
    }
    setBlock(frame.block, { ...held, error: failure });
  }

  /**
   * The last `error` frame for a block, or `null`.
   *
   * A block that has arrived carries it in `blockStates[id].error` (a later
   * value clears it); one that never arrived keeps it in `missingErrors`, so a
   * page can say "metric unavailable" without `has()` turning true.
   */
  function blockError(id: string): { code: string; message: string } | null {
    const held = blockStates.value[id];
    if (held !== undefined) return held.error;
    return missingErrors.value[id] ?? null;
  }

  /** Whether every named block has arrived (boot or live) - requirement 5.9. */
  function hasBlock(ids: readonly string[]): boolean {
    return has(blockStates.value, ids);
  }

  /** The warnings of the named blocks, deduplicated, in the order given. */
  function blockWarnings(order: readonly string[]): string[] {
    return warningsOf(blockStates.value, order);
  }

  /** Whether the boot banner must show: boot too old, or a block still boot-stale. */
  function bootIsStale(order: readonly string[]): boolean {
    clock.value = Date.now();
    return bootStale(boot.value, blockStates.value, order, clock.value);
  }

  /** How old the boot block is, in milliseconds (`Infinity` with no boot). */
  function bootAge(): number {
    if (boot.value === null) return Number.POSITIVE_INFINITY;
    return bootAgeMs(boot.value.builtAt, clock.value || Date.now());
  }

  return {
    data,
    blockStates,
    boot,
    applyBlock,
    applyBoot,
    applyError,
    blockError,
    has: hasBlock,
    warnings: blockWarnings,
    bootIsStale,
    bootAge,
    asArray,
    asNumber,
    isVolatile,
  };
});
