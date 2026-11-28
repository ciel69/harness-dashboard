// Public API of `entities/app-state` - the board the shell and the pages read.
//
// A caller outside the slice reaches it here and nowhere deeper (FSD
// Requirement 2.4): the store is one composable, the guards are its readers,
// the block-state helpers are the pure questions the chrome asks of a block,
// and `merge.ts` is exported only because its owner test is the proof of the
// partial-merge rules - a page does not call it.
//
// The re-exported `StatePayload` is `Record<string, unknown>` on purpose: the
// board has dozens of blocks, each owned by the page that renders it, and a
// hand-written interface over all of them would be a second copy of
// `harness/views/sections.py` that drifts. The guards turn a block into a value
// at the point of use, which is where the shape is actually known.

export { asArray, asNumber, isVolatile, VOLATILE } from "./model/guards";
export {
  BOOT_STALE_MS,
  bootAgeMs,
  bootStale,
  has,
  warningsOf,
} from "./model/block-state";
export type { BlockSource, BlockState, BlockStates } from "./model/block-state";
export {
  CONNECT_GRACE_MS,
  freshAgeSeconds,
  freshnessState,
  momentStamp,
  newestAt,
  readableBuiltAt,
} from "./model/freshness";
export type { FreshnessBoot, FreshnessState } from "./model/freshness";
// The store is created by `useAppState()`; the id is named once, here, so a
// test that resets the store does not spell the string itself.
export { APP_STATE_ID, useAppState } from "./model/store";
export { mergeSections } from "./model/merge";
export type { StatePayload } from "./model/merge";