// The routes and the tab strip, collected from the page slices.
//
// `pages/<name>/index.ts` is the only place a view is declared; this module
// never names one. `import.meta.glob` with `eager: true` inlines every page
// module at build time, so adding `pages/<name>/index.ts` - and nothing else -
// registers that page's route and its tab: no file above `pages/` changes
// when a page lands (the spec's promise, and the reason the collector and
// the tests below speak in modules, not in file names).
//
// A page's public shape is the contract with this collector:
//
//   export const route = { path, name, order, labelKey, group?, nav?, redirect? };
//   export { default as component } from "./Page.vue";   // or a default export
//
// `order` is the tab position, `labelKey` the i18n key of the tab's label.
// The strip is sorted by `order`, ties broken by `name`, so two pages
// claiming one position still produce one order. A tab links to the route's
// path with the params dropped - the Tasks tab addresses `/tasks`, never
// `/tasks/:key`.
//
// Three optional fields (redesign-foundation, "Контракт роутера"):
//
//   * `group` - which navigation group the tab belongs to. The composition of
//     the groups lives in `NAV_GROUPS` below and nowhere else; a page names its
//     group, this module orders the groups. A page without `group` is still
//     legal and draws as its own item after the groups, so a slice that knows
//     nothing about the redesign keeps working.
//   * `nav: false` - the page keeps its route and loses its tab ("Сессия":
//     `#/session/<id>` is a link target from the sessions list, not a stop in
//     the daily round).
//   * `redirect` - the route carries no view of its own and sends the visitor
//     elsewhere (`#/agents` -> `/observability`). A redirect page is never a
//     tab and its `component`, if any, is ignored: registering both would let
//     the old view leak back in.
//
// The catch-all is what `legacy-hash.ts` promises on the other side: a path
// no page owns lands on `/overview` at runtime, even when it arrived in the
// router's own spelling rather than a legacy one.

import type { Component } from "vue";
import { createRouter, createWebHashHistory, type RouteRecordRaw, type Router } from "vue-router";

/** The key of a navigation group; `PageRoute.group` carries one of these. */
export type NavGroupKey = "overview" | "work" | "harness" | "telemetry";

/** One navigation group: its key and the i18n key of its caption. */
export interface NavGroup {
  key: NavGroupKey;
  labelKey: string;
}

/**
 * The groups, in the order the navigation shows them.
 *
 * This constant is the whole composition rule: a page declares `group`, and
 * the rail/strip walk this list to decide what goes where. Adding a group is
 * one entry here plus the two catalogue sentences - no component changes.
 */
export const NAV_GROUPS: readonly NavGroup[] = [
  { key: "overview", labelKey: "nav.group.overview" },
  { key: "work", labelKey: "nav.group.work" },
  { key: "harness", labelKey: "nav.group.harness" },
  { key: "telemetry", labelKey: "nav.group.telemetry" },
] as const;

/** What a `pages/<name>` slice declares: its route, and where it is in the strip. */
export interface PageRoute {
  /** The router path; params allowed (`/tasks/:key?`). */
  path: string;
  /** The route's name; the tab's identity. */
  name: string;
  /** The tab position; the strip is sorted by this. */
  order: number;
  /** The i18n key of the tab's label. */
  labelKey: string;
  /**
   * The navigation group the tab belongs to (see `NAV_GROUPS`). Absent means
   * "outside the groups": the tab draws after them, on its own.
   */
  group?: NavGroupKey;
  /**
   * Whether the page gets a tab; `true` when absent. `false` keeps the route
   * and hides it from the navigation.
   */
  nav?: boolean;
  /** The path this route forwards to; a redirect page is never a tab. */
  redirect?: string;
  /**
   * The live blocks the page draws from, besides `meta.shell`, which the shell
   * subscribes to on every route. Every page declares this list (task 20): an
   * empty list is a page that reads `/api/otel/*` instead and must load no
   * board at all - the shell subscribes only to `meta.shell` there. `router.ts`
   * never reads this field: it is the shell's contract with the page, carried
   * through the route so no caller has to keep a second table of which page
   * wants what.
   */
  blocks?: string[];
}

/** What a page's `index.ts` exports; `component` may be spelled `default`. */
export interface PageModule {
  route: PageRoute;
  component?: Component;
  default?: Component;
}

/** The glob's own shape: a file path to the module it loaded. */
export type PageModules = Record<string, PageModule>;

/** Every page slice on disk, as Vite sees it. */
export function pageModules(): PageModules {
  return import.meta.glob("../pages/*/index.ts", { eager: true }) as PageModules;
}

/** A page's component, however the slice spelled the export. */
function componentOf(page: PageModule): Component | undefined {
  return page.component ?? page.default;
}

/** The route's path with the params dropped: the tab's link target. */
export function tabPath(path: string): string {
  const base = path.split("/:")[0];
  return base.length > 1 && base.endsWith("/") ? base.slice(0, -1) : base;
}

/** One entry of the tab strip. */
export interface Tab {
  name: string;
  /** The link target: the route path, params dropped. */
  path: string;
  /** The i18n key of the label. */
  labelKey: string;
  /** The navigation group, when the page declared one. */
  group?: NavGroupKey;
}

/** The slices in the order the tabs show them. */
function pagesByOrder(modules: PageModules): Array<{ route: PageRoute; page: PageModule }> {
  return Object.values(modules)
    .map((page) => ({ route: page.route, page }))
    .sort(
      (left, right) =>
        left.route.order - right.route.order || left.route.name.localeCompare(right.route.name),
    );
}

/**
 * The tab strip: one tab per page that gets one, ordered by `order`.
 *
 * A page is skipped when it hides itself (`nav === false`) or when it is a
 * redirect - neither has a view of its own to link to. `group` rides along so
 * the navigation can place the tab without asking the router again.
 */
export function collectTabs(modules: PageModules): Tab[] {
  return pagesByOrder(modules).flatMap(({ route }) => {
    if (route.nav === false || route.redirect !== undefined) return [];
    const tab: Tab = {
      name: route.name,
      path: tabPath(route.path),
      labelKey: route.labelKey,
    };
    if (route.group !== undefined) tab.group = route.group;
    return [tab];
  });
}

/**
 * Where an unknown address lands: the overview page, else the first tab.
 *
 * A redirect to an address no route owns is an infinite loop, not a view -
 * so with no pages collected there is no catch-all at all, and the branch
 * (where pages land one task at a time) stays mountable at every step.
 */
export function fallbackPath(modules: PageModules): string | null {
  const pages = pagesByOrder(modules);
  const overview = pages.find(({ route }) => route.name === "overview" || route.path === "/overview");
  if (overview !== undefined) return tabPath(overview.route.path);
  const first = pages[0];
  return first === undefined ? null : tabPath(first.route.path);
}

/**
 * The route table: one record per page, catch-all last.
 *
 * A redirect page is registered as `{ path, name, redirect }` without looking
 * at its `component` - the point of the record is the forward, and a view left
 * in the slice would otherwise be mounted. Every other page needs a component:
 * a slice without a view renders nothing, and registering a route with no
 * component would match and show a blank, which is worse than absent.
 */
export function collectRoutes(modules: PageModules): RouteRecordRaw[] {
  const records: RouteRecordRaw[] = pagesByOrder(modules).flatMap(({ route, page }): RouteRecordRaw[] => {
    if (route.redirect !== undefined) {
      return [{ path: route.path, name: route.name, redirect: route.redirect }];
    }
    const component = componentOf(page);
    if (component === undefined) return [];
    return [{ path: route.path, name: route.name, component }];
  });
  const fallback = fallbackPath(modules);
  if (fallback !== null) records.push({ path: "/:pathMatch(.*)*", redirect: fallback });
  return records;
}

/**
 * The app's router over `modules`, or over every page on disk.
 *
 * Hash history is the contract with the server (`index.html` is one document,
 * no rewrite rules) and with the legacy bookmarks `legacy-hash.ts` repairs.
 */
export function createAppRouter(modules: PageModules = pageModules()): Router {
  return createRouter({
    history: createWebHashHistory(),
    routes: collectRoutes(modules),
  });
}
