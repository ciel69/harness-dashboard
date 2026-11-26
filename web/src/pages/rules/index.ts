// Public API of the `rules` page slice (FSD R2.4).
//
// `route` is the declaration `app/router.ts` collects: the tab's address,
// identity, its position in the strip and its label key. The position is the
// legacy tab order (overview, tasks, money, telemetry, projects, rules,
// evals, review), and the label is the legacy `tab.rules` sentence, so the
// strip spells the tab exactly as the old client did.
//
// This slice ships no catalogue of its own: every sentence it renders is the
// legacy dictionary's, and the `i18n/` files are the slice's (empty) slot for
// the first key it does own - registered by the app's single loader the same
// way every slice catalogue is.

export const route = { path: "/rules", name: "rules", order: 6, labelKey: "tab.rules" };

export { default as component } from "./RulesPage.vue";
