// Public API of `features/metric-range` - the one window the observability
// page's six views share (FSD R2.4: a caller imports this file, never a module
// inside it).
//
// The page calls `useMetricRange()` once, feeds `range` to every view, and
// mounts `MetricRange` for the two user intents. The step rule and the
// periods are exported too, so a caller building a Grafana Explore link never
// re-derives what step a period means.

export { default as MetricRange } from "./MetricRange.vue";
export type { MetricRangeProps } from "./MetricRange.vue";

export {
  DEFAULT_PERIOD,
  MIN_STEP_SECONDS,
  PERIODS,
  PERIOD_SECONDS,
  STEP_POINTS,
  stepOf,
  useMetricRange,
  windowNameOf,
  windowOf,
} from "./model/useMetricRange";
export type {
  MetricPeriod,
  MetricRangeOptions,
  MetricRangeState,
} from "./model/useMetricRange";
