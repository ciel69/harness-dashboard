// The chart layer's public surface - the only import path a page is allowed to
// use for a chart. `echarts` itself is re-exported here and nowhere else, so
// the owner test's "no `from 'echarts'` outside this folder" reads as a rule
// about who draws, not as a prohibition the module itself smuggles around.

export { default as BaseChart } from "./BaseChart.vue";
export type { BaseChartProps } from "./BaseChart.vue";

export { default as EmptyState } from "./EmptyState.vue";
export type { EmptyStateProps } from "./EmptyState.vue";

export {
  REGISTERED,
  REGISTERED_NAMES,
  disposeChart,
  echarts,
  ensureChart,
  instanceOf,
  replaceSeries,
  resizeChart,
} from "./echarts-setup";
export type { EChartsType } from "./echarts-setup";
