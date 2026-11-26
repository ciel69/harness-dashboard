// Public API of `features/live` - the open page's blocks on `/api/live`.
//
// A page declares its blocks in `route.blocks` and does nothing else; the shell
// calls `useLiveBlocks(store, () => liveIdsFor(route.blocks))` once and the
// route's id set is subscribed on one socket. The frame-to-store path,
// the shell block every route wants, and the difference-on-navigation rule live
// here, and `shared/api` owns the transport.
//
// This feature imports no other feature: `job` frames reach `features/eval-run`
// through `shared/api`'s `subscribeJobs`, never through here.

export { liveIdsFor, SHELL_BLOCK, useLiveBlocks } from "./model/useLiveBlocks";
export type { LiveBoard, UseLiveBlocks } from "./model/useLiveBlocks";