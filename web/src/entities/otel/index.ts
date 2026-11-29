// `entities/otel` - the catalogs and the query strings the OTel views read.
//
// This file is the slice's only public API: a layer above reaches it as
// `entities/otel`, never `entities/otel/model/...` (R2.4).
//
// The slice holds no network calls (those are `shared/api`) and no rendering
// (that is `widgets/*`). It answers two questions: "what query does this view
// ask Prometheus" (`queries.ts`) and "what does this catalog entry and this
// answer mean for a coverage cell" (`coverage.ts`).

// The catalog and its types (re-exported through `series-map.ts`, the module
// that owns the measured file).
export { entryOf, seriesKeys, seriesMap } from "./model/series-map";
export type { CoverageCell, CoverageCellState } from "./model/types";
export type { SeriesEntry, SeriesKey, SeriesMap } from "./model/series-map";

// PromQL builders.
export {
  SESSION_SPLIT_LABEL,
  costQuery,
  coverageQueries,
  liveSessionsQuery,
  retriesInWindowQuery,
  retriesTotalQuery,
  sessionListQuery,
  sessionsInWindowQuery,
  tokensByTypeQuery,
  toolLatencyByToolQuery,
  toolLatencyQuery,
  ttftQuery,
} from "./model/queries";

// Coverage state.
export {
  cellState,
  coverageCell,
  cutRows,
  isOutsideCatalog,
  isUnlabeled,
  isUnavailableError,
} from "./model/coverage";
export type { CoverageCutRow } from "./model/coverage";
