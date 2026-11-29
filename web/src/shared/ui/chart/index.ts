// The chart layer's public surface - the only import path a page is allowed to
// use for a chart. `echarts` itself is re-exported here and nowhere else, so
// the owner test's "no `from 'echarts'` outside this folder" reads as a rule
// about who draws, not as a prohibition the module itself smuggles around.

export { default as BaseChart } from "./BaseChart.vue";

export { DEFAULT_UPDATE_OPTIONS } from "./contract";
// The contract's props and types come from `echarts/core`; a page imports them
// here, because `echarts` may only be named in this folder.
export type { BaseChartProps, ChartSize, ChartState } from "./contract";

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

// The chart ink system: roles (`accent`, `series2`, `gray`, the semantic three),
// the parts-of-a-total ramp, the tooltip box and the shared timing. A widget
// imports these instead of naming a hex of its own.
export {
  BAR_END_RADIUS,
  BAR_TOP_RADIUS,
  DOT,
  INK,
  RAMP,
  TOOLTIP_CSS,
  chartMotion,
  inkAlpha,
  rampStep,
} from "./ink";
export type { EChartsOption, EChartsType, SetOptionOpts } from "./echarts-setup";

// One accent line from a range matrix: the shape two panels of «Наблюдаемость»
// draw under their figures.
export { toSingleLineOption } from "./line";
export type { SingleLineOptions } from "./line";
