// The «Сессия» page's public shape: the route record the router collects, and
// the view behind it. As with every page slice, adding this file is what
// registers the route and the tab - no file above `pages/` changes.
//
// The param is optional because the tab's own address is `/session` (the
// strip drops params when it links to a route): a required `:id` would leave
// the tab pointing at a path no route owns, and the catch-all would turn the
// «Сессия» tab into a detour to the overview. The page reads a missing id as
// "nothing is bound" - the sentence the legacy drill-down showed when it had
// no session either.
//
// `nav: false` (redesign-foundation R1.6, decision D-5) takes the page out of
// the navigation and keeps the route: this is a destination a link addresses
// (`#/session/<id>`, from the sessions list `redesign-observability` adds),
// not a stop in the daily round.
//
// `blocks: []` (live-dashboard task 17): the page carries links, not board
// numbers - the two destinations are built from `/api/otel/config` - so the
// shell subscribes `meta.shell` alone and loads no snapshot (requirement 5.7).

export const route = {
  path: "/session/:id?",
  name: "session",
  order: 100,
  nav: false,
  labelKey: "session.tab",
  blocks: [],
};

export { default as component } from "./SessionPage.vue";
