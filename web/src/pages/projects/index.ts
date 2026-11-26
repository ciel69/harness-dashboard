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

export const route = {
  path: "/projects/:repo(.*)?",
  name: "projects",
  /** Tab position: the legacy strip order is ..., money, telemetry, projects, ... */
  order: 50,
  labelKey: "tab.projects",
} as const;

export { default as component } from "./ProjectsPage.vue";
