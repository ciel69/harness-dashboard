// Public entry of the `overview-charts` widget (frontend-vue item 19) - the
// five charts the "Обзор" page renders. The page imports this file and
// nothing deeper: every model, every text key and the shared day-cursor group
// are the slice's own business, and a caller that reached into `model/`
// would freeze this surface in place (FSD Requirement 2.4).

export { default as ActivityHeatmap } from "./ActivityHeatmap.vue";
export { default as EfficiencyTrend } from "./EfficiencyTrend.vue";
export { default as MergedFixChart } from "./MergedFixChart.vue";
export { default as SpendChart } from "./SpendChart.vue";
export { default as ViolationsChart } from "./ViolationsChart.vue";

export type { ActivityMetric } from "./model/activity";
export type { FixGrain } from "./model/merged-fix";
export type { SpendDay, SpendTexts } from "./model/spend";
export type { TrendReading } from "./model/efficiency-trend";
export type { ViolationKind, ViolationsView } from "./model/violations";
