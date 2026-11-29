// The series catalog, as the entity sees it.
//
// R6.4 makes the catalog the only source of a metric name in `web/src`: a
// query builder here never spells a name as a literal, it reads one from this
// map. `ops/otel/series-map.json` is produced by measurement
// (`scripts/otel-series-probe.py --write`), so importing it is what keeps the
// client honest - a name that is not in the file cannot be reached.
//
// The file is typed as `SeriesMap` at the import site rather than merely
// asserted: `resolveJsonModule` gives it a literal type, and the annotation
// makes a drifting catalog a compile error instead of a silent `undefined`.

import raw from "@ops/otel/series-map.json";

import type { SeriesEntry, SeriesKey, SeriesMap } from "./types";

/** The measured catalog, exactly as `ops/otel/series-map.json` holds it. */
export const seriesMap: SeriesMap = raw as SeriesMap;

/** Every field the catalog knows, in display order. */
export const seriesKeys: readonly SeriesKey[] = [
  "cost",
  "tokens",
  "toolDuration",
  "sessionCount",
  "retryCount",
  "spanCalls",
  "ttft",
];

/** One entry, or a throw naming the field when the catalog is incomplete. */
export function entryOf(map: SeriesMap, key: SeriesKey): SeriesEntry {
  const entry = map.series?.[key];
  if (entry === undefined) {
    throw new Error(`series-map: no "${key}" entry in the catalog`);
  }
  return entry;
}

export type { SeriesEntry, SeriesKey, SeriesMap };
