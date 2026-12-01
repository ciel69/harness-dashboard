// Public API of the `pages/specs` slice: the route and the tab entry it declares,
// in the shape `app/router.ts` collects (`route` + `component`).
//
// «Спеки» is its own page since 01.12.2026 (owner order): the board of specs in
// flight is a screen with its own subject, not a band above the ledger. The
// ledger stays a table and carries one link here.
//
// `order` 25 places it directly after Tasks (20) and before Projects (30) - the
// ten-point scale leaves no slot between them, and the next page that lands in
// the "work" group takes 26 or renumbers this block alone.
//
// `blocks` is the page's declaration to the shell (requirement 5.9): the shell
// subscribes `meta.shell` plus `specs.in-flight` and makes no snapshot request
// for this route. The id is the registry's own
// (`harness/app/blocks/collectors/specs.py`).

import type { Component } from "vue";

import SpecsPage from "./SpecsPage.vue";

/** The blocks the page reads: the board of specs in flight, and nothing else. */
export const SPECS_BLOCKS = ["specs.in-flight"] as const;

export const route = {
  path: "/specs",
  name: "specs",
  order: 25,
  group: "work",
  labelKey: "tab.specs",
  blocks: [...SPECS_BLOCKS],
} as const;

export const component: Component = SpecsPage;
