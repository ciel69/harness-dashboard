// Public API of the `evals` page slice (FSD R2.4).
//
// `route` is the declaration `app/router.ts` collects: the tab's address,
// identity, its position in the strip (the legacy order: overview, tasks,
// money, telemetry, projects, rules, evals, review) and its label key - the
// legacy `tab.evals` sentence, so the strip spells the tab as the old
// client did.
//
// The slice's one catalogue key is `evals.runOutcome`: the line the run
// result panel opens with. The legacy head showed the server's argv, which
// the `useEvalRun` result does not carry; this page states what it truly
// knows - how long the run took and how it exited.

export const route = { path: "/evals", name: "evals", order: 7, labelKey: "tab.evals" };

export { default as component } from "./EvalsPage.vue";
