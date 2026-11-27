// Public API of `pages/observability` (FSD R2.4): the route declaration and
// the view. The shape is the `PageModule` contract `app/router.ts` collects
// through its glob - quoted here, never imported, because a page may not
// reach up into the `app` layer for a type it can satisfy by spelling.
//
// `order` is the tab position. The design's page list ends with this view -
// «Наблюдаемость» after «evals» - and the strip sorts by this number, so it
// takes the last decade of the list: overview 10, tasks 20, money 30, agents
// 40, projects 50, rules 60, evals 70, review 80, session 90, observability
// 100. Neighbours keep a decade of room; a page that must sit between two of
// them lands on a free number without renumbering anyone.
//
// `blocks: []` (live-dashboard task 17) declares that the page reads no board
// block: its numbers come from `/api/otel/*` (query, query_range, config), not
// from `/api/state`. The shell subscribes `meta.shell` alone and loads no
// snapshot for this route (requirement 5.7); the otel client and the widgets
// are untouched.

/** The route this slice owns: `/observability`, the last tab of the strip. */
export const route = {
  path: "/observability",
  name: "observability",
  order: 100,
  labelKey: "obs.tab",
  blocks: [],
};

export { default as component } from "./ObservabilityPage.vue";
export { default as ObservabilityPage } from "./ObservabilityPage.vue";
export type { ObservabilityPageProps } from "./ObservabilityPage.vue";
