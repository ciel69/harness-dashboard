// Public API of the `pages/tasks` slice: the route and the tab entry it
// declares, in the shape `app/router.ts` collects (`route` + `component`).
//
// The route owns the deep link the legacy page had: `#/tasks/<key>`, with the
// key optional so the same record serves the bare tab `/tasks`. The tab link
// drops the param, so the strip addresses `/tasks`, never one task.
//
// `order` is the tab position on the ten-point scale the navigation implies:
// Tasks sits second, between `overview` and `projects`, and each following
// page takes the next ten, so a page that lands later never needs renumbering.
// `group` files it under "Work" (redesign-foundation R1.2), and `labelKey` is
// the tab's own sentence, from the shared dictionary the app's single loader
// registers.
//
// `blocks` (live-dashboard task 11) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these blocks, and makes no
// snapshot request for this route (requirement 5.9). The ids are the registry's
// own (`harness/app/blocks/collectors/tasks.py`, `.../specs.py`): `tasks.rows`
// carries the whole `ledger` array the table renders, and `specs.in-flight`
// carries the cards the section above the table prints (`sif-cards` R1.1).
// Both are declared here, in registry order, because the shell subscribes
// exactly what the route names.

import type { Component } from "vue";

import TasksPage from "./TasksPage.vue";

/** The blocks the page reads: the ledger rows and the specs in flight. */
export const TASKS_BLOCKS = ["tasks.rows", "specs.in-flight"] as const;

export const route = {
  path: "/tasks/:key?",
  name: "tasks",
  order: 20,
  group: "work",
  labelKey: "tab.tasks",
  blocks: [...TASKS_BLOCKS],
} as const;

export const component: Component = TasksPage;
