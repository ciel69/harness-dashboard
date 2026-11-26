// `widgets/otel-coverage` - the «Покрытие» view (task 15, R7.5 + R8.6).
//
// The slice's public API is this file: the observability page imports the
// component from here and nothing else (R2.4 - a caller reaches a slice
// through its `index.ts`, never a deep path).

export { default as OtelCoverage } from "./OtelCoverage.vue";
