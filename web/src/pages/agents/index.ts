// The «Агенты» route's record: a forward, with no view behind it.
//
// `redirect` (redesign-foundation R11.6, decision D-4) made this a forward, not
// a page: `#/agents` shows "Наблюдаемость", and `collectTabs` gives the record
// no tab at all. `redesign-observability` finished the move - the page it used
// to render (the sessions view, the Grafana door and the «Снято в этом
// выпуске» panel) is gone, its content lives on the observability page, and the
// notes moved to `docs/frontend.md`. So the record is now only what a redirect
// needs: a path, a name, an order, the destination and the label the tab would
// have carried.
//
// `order` 90 and `labelKey` stay so the record still reads as the stop it used
// to be; `tab.agents` lives in `legacy.*.json` and is read by nothing else.
//
// `blocks: []` (live-dashboard task 17): a redirect reads no board, and the
// shell subscribes `meta.shell` alone.

export const route = {
  path: "/agents",
  name: "agents",
  order: 90,
  redirect: "/observability",
  labelKey: "tab.agents",
  blocks: [],
};
