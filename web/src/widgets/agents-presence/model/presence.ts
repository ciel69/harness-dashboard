// The presence block, read into what the section actually prints.
//
// `summary.presence` is written by `views/presence.py` (`agents-presence` task
// 1): one row per journal session, already ordered by age, then agent, then id,
// and a matrix that was built from those very rows. The renderer therefore
// **sorts nothing and counts nothing** - the order is the block's contract and
// a second reading of it here would be a second answer to one question (R5.2,
// R5.3).
//
// Three readings are deliberate:
//
//   * a missing string (`agent: null`, no `role`) is kept as `null` and printed
//     as the formatter's dash, never invented as "unknown agent";
//   * `ageMinutes: null` is a session with no readable last event, and it stays
//     `null`: zero would be a claim that it just happened (design, "Error
//     handling");
//   * `active` is copied, never derived. The threshold is the block's one rule
//     (D-2), and a renderer that compared `ageMinutes` itself would disagree
//     with it on the first edit.
//
// `repo` already carries the block's own `(catalog)` sentence; it is printed as
// it arrived, not translated or hidden (R2.3).
//
// The block caps its own list (the journal returns every session and the view
// drops the tail), so the reading carries the cap's two facts beside the rows:
// `truncated` says the list is not the whole journal, and `totalSessions` says
// how many sessions the journal held. Both are read defensively: a block that
// answers without them reads as "nothing was truncated", which is exactly what
// an uncapped block is.

import { asArray, asNumber } from "@/entities/app-state";

/** One session, as the section prints it. */
export interface PresenceRowView {
  /** The agent's name, or `null` when the journal never recorded one. */
  agent: string | null;
  role: string | null;
  runtime: string | null;
  /** Every non-empty model of `models_json`, in the journal's order. */
  models: string[];
  /** The project, or the block's `(catalog)` line. */
  repo: string;
  spec: string | null;
  taskKey: string | null;
  /** Whole minutes between the last event and `now`; `null` when unknown. */
  ageMinutes: number | null;
  /** The block's own rule (`age <= thresholdMinutes`), copied as it came. */
  active: boolean;
  /** The journal's separate liveness fact, printed beside `active`. */
  liveness: string | null;
  subagent: boolean;
  parentSessionId: string | null;
}

/** The whole block: the threshold sentence, the rows and the cap's two facts. */
export interface PresenceView {
  thresholdMinutes: number | null;
  rows: PresenceRowView[];
  /** The block dropped the tail of the journal's list, so `rows` is a window. */
  truncated: boolean;
  /** How many sessions the journal held, when the block states it. */
  totalSessions: number | null;
}

/** A non-empty trimmed string, or `null`. */
function textOf(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  return text === "" ? null : text;
}

/** The models cell: a list of non-empty names, whatever the payload held. */
function modelsOf(value: unknown): string[] {
  return asArray(value).flatMap((item) => {
    const text = textOf(item);
    return text === null ? [] : [text];
  });
}

/** A record, or `null` for every other shape (`null`, an array, a string). */
function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/**
 * `summary.presence` as the section reads it.
 *
 * A block that is absent, `null` or of another shape reads as "no rows": the
 * section then prints its empty sentence instead of throwing, which is the
 * shared rule for every block on this board (Requirement 4.5 of
 * `frontend-vue`).
 */
export function presenceViewOf(raw: unknown): PresenceView {
  const block = recordOf(raw);
  const rows = asArray(block?.["rows"]).flatMap((item): PresenceRowView[] => {
    const row = recordOf(item);
    if (row === null) return [];
    return [
      {
        agent: textOf(row["agent"]),
        role: textOf(row["role"]),
        runtime: textOf(row["runtime"]),
        models: modelsOf(row["models"]),
        repo: textOf(row["repo"]) ?? "",
        spec: textOf(row["spec"]),
        taskKey: textOf(row["taskKey"]),
        ageMinutes: asNumber(row["ageMinutes"]),
        active: row["active"] === true,
        liveness: textOf(row["liveness"]),
        subagent: row["subagent"] === true,
        parentSessionId: textOf(row["parentSessionId"]),
      },
    ];
  });
  return {
    thresholdMinutes: asNumber(block?.["thresholdMinutes"]),
    rows,
    truncated: block?.["truncated"] === true || block?.["capped"] === true,
    totalSessions: totalSessionsOf(block),
  };
}

/**
 * The journal's session count, whichever of the block's spellings carries it.
 *
 * The cap is written by a task of its own, so the reader accepts the three
 * names the harness already uses for "the whole list" (`totalSessions` here,
 * plain `total`/`totalRows` elsewhere) instead of guessing at one and printing
 * a truncation note with no number in it.
 */
function totalSessionsOf(block: Record<string, unknown> | null): number | null {
  return (
    asNumber(block?.["totalSessions"]) ??
    asNumber(block?.["total"]) ??
    asNumber(block?.["totalRows"])
  );
}

/**
 * The spec/task segment: both halves when both exist, the one that does when
 * only one does, `null` when neither does.
 *
 * The slash is the design's own spelling («спека/задача»); it is a separator
 * between two data values, not a sentence, so it is not a catalogue key.
 */
export function workLabelOf(row: PresenceRowView): string | null {
  if (row.spec !== null && row.taskKey !== null) return `${row.spec} / ${row.taskKey}`;
  return row.spec ?? row.taskKey;
}
