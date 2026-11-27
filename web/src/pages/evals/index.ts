// Public API of the `evals` page slice (FSD R2.4).
//
// `route` is the declaration `app/router.ts` collects: the tab's address,
// identity, its position in the strip (the legacy order: overview, tasks,
// money, telemetry, projects, rules, evals, review) and its label key - the
// legacy `tab.evals` sentence, so the strip spells the tab as the old
// client did.
//
// `blocks` (live-dashboard task 14) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these two ids and makes
// no `/api/state` request for this route (requirement 5.1/6.2). The ids are
// the registry's own (`harness/app/blocks/collectors/evals.py`): the run rows
// with `summary.evals`, and the picker with the Orca spaces. `meta.shell` is
// the shell's, so it is not repeated here - it carries `allowRun` and
// `sources.evals`, which this page reads through the store.
//
// The slice's one catalogue key is `evals.runOutcome`: the line the run
// result panel opens with. The legacy head showed the server's argv, which
// the `useEvalRun` result does not carry; this page states what it truly
// knows - how long the run took and how it exited.

/** The two blocks the page reads, in registry order. */
export const EVALS_BLOCKS = ["evals.runs", "evals.setup"] as const;

export const route = {
  path: "/evals",
  name: "evals",
  order: 7,
  labelKey: "tab.evals",
  blocks: [...EVALS_BLOCKS],
};

export { default as component } from "./EvalsPage.vue";
