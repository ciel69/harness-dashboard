// Public API of `widgets/otel-console` - the PromQL console the observability
// page draws where it used to hand the reader a Grafana Explore link.

export { default as OtelConsole } from "./OtelConsole.vue";
export { MODES } from "./model/props";
export type { ConsoleMode, OtelConsoleProps } from "./model/props";
export { labelTextOf, valueTextOf } from "./model/rows";
export type { ConsoleRow } from "./model/rows";
export { seriesNameOf, toConsoleOption } from "./model/option";
