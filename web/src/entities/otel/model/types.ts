// The catalog and coverage types, quoted from `design.md` (lines 104-126).
//
// They are declared in one module so `series-map.ts`, `queries.ts` and
// `coverage.ts` do not each re-declare them, and the slice's `index.ts` is the
// only file the layers above import them from.

/** One catalog entry: a measured series and what Prometheus knows about it. */
export interface SeriesEntry {
  /** The metric name, or `null` for `absent-by-design`. */
  name: string | null;
  type: "counter" | "histogram" | "gauge";
  /** Labels a measurement has seen; never a guess. */
  labels: string[];
  /** The label that splits the series by runtime, or `null` when it has none. */
  runtimeLabel: string | null;
  /** The label that splits the series by tool (histograms), or `null`. */
  toolLabel?: string | null;
  /** Whether the series is there, and if not, why. */
  state: "present" | "absent-by-design" | "absent-until-event";
  /** A human reason, required for `absent-by-design`. */
  note?: string;
}

/** The seven fields the catalog carries. */
export type SeriesKey =
  | "cost"
  | "tokens"
  | "toolDuration"
  | "sessionCount"
  | "retryCount"
  | "spanCalls"
  | "ttft";

/** The measured catalog. */
export interface SeriesMap {
  measuredAt: string;
  runtimes: string[];
  series: Record<SeriesKey, SeriesEntry>;
}

/** How a coverage cell reads: measured, empty, not split by runtime, or unreachable. */
export type CoverageCellState = "data" | "no-data" | "not-attributable" | "unavailable";

/** One field-by-runtime cell of the coverage heatmap. */
export interface CoverageCell {
  field: SeriesKey;
  runtime: string;
  state: CoverageCellState;
  /** Points the answer carried for this runtime; only for `data`. */
  series?: number;
}
