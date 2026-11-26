// Public API of the `review` page slice (FSD R2.4).
//
// `route` is the declaration `app/router.ts` collects: the tab's address,
// identity, its position in the strip (the legacy order: overview, tasks,
// money, telemetry, projects, rules, evals, review) and its label key - the
// legacy `tab.review` sentence, so the strip spells the tab as the old
// client did.
//
// This slice ships no catalogue of its own: every sentence it renders is the
// legacy dictionary's, and the `i18n/` files are the slice's (empty) slot for
// the first key it does own - registered by the app's single loader the same
// way every slice catalogue is.

export const route = { path: "/review", name: "review", order: 8, labelKey: "tab.review" };

export { default as component } from "./ReviewPage.vue";
