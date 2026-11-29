// Public API of the `otel-tool-latency` widget slice (FSD R2.4).
//
// The panel has two surfaces, so the slice exports two builders: the trend's
// option and the ranking's rows. A caller that only mounts the widget needs
// neither - they are exported the way the sibling slices export theirs, for the
// tests that pin one builder without a chart instance.

export { default as OtelToolLatency } from "./OtelToolLatency.vue";
export type { OtelToolLatencyProps } from "./OtelToolLatency.vue";
export { toToolLatencyOption } from "./model/to-option";
export type { ToolLatencyInput } from "./model/to-option";
export { TOOL_RANKING_LIMIT, toToolRanking } from "./model/to-ranking";
export type { ToolRankRow } from "./model/to-ranking";
