// The panel's answer, computed from the catalog alone (R1, D-6): how many
// fields the panel carries, how many split by runtime, how many do not, and how
// many the OTel producer does not carry at all.
//
// The order of the checks is an invariant, not a style: `name === null` is
// tested first, so a catalog entry carrying both marks lands in `absent` only -
// a query is not built for it (`coverageQueries` returns `null` by the same
// rule), and the three groups therefore always sum to the field count.
//
// The module is the one place where the runtime label is glued into a display
// string: `runtimeLabelsText` is `runtimeLabels.join(", ")`, computed once, so
// `missingLabel` and `labelsTitle` substitute the same ready field (R1.5).

import { seriesKeys } from "@/entities/otel";
import type { SeriesKey, SeriesMap } from "@/entities/otel";

export type CoverageAnswer = {
  /** Every field the panel carries, in catalog order. */
  fields: SeriesKey[];
  /** Has a name and a runtime label: a query exists. */
  attributable: SeriesKey[];
  /** Has a name but no runtime label: the cell reads "not attributable". */
  notAttributable: SeriesKey[];
  /** Has no name: no series in OTel, and no query at all. */
  absent: SeriesKey[];
  /** The unique non-empty runtime labels, in the order they appear. */
  runtimeLabels: string[];
  /** Those labels joined with `", "` - one glue for the whole panel (R1.5). */
  runtimeLabelsText: string;
};

/** The panel's answer, derived from the catalog and never from literals. */
export function coverageAnswerOf(map: SeriesMap): CoverageAnswer {
  const fields: SeriesKey[] = [];
  const attributable: SeriesKey[] = [];
  const notAttributable: SeriesKey[] = [];
  const absent: SeriesKey[] = [];
  const runtimeLabels: string[] = [];

  for (const key of seriesKeys) {
    const entry = map.series?.[key];
    if (entry === undefined) continue;
    fields.push(key);

    if (entry.name === null) {
      absent.push(key);
      continue;
    }
    const runtimeLabel = entry.runtimeLabel ?? null;
    if (runtimeLabel === null) {
      notAttributable.push(key);
      continue;
    }

    attributable.push(key);
    if (runtimeLabel !== "" && !runtimeLabels.includes(runtimeLabel)) {
      runtimeLabels.push(runtimeLabel);
    }
  }

  return {
    fields,
    attributable,
    notAttributable,
    absent,
    runtimeLabels,
    runtimeLabelsText: runtimeLabels.join(", "),
  };
}
