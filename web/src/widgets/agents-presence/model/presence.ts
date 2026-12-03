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
//
// Two row shapes, one reader (`harness-in-vm` R4.3, R4.6). In the container
// mode the block's rows are **terminals of a presence snapshot**: a handle, a
// title, `ageSeconds` and the block's own `confirmed`/`dispatchKnown` verdicts.
// The host mode's block has journal sessions with `ageMinutes`/`active`. A row
// that carries the snapshot's `confirmed` is read as a terminal and everything
// else as a session, so the page prints whichever shape the block sent, and a
// block that sends both prints both - the terminal table first.
//
// Nothing here derives a verdict. `confirmed` is `ageSeconds <= TTL` where the
// block computes it, and `dispatchKnown` is the journal's answer; a renderer
// that recomputed either would disagree with the block on the first edit, and
// a guessed dispatch link is the one error R4.6 names.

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

/**
 * One terminal of the presence snapshot.
 *
 * `harness-in-vm` R4.3 changes what the block's rows mean in the container
 * mode: a terminal is a **snapshot with a TTL**, not a process that answered.
 * The snapshot names a terminal, the block says how old that naming is, and
 * `confirmed` is the block's one verdict (`ageSeconds <= TTL`) - copied, never
 * derived here, for the same reason `active` is.
 *
 * `dispatchKnown` is the block's other verdict, checked against the journal:
 * `false` means the terminal may not be tied to a dispatch at all, so the row
 * prints no dispatch link (R4.6). It is `false` unless the block says `true`:
 * an untrusted link is worse than no link.
 */
export interface TerminalRowView {
  handle: string | null;
  /** The terminal's title - the identity a reader recognises, and the cell. */
  title: string | null;
  status: string | null;
  source: string | null;
  /** Whole seconds since the snapshot named this terminal; `null` unknown. */
  ageSeconds: number | null;
  /** The block's own TTL verdict (`ageSeconds <= TTL`), copied as it came. */
  confirmed: boolean;
  dispatchId: string | null;
  /** Whether the block tied this terminal to a dispatch in the journal. */
  dispatchKnown: boolean;
  lastOutputAt: string | null;
}

/** The whole block: the threshold sentence, the rows and the cap's two facts. */
export interface PresenceView {
  thresholdMinutes: number | null;
  rows: PresenceRowView[];
  /**
   * The presence snapshot's terminals, when the block carries one.
   *
   * A block that sends these answers "who is confirmed alive right now"; a
   * block that sends `rows` and no snapshot is the host mode, where the journal
   * sessions are the whole answer. The widget reads both shapes and prints the
   * one it was given (see `AgentsPresence.vue`).
   */
  terminals: TerminalRowView[];
  /** The TTL the block applied, in seconds; `null` when it states none. */
  ttlSeconds: number | null;
  /**
   * Whether a snapshot was read at all.
   *
   * `false` is the third state of R4.3: the block is empty **and** no snapshot
   * ever arrived, which the page must call «присутствие не настроено» - never
   * "there are no agents". `true` with zero terminals is a snapshot that named
   * nobody, which is a fact of its own.
   */
  snapshotPresent: boolean;
  /**
   * Whether the block answered as a journal list at all: it carried `rows`
   * (even an empty array), a `matrix`, or the `thresholdMinutes` its rows are
   * judged by.
   *
   * This is the fact that separates «журнал пуст» from «присутствие не
   * настроено». An empty `rows` array is the journal answering "no session" - a
   * measurement the block made. A block carrying none of the three answered
   * nothing at all, so nothing was observed and the page must not claim a result
   * (R4.3).
   */
  journalAnswered: boolean;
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
  const terminals: TerminalRowView[] = [];
  const rows = asArray(block?.["rows"]).flatMap((item): PresenceRowView[] => {
    const row = recordOf(item);
    if (row === null) return [];
    // One row shape per row: a row that carries the snapshot's verdict is a
    // terminal, everything else is a journal session. The block may keep the
    // two apart (`terminals` beside `rows`) or merge them into `rows`; the
    // reader accepts both and never prints one as the other.
    if (typeof row["confirmed"] === "boolean") {
      terminals.push(terminalOf(row));
      return [];
    }
    return [sessionOf(row)];
  });
  for (const item of asArray(block?.["terminals"])) {
    const row = recordOf(item);
    if (row !== null) terminals.push(terminalOf(row));
  }
  return {
    thresholdMinutes: asNumber(block?.["thresholdMinutes"]),
    rows,
    terminals,
    ttlSeconds: asNumber(block?.["ttlSeconds"]),
    snapshotPresent: snapshotPresentOf(block, terminals),
    journalAnswered: journalAnsweredOf(block),
    truncated: block?.["truncated"] === true || block?.["capped"] === true,
    totalSessions: totalSessionsOf(block),
  };
}

/** One journal session, as the sessions table prints it. */
function sessionOf(row: Record<string, unknown>): PresenceRowView {
  return {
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
  };
}

/** One terminal of the snapshot, as the presence table prints it. */
function terminalOf(row: Record<string, unknown>): TerminalRowView {
  return {
    handle: textOf(row["handle"]),
    title: textOf(row["title"]),
    status: textOf(row["status"]),
    source: textOf(row["source"]),
    ageSeconds: asNumber(row["ageSeconds"]),
    confirmed: row["confirmed"] === true,
    // The backend writes the snapshot's columns in snake_case (`terminals.py`)
    // and the block's own spelling is camelCase (`design.md`'s table); both are
    // read, because a join between the two is exactly where the name changes.
    dispatchId: textOf(row["dispatchId"]) ?? textOf(row["dispatch_id"]),
    dispatchKnown: row["dispatchKnown"] === true || row["dispatch_known"] === true,
    lastOutputAt: textOf(row["lastOutputAt"]) ?? textOf(row["last_output_at"]),
  };
}

/**
 * Whether the block carries a snapshot at all.
 *
 * The block spells this in whichever of four ways its builder chose, and the
 * difference matters only in one place - an empty block must say «присутствие
 * не настроено» rather than "there are no agents" (R4.3). `terminals: null` is
 * `terminals.rows()`'s own "the table could not be read", so it counts as no
 * snapshot; `terminals: []` is a snapshot that read and named nobody.
 */
function snapshotPresentOf(
  block: Record<string, unknown> | null,
  terminals: TerminalRowView[],
): boolean {
  if (block === null) return false;
  const declared = block["snapshot"] ?? block["hasSnapshot"];
  if (declared === false) return false;
  if (block["terminals"] === null) return false;
  if (Array.isArray(block["terminals"])) return true;
  if (declared === true) return true;
  if (terminals.length > 0) return true;
  if (asNumber(block["ttlSeconds"]) !== null) return true;
  return typeof block["snapshotAt"] === "string" || typeof block["receivedAt"] === "string";
}

/**
 * Whether the block answered as a journal list at all.
 *
 * The host mode's block is built from the journal and always names what it was
 * judged by: `rows` (possibly empty), a `matrix`, or `thresholdMinutes`. An
 * empty `rows` array is therefore an answer - "the journal held no session" -
 * and must not be read as "nobody configured presence". A block carrying none
 * of the three answered nothing, and the page says so instead of inventing an
 * observation (R4.3).
 */
function journalAnsweredOf(block: Record<string, unknown> | null): boolean {
  if (block === null) return false;
  return (
    Array.isArray(block["rows"]) ||
    Array.isArray(block["matrix"]) ||
    asNumber(block["thresholdMinutes"]) !== null
  );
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

/**
 * The TraceQL predicate that finds one dispatch's spans in Tempo.
 *
 * The one escaped grammar the trace link shares with `entities/grafana-link`'s
 * `traceQlByTask`/`traceQlBySession`: the attribute path is unprefixed
 * (`.harness.dispatch_id`, a resource attribute - see that module's measured
 * note), and the value is backslash-escaped so a quote cannot end the literal.
 * It lives here and not in the entity because `grafana-link` owns tasks and
 * sessions, and widening another slice for one predicate would be a second
 * owner of the same grammar.
 */
export function traceQlByDispatch(dispatchId: string): string {
  return `{ .harness.dispatch_id = "${dispatchId.replace(/[\\"]/g, "\\$&")}" }`;
}
