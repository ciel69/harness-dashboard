// The "Обзор" page slice (frontend-vue item 19) - the first tab of the
// client, the route every unknown hash falls back to.
//
// The shape is the contract with `app/router.ts`: `route` declares the tab
// (order 10 puts it first), `component` is what the router mounts. Nothing
// above `pages/` changes when a page lands - this file is the whole
// registration.

import type { Component } from "vue";

/** The tab: first in the strip, addressed as the fallback by the router. */
export const route = {
  path: "/overview",
  name: "overview",
  order: 10,
  labelKey: "tab.overview",
};

export { default as component } from "./OverviewPage.vue";
export type { Component };
