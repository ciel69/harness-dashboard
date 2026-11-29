// Public API of `widgets/otel-tokens` - the tokens-by-type panel that replaced
// the Grafana token card on the observability page.

export { default as OtelTokens } from "./OtelTokens.vue";
export type { OtelTokensProps } from "./OtelTokens.vue";
export { tokenRowsOf } from "./model/rows";
export type { TokenRow } from "./model/rows";
