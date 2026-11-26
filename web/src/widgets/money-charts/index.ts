// Public API of the `money-charts` widget slice (FSD R2.4).
//
// Both charts are ports of legacy money views, so their sentences are the
// legacy dictionary's (`eff.*`, `money.*`, `spend.*`, `chart.*`,
// `projects.*`), read through `t()` exactly as the merged `entities/money`
// reads the ported table. The slice's own `i18n/` slots stay empty until it
// owns a new sentence; re-stating a legacy sentence here would fork the
// dictionary, and the parity check would not catch the drift.

export { default as CostChart } from "./CostChart.vue";
export type { CostChartProps } from "./CostChart.vue";

export { default as ProjectChart } from "./ProjectChart.vue";
export type { ProjectChartProps } from "./ProjectChart.vue";

export { buildCostChart, MIN_COST_SAMPLE } from "./model/cost";
export type {
  CostBucket,
  CostChartFacts,
  CostChartInputs,
  CostChartView,
  CostSeriesNames,
  OverheadDay,
} from "./model/cost";

export { buildProjectChart } from "./model/project";
export type {
  ProjectChartFacts,
  ProjectChartInputs,
  ProjectChartView,
  ProjectSeriesNames,
} from "./model/project";
