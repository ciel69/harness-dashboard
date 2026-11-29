// The «Агенты» page's public shape: the route record the router collects, and
// the view behind it. Nothing above `pages/` names this page - adding this
// file is what registers the route and the tab (`app/router.ts` globs
// `pages/*/index.ts`), which is why the record lives here and not in a table
// somewhere above.
//
// `redirect` (redesign-foundation R11.6, decision D-4) makes this a forward,
// not a view: `#/agents` shows "Observability", and `collectTabs` gives the
// page no tab at all. The component export below stays because deleting it is
// `redesign-observability`'s job - the router already ignores it for a
// redirect record. `order` 90 and `labelKey` are kept so the record reads as
// the page it used to be.
//
// `blocks: []` (live-dashboard task 17): nothing on this page reads the board -
// the sessions view, the Grafana link and the retired-list banner come from
// `/api/otel/*` - so the shell subscribes `meta.shell` alone and loads no
// snapshot (requirement 5.7).

export const route = {
  path: "/agents",
  name: "agents",
  order: 90,
  redirect: "/observability",
  labelKey: "tab.agents",
  blocks: [],
};

export { default as component } from "./AgentsPage.vue";
