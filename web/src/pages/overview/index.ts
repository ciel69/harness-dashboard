// The "Обзор" page slice (frontend-vue item 19) - the first tab of the
// client, the route every unknown hash falls back to.
//
// The shape is the contract with `app/router.ts`: `route` declares the tab
// (order 10 puts it first), `component` is what the router mounts. Nothing
// above `pages/` changes when a page lands - this file is the whole
// registration.
//
// `blocks` (live-dashboard task 5) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these six blocks, and no
// `/api/state` request is made for this route (requirement 5.1/6.2). The ids
// are the registry's own (`harness/app/blocks/collectors/overview.py`), one per
// widget group the page draws.

import type { Component } from "vue";

/** The six `overview.*` blocks the page reads, in registry order. */
export const OVERVIEW_BLOCKS = [
  "overview.kpi",
  "overview.violations",
  "overview.money",
  "overview.specs",
  "overview.trend",
  "overview.activity",
] as const;

/** The tab: first in the strip, addressed as the fallback by the router. */
export const route = {
  path: "/overview",
  name: "overview",
  order: 10,
  labelKey: "tab.overview",
  blocks: [...OVERVIEW_BLOCKS],
};

export { default as component } from "./OverviewPage.vue";
export type { Component };
