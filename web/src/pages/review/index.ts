// Public API of the `review` page slice (FSD R2.4).
//
// `route` is the declaration `app/router.ts` collects: the tab's address,
// identity, its position inside the "Harness" group (Rules, Review, Evals -
// redesign-foundation R1.2) and its label key - the legacy `tab.review`
// sentence, so the navigation spells the tab as the old client did.
//
// `blocks` (live-dashboard task 13) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these four blocks, and
// makes no snapshot request for this route (requirements 5.1/7.2). The ids
// are the registry's own (`harness/app/blocks/collectors/`), one per path the
// page prints: the review files, the rule registry, the eval counters and the
// two KPI chips (`summary.workP90`, `summary.fixShare`).
//
// This slice ships no catalogue of its own: every sentence it renders is the
// legacy dictionary's, and the `i18n/` files are the slice's (empty) slot for
// the first key it does own - registered by the app's single loader the same
// way every slice catalogue is.

/** The four blocks the page reads, in the order the design names them. */
export const REVIEW_BLOCKS = [
  "review.list",
  "rules.list",
  "evals.runs",
  "overview.kpi",
] as const;

export const route = {
  path: "/review",
  name: "review",
  order: 60,
  group: "harness",
  labelKey: "tab.review",
  blocks: [...REVIEW_BLOCKS],
};

export { default as component } from "./ReviewPage.vue";
