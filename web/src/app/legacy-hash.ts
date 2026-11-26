// The addresses the legacy page used, folded into the router's spelling.
//
// The old client had no router: a hash named a view (`#tasks`), a task
// (`#tasks/<key>`), a project (`#projects/<repo>`) or one of its specs
// (`#projects/<repo>/spec/<name>`), and the legacy page read them straight off
// `location.hash`. The new client addresses everything through
// `createWebHashHistory`, whose paths begin with a slash - so a bookmark in
// the old spelling has to be rewritten once, **before** the router is
// installed: the router must never see the legacy form, or its first
// navigation would land on the catch-all instead of the bookmark's view.
//
// The rewrite is prefixing, not parsing. `<key>`, `<repo>`, `<name>` and
// `<id>` stay exactly as the old page wrote them, percent-encoding included:
// the legacy page built those hashes with `encodeURIComponent` (a task key
// becomes `#tasks/demo-showcase%2F1.1`), and the router decodes a matched
// param the same way - so a slash inside a task key survives the move, and
// this file never learns what a key is.
//
// Anything the old page would not have understood goes to `overview`: the
// legacy initial logic fell back to `overview` for a hash that named no view
// (`VIEWS.includes(...)` in the legacy page's `state.js`), and the new client
// keeps that promise for old-shaped hashes. Hashes already in the router's own
// spelling (`#/...`) pass through untouched - the router's catch-all owns those.

/** The view names the legacy tab bar knew (the legacy page's `VIEWS`). */
const LEGACY_VIEWS = new Set([
  "overview",
  "tasks",
  "money",
  "telemetry",
  "projects",
  "rules",
  "evals",
  "review",
]);

/** The remainder after `<name>/`, or `null` when the hash is not that shape. */
function afterPrefix(hash: string, name: string): string | null {
  if (!hash.startsWith(`${name}/`)) return null;
  const rest = hash.slice(name.length + 1);
  return rest === "" ? null : rest;
}

/**
 * One hash into the path the router addresses.
 *
 * `raw` is `location.hash` as written (`#tasks/x`, `#/x`, `""`). The return
 * is a path with a leading slash and no `#`, ready for the router - and the
 * same normalisation answers for a bookmark and for a link the app itself
 * wrote, because a new-shaped hash is its own answer.
 */
export function normaliseHash(raw: string): string {
  const bare = raw.replace(/^#+/, "");
  if (bare.startsWith("/")) return bare; // already the router's spelling
  if (bare === "") return "/overview"; // a first visit addresses nothing yet
  const task = afterPrefix(bare, "tasks");
  if (task !== null) return `/tasks/${task}`;
  const session = afterPrefix(bare, "session");
  if (session !== null) return `/session/${session}`;
  // One prefix covers both project shapes: `<repo>` and `<repo>/spec/<name>`
  // keep their inner structure, the router reads it back segment by segment.
  const project = afterPrefix(bare, "projects");
  if (project !== null) return `/projects/${project}`;
  if (LEGACY_VIEWS.has(bare)) return `/${bare}`;
  return "/overview"; // the legacy fallback: a hash naming no view
}

/**
 * Rewrites the address once, before the router is installed.
 *
 * `history.replaceState`, not a hash assignment: repairing a bookmark is not
 * a navigation, and a `hashchange` fired before the router exists would be
 * heard by nobody. Returns the path the router starts from.
 */
export function installNormalisedHash(): string {
  const current = window.location.hash;
  const path = normaliseHash(current);
  if (current !== `#${path}`) window.history.replaceState(null, "", `#${path}`);
  return path;
}
