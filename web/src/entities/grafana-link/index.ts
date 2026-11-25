// `entities/grafana-link` - the links into the stack, and the one address they
// hang off.
//
// A layer above reaches a slice only through this file (`scripts/check-fsd.mjs`,
// DEEP-IMPORT): `links` is pure string building over a base, and
// `useGrafanaBase` is the single place that asks the server for that base.

export { exploreUrl, parseExploreUrl, tokensDashboardUrl, traceQlBySession, traceQlByTask } from "./model/links";
export type { ExploreDatasource, ExploreQuery, ParsedExplore } from "./model/links";

export { resetGrafanaBase, useGrafanaBase } from "./model/useGrafanaBase";
