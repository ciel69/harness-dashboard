// Public API of `features/realtime` - the `/api/events` channel, wired to the
// board.
//
// A page calls `useRealtime(useAppState())` once (in the app shell, task 12) and
// never touches `EventSource`: the frame-to-read mapping, the hidden-tab pause
// and the cleanup live here, and `shared/api` owns the transport.

export { reactionFor, useRealtime } from "./model/useRealtime";
export type { RealtimeBoard, UseRealtime, UseRealtimeOptions } from "./model/useRealtime";
