// The «Деньги» page slice (frontend-vue item 20), on `/api/live` since
// live-dashboard task 16.
//
// `route` is the declaration the app's collector reads (`app/router.ts`): the
// shape is the collector's `PageRoute`, spelled structurally - a page may not
// import from the `app` layer above it (FSD R2.2), and the object below is
// what the collector's glob casts it to.
//
// The tab label reuses the legacy dictionary's `tab.money`: the ported pages
// read the ported table, and a second "Money" sentence would be a fork of it.
//
// `blocks` is the page's declaration that it reads `/api/live` (requirement
// 5.1): the shell subscribes `meta.shell` plus these five ids, and makes no
// snapshot request for this route. The ids and the paths they
// carry are the registry's own (`design.md`, "Реестр блоков"): the hero and
// the KPI section read `overview.money`, the charts `overview.trend`, the
// spec table `projects.list`, the top-10 `tasks.rows`, and the spend
// distribution the slow-lane `money.by-project` - the one block that arrives
// after the page has already drawn. `budget.summary` carries
// `summary.specBudget`, the summary block "итог по трём частям" reads.

/** The six blocks the page reads, in registry order. */
export const MONEY_BLOCKS = [
  "overview.money",
  "overview.trend",
  "projects.list",
  "money.by-project",
  "tasks.rows",
  "budget.summary",
] as const;

export const route = {
  path: "/money",
  name: "money",
  /** Tab position: "Work" reads tasks, projects, money. */
  order: 40,
  group: "work",
  labelKey: "tab.money",
  blocks: [...MONEY_BLOCKS],
};

export { default as component } from "./MoneyPage.vue";
