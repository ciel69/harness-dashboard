// `shared/lib` - pure helpers and the two composables the range charts share.
//
// Nothing here reaches the network directly: a composable takes the callable it
// runs (`useRangeQuery(run, …)`), and the page hands it a client from
// `shared/api`. That keeps this segment testable without a transport and keeps
// the FETCH-HOME rule true.

export {
  DASH,
  ESCAPES,
  cellClass,
  compactNum,
  dayRange,
  esc,
  exactNum,
  int,
  localClock,
  localDateTime,
  money,
  moneyCell,
  moneyExact,
  num,
  shortDateTime,
  shortTime,
  unitLabel,
} from "./format";

export { usePolling } from "./usePolling";
export type { PollingState } from "./usePolling";

export { isRangeEmpty, useRangeQuery } from "./useRangeQuery";
export type { QueryState, RangeOutcome, UseRangeQueryOptions, UseRangeQueryReturn } from "./useRangeQuery";
