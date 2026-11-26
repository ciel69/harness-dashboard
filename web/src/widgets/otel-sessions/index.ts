// `widgets/otel-sessions` - public API of the «Сессии» OTel view (R8.5).

export { default as OtelSessions } from "./OtelSessions.vue";
export type { OtelSessionsProps } from "./OtelSessions.vue";
export {
  SESSION_DIMENSIONS,
  dimensionLabel,
  isDimensionEnabled,
  toSessionsOption,
} from "./model/to-option";
export type { SessionDimension } from "./model/to-option";
