// The «Проекты» page slice (frontend-vue item 20).
//
// `route` is the declaration the app's collector reads (`app/router.ts`);
// spelled structurally, because a page may not import from the `app` layer
// above it (FSD R2.2).
//
// One route record owns all three addresses the legacy hash bar knew
// (`legacy-hash.ts` folds `#projects/x` and `#projects/x/spec/y` into the
// router's spelling): `:repo(.*)?` carries the whole tail, and the page
// splits the `/spec/` segment itself. A bare `/projects` matches with the
// param absent, and the collector's tab link drops the param segment
// (`tabPath`), so the tab still addresses `/projects`.

// `blocks` (live-dashboard task 15) is the page's declaration that it reads
// `/api/live`: the shell subscribes `meta.shell` plus these three ids, and
// makes no snapshot request for this route. The ids are the registry's own
// and their `carries` are exactly the paths this page reads:
//
//   * `projects.list` - `summary.projects` (the index cards, the detail's own
//     record) and `summary.specs` (the specs table and the deep route's card);
//   * `overview.specs` - `summary.specsOnDisk.items` (the disk table and the
//     card's "n not dispatched" note);
//   * `tasks.rows` - the top-level `ledger` (the per-day merges chart);
//   * `budget.summary` - `summary.specBudget.items` (the specs table's full
//     price: tasks + credits + conductor, joined on `(repo, spec)`).
export const PROJECTS_BLOCKS = [
  "projects.list",
  "overview.specs",
  "tasks.rows",
  "budget.summary",
] as const;

export const route = {
  path: "/projects/:repo(.*)?",
  name: "projects",
  /** Tab position: "Work" reads tasks, projects, money (redesign-foundation R1.2). */
  order: 30,
  group: "work",
  labelKey: "tab.projects",
  blocks: [...PROJECTS_BLOCKS],
} as const;

export { default as component } from "./ProjectsPage.vue";
