// Public API of `shared/ui/nav` - the two navigations and the shapes they take.
//
// The shell mounts one of them: `NavRail` from 1080 px up, `NavStrip` below
// that. Both read the same already-filtered list (`collectTabs` drops the
// hidden and redirected pages), so the navigation never asks the router a
// question, and a page's three new route fields reach it as plain data.

export { default as NavGroup } from "./NavGroup.vue";
export { default as NavItem } from "./NavItem.vue";
export { default as NavRail } from "./NavRail.vue";
export { default as NavStrip } from "./NavStrip.vue";
export type { NavEntry, NavGroupSpec } from "./types";
