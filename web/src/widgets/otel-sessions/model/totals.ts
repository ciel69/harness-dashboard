// What one instant answer about «Сессии» means: a number, and the split under it.
//
// The panel asks a *set difference of series* (`sessionsInWindowQuery`), so its
// answer is an instant vector: one series per split value, each carrying one
// number - how many sessions started between the window's start and its end.
// There is no time axis to draw here, and drawing one would be a lie: the
// session counter does not move between samples (measured 2026-11-29), so every
// point of a range answer is the same number or zero.
//
// Two rules, both about not inventing a measurement:
//
//   * a series whose value is not finite is not a row - `NaN` from a arithmetic
//     edge is not a count of sessions;
//   * a row prints the value the stack answered, `0` included. A zero on this
//     panel is data ("no subagent session started"), not an absence; the empty
//     sentence is reserved for an answer that carried no series at all.

import type { PromSeries } from "@/shared/api";

/** One line of the split under the figure. */
export interface SessionRow {
  /** The raw label value (`true` / `false` / `""`); the key of `v-for`. */
  key: string;
  /** The number of sessions that started in the window. */
  count: number;
}

/** A finite value of an instant series, or `null` when the stack said nothing. */
function valueOf(item: PromSeries): number | null {
  const raw = item.value?.[1];
  if (raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

/** The moment the answer was taken, in seconds since the epoch, or `null`. */
export function momentOf(series: readonly PromSeries[] | null | undefined): number | null {
  const at = (series ?? [])[0]?.value?.[0];
  return typeof at === "number" && Number.isFinite(at) ? at : null;
}

/**
 * One row per split value, largest first and then by key, so two reads of one
 * window print the same list.
 *
 * `labelKey` is the label the query split by (`is_subagent`); a series without
 * it lands on the empty key, which the panel prints as «без метки» - the
 * producer did start that session, it just did not say what kind it was.
 */
export function sessionRowsOf(
  series: readonly PromSeries[] | null | undefined,
  labelKey: string,
): SessionRow[] {
  const rows: SessionRow[] = [];
  for (const item of series ?? []) {
    const count = valueOf(item);
    if (count === null) continue;
    rows.push({ key: (item.metric?.[labelKey] ?? "").trim(), count });
  }
  return rows.sort((left, right) => {
    if (right.count !== left.count) return right.count - left.count;
    return left.key.localeCompare(right.key);
  });
}

/** The figure: every row added up, or `null` when there was no row at all. */
export function totalOf(rows: readonly SessionRow[]): number | null {
  if (rows.length === 0) return null;
  return rows.reduce((sum, row) => sum + row.count, 0);
}

/**
 * The figure straight from the answer, split or no split.
 *
 * `totalOf` needs rows, and rows need the split label; a catalogue whose
 * session counter carries no split would otherwise print `0` over a real
 * count. This reads the answer itself, which is the same number either way.
 */
export function sumOf(series: readonly PromSeries[] | null | undefined): number | null {
  let total = 0;
  let measured = false;
  for (const item of series ?? []) {
    const value = valueOf(item);
    if (value === null) continue;
    measured = true;
    total += value;
  }
  return measured ? total : null;
}
