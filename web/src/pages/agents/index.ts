// The «Агенты» page: a real page again, not the forward it had become.
//
// `agents-live`/`agents-page` (owner order 2026-11-30) turned this record back
// into a view. `redesign-foundation` R11.6 had made it a redirect
// (`#/agents` -> `/observability`), and with it `collectTabs` gave the record no
// tab at all; the data the page needed (who works now, how productive a role
// is) was already on the board in two blocks that nothing drew.
//
// Two things are deliberate here and both are the spec's (D-2, D-3):
//
//   * **the component export is what makes the route exist.** `collectRoutes`
//     drops a non-redirect page without a component (`router.ts:196-197`), and
//     `#/agents` would fall into the catch-all `/overview` (`:174-179`);
//   * **the group is `telemetry`, not a new one.** It is one of the four
//     `NavGroupKey` values, and `observability` (order 80) is already in it, so
//     order 90 puts the tab immediately after it without moving a neighbour.
//
// `tab.agents` stays in `shared/i18n/legacy.{ru,en}.json` (D-4): the legacy
// table is registered into the same live dictionary as every slice catalogue
// (`app/i18n-register.ts:41-56`), so a second home for one sentence would only
// give `i18n-keys`/`i18n-parity` a way to disagree with itself.
//
// The two blocks are the page's whole data declaration: `agents.summary`
// carries `summary.agents` (the role aggregate, owned by `metrics-sections`),
// `agents.presence` carries `summary.presence` (the session rows and the
// agent x project matrix, owned by `agents-presence`). The shell subscribes
// them on `/api/live`; the page has no `fetch` and no timer of its own.

/** The two blocks the page draws, in registry order. */
export const AGENTS_BLOCKS = ["agents.summary", "agents.presence"] as const;

export const route = {
  path: "/agents",
  name: "agents",
  /** Tab position: after `observability` (80), before `session` (100). */
  order: 90,
  group: "telemetry",
  labelKey: "tab.agents",
  blocks: [...AGENTS_BLOCKS],
};

export { default as component } from "./AgentsPage.vue";
export { default as AgentsPage } from "./AgentsPage.vue";
