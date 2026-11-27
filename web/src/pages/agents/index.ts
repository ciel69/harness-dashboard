// The «Агенты» page's public shape: the route record the router collects, and
// the view behind it. Nothing above `pages/` names this page - adding this
// file is what registers the route and the tab (`app/router.ts` globs
// `pages/*/index.ts`), which is why the record lives here and not in a table
// somewhere above.
//
// `order` 40 is the position the legacy tab strip carried while the agents
// screen existed: after Money, before Projects. `tab.agents` is the legacy
// dictionary's own label - the same word, the same place, so the tab the
// rebuild re-adds is the tab the reader remembers.
//
// `blocks: []` (live-dashboard task 17): nothing on this page reads the board -
// the sessions view, the Grafana link and the retired-list banner come from
// `/api/otel/*` - so the shell subscribes `meta.shell` alone and loads no
// snapshot (requirement 5.7).

export const route = {
  path: "/agents",
  name: "agents",
  order: 40,
  labelKey: "tab.agents",
  blocks: [],
};

export { default as component } from "./AgentsPage.vue";
