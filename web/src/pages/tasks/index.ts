// Public API of the `pages/tasks` slice: the route and the tab entry it
// declares, in the shape `app/router.ts` collects (`route` + `component`).
//
// The route owns the deep link the legacy page had: `#/tasks/<key>`, with the
// key optional so the same record serves the bare tab `/tasks`. The tab link
// drops the param, so the strip addresses `/tasks`, never one task.
//
// `order` is the tab position on the ten-point scale the legacy view strip
// implies: tasks sat second, between `overview` and `money`, and each
// following page takes the next ten, so a page that lands later never needs
// renumbering. `labelKey` is the tab's own sentence, from the shared
// dictionary the app's single loader registers.

import type { Component } from "vue";

import TasksPage from "./TasksPage.vue";

export const route = {
  path: "/tasks/:key?",
  name: "tasks",
  order: 20,
  labelKey: "tab.tasks",
} as const;

export const component: Component = TasksPage;
