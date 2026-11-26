// The «Деньги» page slice (frontend-vue item 20).
//
// `route` is the declaration the app's collector reads (`app/router.ts`): the
// shape is the collector's `PageRoute`, spelled structurally - a page may not
// import from the `app` layer above it (FSD R2.2), and the object below is
// what the collector's glob casts it to.
//
// The tab label reuses the legacy dictionary's `tab.money`: the ported pages
// read the ported table, and a second "Money" sentence would be a fork of it.

export const route = {
  path: "/money",
  name: "money",
  /** Tab position: the legacy strip order is overview, tasks, money, ... */
  order: 30,
  labelKey: "tab.money",
} as const;

export { default as component } from "./MoneyPage.vue";
