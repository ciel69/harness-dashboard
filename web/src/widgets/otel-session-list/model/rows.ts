// The rows of «Список сессий»: one line per session that **started** in the
// window.
//
// The list used to read `sum by (session_id) (increase(<counter>[90s]))` and
// summed that over the window; measured 2026-11-29, each session's counter is
// created at `1` and never increments, so every one of 112 series summed to
// zero and the panel printed "no sessions" over 56 that had started.
//
// The counter itself answers the question the list asks. One series per
// session, present from the moment it starts, so **the first sample of the
// series inside the window is the session's start**: a series whose first
// sample is the window's own first step existed before the window and did not
// start here, and every series whose first sample comes later appeared while
// the window was open. That is the row.
//
// The start is a *scrape* boundary, not an instant: the viewer prints it as a
// clock («15:26») and the panel says the value is the first sample, not the
// session's first millisecond.

/** One printed line of the list. */
export interface SessionRow {
  /** A stable key for `v-for`: the id, or `"unlabeled"` for the id-less line. */
  key: string;
  /** The raw id; the empty string for the line without a label. */
  id: string;
  /** What the cell prints: the id, or the «без метки» sentence. */
  label: string;
  /** The first sample of this session, in seconds since the epoch. */
  startedAt: number;
  /** The door, or `null` when an empty id must not become one. */
  href: string | null;
}

/** A point the stack actually measured: a finite stamp and a readable value. */
function realPoints(values: Array<[number, string]> | undefined): Array<[number, string]> {
  return (values ?? []).filter(([ts, raw]) => {
    if (!Number.isFinite(ts) || raw === "" || raw === null || raw === undefined) return false;
    return Number.isFinite(Number(raw));
  });
}

/**
 * How many sessions started inside the window, before the table's cap.
 *
 * The list prints a dozen rows and says «строк: 12 из 49»: the sessions panel
 * above already states the total, and a hundred hashes in a panel turn a page
 * into a log dump rather than a dashboard.
 */
export function startedCountOf(
  series: readonly { metric?: Record<string, string>; values?: Array<[number, string]> }[],
  windowStartSec: number,
): number {
  return series.filter((item) => {
    const points = realPoints(item.values);
    return points.length > 0 && firstStampOf(points) > windowStartSec;
  }).length;
}

/** The earliest stamp of a series' readable points. */
function firstStampOf(points: readonly [number, string][]): number {
  return points.reduce((earliest, [ts]) => (ts < earliest ? ts : earliest), points[0]![0]);
}

/**
 * Rows from a matrix answer: one per session that started inside the window,
 * newest first, capped at the limit.
 *
 * A series with no readable point is not a row - there is no start to print.
 * Everything whose `session_id` is missing or empty collapses into one line
 * that is not a link: `#/session/` has no session behind it.
 */
export function sessionRowsOf(
  series: readonly { metric?: Record<string, string>; values?: Array<[number, string]> }[],
  windowStartSec: number,
  unlabeledText: string,
  limit: number,
): SessionRow[] {
  const rows: SessionRow[] = [];
  for (const item of series) {
    const points = realPoints(item.values);
    if (points.length === 0) continue;
    // Sorted by stamp, so `points[0]` is the earliest sample the window shows.
    const startedAt = firstStampOf(points);
    // The series was already there at the window's first step: it started
    // before this window, and a reader asking "what began in the last 6 h"
    // does not want it in the list.
    if (startedAt <= windowStartSec) continue;
    const id = (item.metric?.session_id ?? "").trim();
    rows.push({
      key: id === "" ? "unlabeled" : id,
      id,
      label: id === "" ? unlabeledText : id,
      startedAt,
      href: id === "" ? null : `#/session/${encodeURIComponent(id)}`,
    });
  }
  return rows
    .sort((left, right) => {
      if (right.startedAt !== left.startedAt) return right.startedAt - left.startedAt;
      return left.id.localeCompare(right.id);
    })
    .slice(0, limit);
}
