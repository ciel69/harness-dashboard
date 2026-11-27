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
//
// `blocks` (live-dashboard task 12) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these three, and no
// `/api/state` request is made for this route. Each id is one path owner from
// the registry (`harness/app/blocks/collectors/`): the rule rows, the ledger's
// counts behind them, and the reviews whose decisions the page prints.

/** The three blocks the page reads, in the registry's order. */
export const RULES_BLOCKS = ["rules.list", "overview.violations", "review.list"] as const;

export const route = {
  path: "/rules",
  name: "rules",
  order: 6,
  labelKey: "tab.rules",
  blocks: [...RULES_BLOCKS],
};

export { default as component } from "./RulesPage.vue";
