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
// snapshot request for this route (requirement 5.9). The id is the registry's
// own (`harness/app/blocks/collectors/tasks.py`): `tasks.rows` carries the whole
// `ledger` array the table renders.
//
// The board of specs has its own page since 01.12.2026 (owner order), so this
// route subscribes the ledger alone; the head carries one link to `#/specs`
// instead of a second block.

import type { Component } from "vue";

import TasksPage from "./TasksPage.vue";

/** The blocks the page reads: the ledger rows, and nothing else. */
export const TASKS_BLOCKS = ["tasks.rows"] as const;

export const route = {
  path: "/tasks/:key?",
  name: "tasks",
  order: 20,
  group: "work",
  labelKey: "tab.tasks",
  blocks: [...TASKS_BLOCKS],
} as const;

export const component: Component = TasksPage;
