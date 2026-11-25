// Public API of `entities/app-state` - the `/api/state` board.
//
// A caller outside the slice reaches it here and nowhere deeper (FSD
// Requirement 2.4): the store is one composable, the guards are its readers,
// and `merge.ts` is exported only because its owner test is the proof of the
// partial-merge rules - a page does not call it.
//
// The re-exported `StatePayload` is `Record<string, unknown>` on purpose: the
// board has dozens of blocks, each owned by the page that renders it, and a
// hand-written interface over all of them would be a second copy of
// `harness/views/sections.py` that drifts. The guards turn a block into a value
// at the point of use, which is where the shape is actually known.

export { asArray, asNumber, isVolatile, VOLATILE } from "./model/guards";
// The store is created by `useAppState()`; the id is named once, here, so a
// test that resets the store does not spell the string itself.
export { APP_STATE_ID, useAppState } from "./model/store";
export { mergeSections } from "./model/merge";
export type { StatePayload } from "./model/merge";
