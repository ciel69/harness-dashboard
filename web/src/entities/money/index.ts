// Public entry of the `money` entity - the only import path a caller may use.
//
// The slice is a straight port of the legacy money renderers from `src/main.js`
// (frontend-vue tasks 11): the reconciliation line under the hero and the
// provider caption under the spend chart. Same names, same signatures, same
// logic and the same output strings; the owner tests in `lib/*.test.ts` are the
// legacy suites moved to vitest, expectations included.
//
// Nothing here fetches: the functions take the payload block and the snapshot
// clock and return strings, so a widget can render them from a `computed`.

export { finiteRub, reconciliationLine } from "./lib/reconciliation";
export type { ReconciliationBlock } from "./lib/reconciliation";

export { specBudgetView } from "./lib/spec-budget";
export type { SpecBudgetView } from "./lib/spec-budget";

export {
  providerBlockView,
  providerLineView,
  providerName,
} from "./lib/provider-spend";
export type {
  EstimateView,
  EstimationRow,
  ProviderAccountLine,
  ProviderBlock,
  ProviderEntry,
  ProviderSpend,
  ProviderView,
} from "./lib/provider-spend";
