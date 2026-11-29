// `widgets/otel-sessions` - public API of the «Сессии» OTel view (R8.5).

export { default as OtelSessions } from "./OtelSessions.vue";
export type { OtelSessionsProps } from "./OtelSessions.vue";
export { momentOf, sessionRowsOf, totalOf } from "./model/totals";
export type { SessionRow } from "./model/totals";
