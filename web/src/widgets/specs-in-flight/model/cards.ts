// The `specs.in-flight` card model: the block's payload in, ready strings out.
//
// The slice is thin on purpose (`design.md` D-1): every decision about what a
// card says lives here, and `SpecsInFlight.vue` only lays the strings out. The
// reason is testability as much as taste - the page streams four widgets, and a
// card that answers a real question ("how far along", "which stage has no
// evidence", "who is running", "what is stuck") deserves a test that does not
// mount anything.
//
// Three rules keep this model honest:
//
//   * **Nothing is computed that the block already answered.** `cards`,
//     `stages`, `worker`, `stuck`, `idle` and `closedLast24h` are rendered as
//     they arrive; a missing field is printed, never inferred from a sibling
//     (`stuck` does not make a card look busy, `worker: null` does not mean
//     "stuck"). The one arithmetic here is "how many rows did I get", and it is
//     formatted, not summed.
//   * **Numbers go through the project formatter** (`exactNum`, R3.1): a count,
//     a minute span and a gap figure all print the separator and the dash the
//     rest of the board prints, so `52543` cannot appear here.
//   * **A missing stage is still printed.** The block guarantees four stages and
//     the six states of `missing`/`gaps`/`proven`; a payload that lost one is
//     shown as "not recorded" rather than dropped, because a bar with a segment
//     missing would read as a shorter, completed one.
//
// Two shapes are built here rather than in the component, because both are
// sentences: `standing` (the stage the spec stands on) and `groups` (the project
// runs the board is read in, owner order 01.12.2026).
//
// Texts come from the slice's own catalogue and are resolved through `t`, so a
// language switch re-renders the card without this module holding a copy of any
// sentence.

import { t } from "@/shared/i18n";
import { DASH, exactNum, localDateTime } from "@/shared/lib";

/** The three states a stage can carry (`sif-block` R1.3). */
export type StageState = "proven" | "missing" | "gaps";

/**
 * The four states one work-unit mark can carry (owner rule, 01.12.2026).
 *
 * A mark is a *task*, not a stage: `done` (`[x]`), `active` (`[~]`), `blocked`
 * (a stuck dispatch the block counted for this spec) and `open` (neither).
 * The card's counters are the only evidence the block publishes - it sends no
 * per-task rows - so a mark answers with its state and the spec's live run, and
 * never claims to know which numbered task it is.
 */
export type MarkState = "done" | "active" | "blocked" | "open";

/** One mark of the task bar: one task, its own state and its own detail. */
export interface MarkView {
  /** `done-2` - unique inside the card. */
  key: string;
  state: MarkState;
  /** "done 2 of 5" - which slice of one state this mark stands for. */
  ordinal: string;
  /**
   * Everything the mark answers on hover or focus, one sentence: the six facts
   * the owner's rule names (task number, task title, state, worker role and
   * model, minutes, last gate verdict), each either answered or explicitly said
   * to be missing.
   */
  caption: string;
}

/** One segment of the progress bar: its label, its state and the state's words. */
export interface StageView {
  /** The stage id the payload uses: `written` / `gate` / `waves` / `converge`. */
  id: string;
  /** The stage's name, from the catalogue ("gate", "converge"). */
  label: string;
  state: StageState;
  /** What the stage says now: "passed", "not recorded", a verdict, a gap count. */
  text: string;
  /** The full text for a clamped line; empty when nothing was clamped. */
  title: string;
  /** "gate: not recorded" - the segment's tooltip and, for one of them, the card's line. */
  caption: string;
}

/**
 * The stage a spec is standing on: the first one that has not passed, in words.
 *
 * `state` is the stage's own state, or `done` when nothing is left in front of
 * the spec. The bar already shows the same fact as fill; this is the sentence
 * the fill cannot say ("gate: CHANGES REQUESTED").
 */
export interface StandingView {
  state: StageState | "done";
  text: string;
}

/** One card of the board, every value already a string. */
export interface CardView {
  /** `repo/spec` - the `v-for` key. */
  key: string;
  spec: string;
  repo: string;
  mode: string;
  /** `done / total`, each through `exactNum` - the count beside the bar. */
  progress: string;
  wave: string;
  /** The bar's four segments, in stage order. */
  stages: StageView[];
  /** One mark per task, in state order: done, in progress, blocked, not started. */
  marks: MarkView[];
  /** The task bar as one sentence, for a reader who cannot see it. */
  marksLabel: string;
  /** Whether the block still counts this spec as work (its own R1.1 membership). */
  active: boolean;
  /** The sentence under the bar: the stage the spec is standing on. */
  standing: StandingView;
  /** The bar as one sentence, for a screen reader. */
  barLabel: string;
  /** The live run's sentence, or `null` when nothing is running. */
  worker: string | null;
  /** "n more running", or `""` when this is the only run. */
  others: string;
  /** "last event M min ago" when no run is live; `""` when one is. */
  idle: string;
  /** "idle", when the block's own flag says the spec is idle; else `""`. */
  idleTag: string;
  /** "stuck N, oldest M min", or `null` when nothing is stuck. */
  stuck: string | null;
  /** The value the table filters `specName` by. */
  specKey: string;
  /** The value the table filters `repo` by. */
  repoKey: string;
  /** The open button's tooltip: which spec the click filters to. */
  title: string;
}

/**
 * One project's run of cards.
 *
 * The board reports across repositories, so it is read one project at a time
 * (owner order, 01.12.2026): a group heading names the project and the cards
 * under it are that project's alone - never one flat run of specs from six
 * repositories.
 */
export interface CardGroup {
  /** The project as the block spelled it; the dash when it named none. */
  repo: string;
  /** The value the table filters `repo` by. */
  repoKey: string;
  /** How many specs of this project are on the board, through the formatter. */
  count: string;
  /** What that figure counts, for the heading's tooltip. */
  title: string;
  /** Every active card of the project, in the block's order. */
  cards: CardView[];
  /** The first `GROUP_CAP` of them: what the group draws while it is folded. */
  shown: CardView[];
  /** "show 4 more", or `""` when the project fits under the cap. */
  more: string;
}

/** One row of `closedLast24h`, already assembled. */
export interface ClosedView {
  key: string;
  /** "repo · spec · date", with the formatter's dash for a missing part. */
  text: string;
  /** "converged" or "not converged". */
  state: string;
  converged: boolean;
}

/** The whole board: cards, their projects, and the day's closures. */
export interface BoardView {
  cards: CardView[];
  /** The same cards, one run per repository, in the order the block sorted them. */
  groups: CardGroup[];
  /** "N in flight", N through the formatter. */
  count: string;
  /** The number of closed rows, through the formatter (a zero is a count). */
  closedCount: string;
  closed: ClosedView[];
  /** No card has work in flight: the page prints one line, not an empty frame. */
  empty: boolean;
}

/** The four technical stages, in order, and the key each name lives under. */
const STAGES: ReadonlyArray<{ id: string; label: string }> = [
  { id: "written", label: "sif.stage.written" },
  { id: "gate", label: "sif.stage.gate" },
  { id: "waves", label: "sif.stage.waves" },
  { id: "converge", label: "sif.stage.converge" },
];

/** A record, or `null`: a block of the wrong shape is no block at all. */
function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A trimmed non-empty string, or `""`. */
function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

/** A finite number, or `null` - absence is not a measurement of zero. */
function count(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** A number through the formatter: its grouping, and its dash when missing. */
function numberText(value: unknown): string {
  return exactNum(count(value));
}

/** A list of `{id, state, gaps}` records, keyed by id; an unreadable one is skipped. */
function stagesById(raw: unknown): Map<string, Record<string, unknown>> {
  const lookup = new Map<string, Record<string, unknown>>();
  if (!Array.isArray(raw)) return lookup;
  for (const item of raw) {
    const entry = record(item);
    const id = entry === null ? "" : text(entry["id"]);
    if (entry !== null && id !== "") lookup.set(id, entry);
  }
  return lookup;
}

/** `proven` / `gaps` are read; anything else - including no stage at all - is `missing`. */
function stateOf(value: unknown): StageState {
  return value === "proven" || value === "gaps" ? value : "missing";
}

/**
 * What one stage says now.
 *
 * `gaps` is two different words in the contract: a *state* ("a record exists and
 * it does not approve") and, for `converge` only, a *number* ("GAPS 4"). The
 * gate's own words are its verdict text; the converge stage prefers its count
 * and falls back to the text it was given.
 */
function stageText(
  id: string,
  state: StageState,
  entry: Record<string, unknown> | undefined,
  verdicts: Record<string, unknown>,
): string {
  if (state === "missing") return t("sif.stage.missing");
  if (state === "proven") return t("sif.stage.proven");
  if (id === "converge") {
    const gaps = count(entry?.["gaps"]);
    if (gaps !== null && gaps > 0) return t("sif.stage.found", { n: numberText(gaps) });
  }
  const verdict = text(verdicts[id === "gate" ? "gate" : "converge"]);
  return verdict === "" ? t("sif.stage.notApproved") : verdict;
}

/** The four stages, always four: a short payload prints the rest as `missing`. */
function stagesOf(raw: unknown, verdicts: Record<string, unknown>): StageView[] {
  const given = stagesById(raw);
  return STAGES.map(({ id, label }) => {
    const entry = given.get(id);
    const state = stateOf(entry?.["state"]);
    const text = stageText(id, state, entry, verdicts);
    const name = t(label);
    return {
      id,
      label: name,
      state,
      text,
      /* Only the state's own words are clamped by the stylesheet; the label and
         "passed" need no tooltip. */
      title: state === "gaps" ? text : "",
      /* The segment's tooltip and the card's line share one spelling, so the bar
         and the sentence under it cannot drift apart. */
      caption: t("sif.stage.standing", { stage: name, text }),
    };
  });
}

/** How many marks one state contributes, read from the card's own counters. */
interface MarkCounts {
  done: number;
  active: number;
  blocked: number;
  open: number;
  total: number;
  /** Whether the block published a task count at all: no count is no bar. */
  known: boolean;
}

/** A whole number inside a range; a broken counter never draws a negative mark. */
function whole(value: number, low: number, high: number): number {
  return Math.min(Math.max(Math.trunc(value), low), high);
}

/**
 * The task population of a card, split by state.
 *
 * The block publishes counters, not rows (`sif-block` R1.5): `done` is `[x]`,
 * `inProgress` is `[~]`, `stuck.count` is what the stall view found for this
 * spec, and the rest is not started. Each counter is clamped so a payload that
 * disagrees with itself (a `done` past `total`) can never draw more marks than
 * the spec has tasks.
 */
function markCounts(card: Record<string, unknown>): MarkCounts {
  const published = count(card["total"]);
  const total = Math.max(0, Math.trunc(published ?? 0));
  /* The live work is reserved first: a spec the journal marked `[x]` and a live
     dispatch on the same task is inconsistent data, and the one fact that must
     never be hidden by that inconsistency is "something is running now". */
  const active = whole(count(card["inProgress"]) ?? 0, 0, total);
  const done = whole(count(card["done"]) ?? 0, 0, total - active);
  const stuck = record(card["stuck"]);
  const blocked = whole(count(stuck?.["count"]) ?? 0, 0, total - active - done);
  return {
    done,
    active,
    blocked,
    open: total - done - active - blocked,
    total,
    known: published !== null,
  };
}

/** The four states in the order the bar draws them: the frontier sits mid-track. */
const MARK_STATES: ReadonlyArray<{ state: MarkState; label: string }> = [
  { state: "done", label: "sif.mark.done" },
  { state: "active", label: "sif.mark.active" },
  { state: "blocked", label: "sif.mark.blocked" },
  { state: "open", label: "sif.mark.open" },
];

/** Everything a mark can say besides its own state, already in words. */
interface MarkDetail {
  /** "worker: backend · deepseek-v4.1-flash · on task 2", or why there is none. */
  worker: string;
  /** The minutes the payload has, labelled as the span it really is. */
  minutes: string;
  /** "gate: CHANGES REQUESTED" - the gate's own words, or "gate: not recorded". */
  gate: string;
  /** The hang the stall view found; drawn on a blocked mark, `null` otherwise. */
  stuck: string | null;
}

/**
 * The worker a mark names: its role and its model - the two facts the owner's
 * rule asks of a mark - plus the task the run is on, when the block names one.
 *
 * "Nothing is running" is said out loud, never left out: a field a reader cannot
 * see is a field they cannot tell from an empty one.
 */
function workerPart(worker: Record<string, unknown> | null): string {
  if (worker === null) return t("sif.mark.workerNone");
  const parts: string[] = [];
  const role = text(worker["role"]) || text(worker["agent"]);
  if (role !== "") parts.push(role);
  const model = text(worker["model"]);
  if (model !== "") parts.push(model);
  const task = count(worker["taskNum"]);
  if (task !== null) parts.push(t("sif.mark.onTask", { n: numberText(task) }));
  return parts.length === 0
    ? t("sif.mark.workerUnknown")
    : t("sif.mark.worker", { worker: parts.join(" \u00b7 ") });
}

/**
 * The minutes a mark can honestly print.
 *
 * The block publishes no per-task minutes (`sif-block` R1.5), so a mark never
 * calls the spec's span "the task's minutes": it prints the span it has and
 * labels it - the live run's own minutes, or the spec's idle span - and says
 * "not recorded" when there is neither.
 */
function minutesPart(worker: Record<string, unknown> | null, idle: Record<string, unknown>): string {
  const minutes = count(worker === null ? idle["minutes"] : worker["minutes"]);
  if (minutes === null) return t("sif.mark.minutesUnknown");
  return worker === null
    ? t("sif.mark.minutesIdle", { m: numberText(minutes) })
    : t("sif.mark.minutesRun", { m: numberText(minutes) });
}

/**
 * One mark per task, each carrying its own detail.
 *
 * The owner's rule asks a mark to answer six things on hover or focus: the
 * task's number, its title, its state, the worker's role and model, the minutes
 * on it and the gate's last verdict (owner rule, 01.12.2026). The block publishes
 * counters, not rows (`sif-block` R1.5), so the mark's own number and title
 * cannot be answered from a card - and the mark says *that* rather than dropping
 * the field: a reader can tell "not recorded" from a value, and cannot tell a
 * missing field from an empty one.
 *
 * The run, the span and the gate are the spec's own answers, repeated on every
 * mark of the card because the block names no task: a mark says what it *is*
 * ("done 2 of 5") plus what the spec is doing (the live dispatch, or the quiet
 * line - and, for a blocked mark, the hang the stall view found) and what its
 * gate said last. A blocked mark shows the hang rather than the run, because that
 * is the fact a reader chasing it needs.
 */
function marksOf(counts: MarkCounts, detail: MarkDetail): MarkView[] {
  const task = t("sif.mark.task");
  const marks: MarkView[] = [];
  for (const { state, label } of MARK_STATES) {
    const size = counts[state];
    for (let index = 1; index <= size; index += 1) {
      const ordinal = t("sif.mark.count", {
        state: t(label),
        n: exactNum(index),
        m: exactNum(size),
      });
      marks.push({
        key: `${state}-${index}`,
        state,
        ordinal,
        caption: [
          task,
          ordinal,
          detail.worker,
          detail.minutes,
          detail.gate,
          state === "blocked" ? (detail.stuck ?? "") : "",
        ]
          .filter((part) => part !== "")
          .join(" \u00b7 "),
      });
    }
  }
  return marks;
}

/** The task bar as one sentence: every state with its count, zeros included. */
function marksLabelOf(counts: MarkCounts): string {
  if (!counts.known) return t("sif.bar.marksUnknown");
  return t("sif.bar.marks", {
    done: exactNum(counts.done),
    total: exactNum(counts.total),
    active: exactNum(counts.active),
    blocked: exactNum(counts.blocked),
    open: exactNum(counts.open),
  });
}

/**
 * The stage the spec is standing on: the first one without evidence, or the
 * sentence that says there is nothing left in front of it.
 *
 * This is the line the bar cannot draw: fill says "how much", the words say
 * *where* and *why* it stopped ("gate: CHANGES REQUESTED").
 */
function standingOf(stages: StageView[]): StandingView {
  const stalled = stages.find((stage) => stage.state !== "proven");
  return stalled === undefined
    ? { state: "done", text: t("sif.stage.allPassed") }
    : { state: stalled.state, text: stalled.caption };
}

/** The bar as one sentence - all four stages with their words, for a reader who cannot see it. */
function barLabelOf(stages: StageView[]): string {
  return t("sif.bar.summary", { stages: stages.map((stage) => stage.caption).join(" \u00b7 ") });
}

/** "wave N", or the sentence that says the graph could not place it. */
function waveOf(raw: unknown): string {
  const wave = record(raw);
  const id = wave === null ? null : count(wave["id"]);
  return id === null ? t("sif.waveUnknown") : t("sif.wave", { n: numberText(id) });
}

/** The live run: "agent · role · runtime · model · task N · running M min". */
function workerLine(worker: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const field of ["agent", "role", "runtime", "model"]) {
    const part = text(worker[field]);
    if (part !== "") parts.push(part);
  }
  const task = count(worker["taskNum"]);
  if (task !== null) parts.push(t("sif.worker.task", { n: numberText(task) }));
  const minutes = count(worker["minutes"]);
  if (minutes !== null) parts.push(t("sif.worker.running", { m: numberText(minutes) }));
  return parts.length === 0 ? t("sif.worker.live") : parts.join(" \u00b7 ");
}

/** "n more running", or `""` when this is the only live dispatch. */
function othersLine(worker: Record<string, unknown>): string {
  const others = count(worker["others"]);
  return others !== null && others > 0 ? t("sif.worker.others", { n: numberText(others) }) : "";
}

/** The quiet line: how long ago the spec last moved, and whether it is idle. */
function idleLine(idle: Record<string, unknown>): string {
  const minutes = count(idle["minutes"]);
  return minutes === null ? t("sif.worker.noEvent") : t("sif.worker.last", { m: numberText(minutes) });
}

/** "stuck N, oldest M min", or `null` when the block says nothing is stuck. */
function stuckLine(raw: unknown): string | null {
  const stuck = record(raw);
  if (stuck === null) return null;
  const cards = count(stuck["count"]);
  const oldest = count(stuck["oldestMinutes"]);
  if (cards === null && oldest === null) return null;
  return t("sif.stuck", { n: numberText(cards), m: numberText(oldest) });
}

/** One card, or `null` when the element is not a record at all. */
export function cardOf(value: unknown): CardView | null {
  const card = record(value);
  if (card === null) return null;
  const spec = text(card["spec"]);
  const repo = text(card["repo"]);
  const verdicts = record(card["verdicts"]) ?? {};
  const worker = record(card["worker"]);
  const idle = record(card["idle"]) ?? {};
  const stages = stagesOf(card["stages"], verdicts);
  const specText = spec === "" ? DASH : spec;
  const counts = markCounts(card);
  const stuck = stuckLine(card["stuck"]);
  /* `STAGES[1]` is the gate: the last verdict is the one fact the rule asks a
     mark to carry besides its state and the run. */
  const gate = stages[1]?.caption ?? "";
  /* The mark's own detail is built once per card, not once per mark: the block
     names no task, so every mark of this card answers with the same run, span
     and verdict. */
  const marks = marksOf(counts, {
    worker: workerPart(worker),
    minutes: minutesPart(worker, idle),
    gate,
    stuck,
  });
  const openRequired = count(card["openRequired"]);
  const openOptional = count(card["openOptional"]);
  const inProgress = count(card["inProgress"]);
  /* The block's own membership rule (R1.1): a spec is in flight while it has open
     required work, open optional work or a task in progress. Missing counters are
     unknown, not zero - a card is only called finished when every counter said
     zero, so an unreadable payload never silently empties the board. */
  const counters = [openRequired, openOptional, inProgress];
  const known = counters.filter((value): value is number => value !== null);
  return {
    key: `${repo}/${spec}`,
    spec: specText,
    repo: repo === "" ? DASH : repo,
    mode: text(card["mode"]) || DASH,
    progress: `${numberText(card["done"])} / ${numberText(card["total"])}`,
    wave: waveOf(card["wave"]),
    stages,
    marks,
    marksLabel: marksLabelOf(counts),
    /* `known.length < counters.length` means the payload did not answer every
       counter, and an unanswered counter is not a finished spec. */
    active: known.length < counters.length || known.some((value) => value > 0),
    standing: standingOf(stages),
    barLabel: barLabelOf(stages),
    worker: worker === null ? null : workerLine(worker),
    others: worker === null ? "" : othersLine(worker),
    idle: worker === null ? idleLine(idle) : "",
    idleTag: worker === null && idle["idle"] === true ? t("sif.worker.idle") : "",
    stuck,
    specKey: spec,
    repoKey: repo,
    title: t("sif.card.openTitle", { spec: specText }),
  };
}

/** One closed row, or `null` when the element is not a record. */
export function closedOf(value: unknown): ClosedView | null {
  const row = record(value);
  if (row === null) return null;
  const repo = text(row["repo"]);
  const spec = text(row["spec"]);
  const converged = row["converged"] === true;
  return {
    key: `${repo}/${spec}`,
    text: [repo === "" ? DASH : repo, spec === "" ? DASH : spec, localDateTime(row["closedAt"])].join(
      " \u00b7 ",
    ),
    state: converged ? t("sif.closed.converged") : t("sif.closed.gaps"),
    converged,
  };
}

/** Every card of the block's payload, in the order the block sorted them. */
export function cardsOf(payload: unknown): CardView[] {
  const source = record(payload);
  const cards = source === null ? [] : source["cards"];
  if (!Array.isArray(cards)) return [];
  return cards.map(cardOf).filter((card): card is CardView => card !== null);
}

/** Every closed row of the block's payload. */
export function closedRowsOf(payload: unknown): ClosedView[] {
  const source = record(payload);
  const rows = source === null ? [] : source["closedLast24h"];
  if (!Array.isArray(rows)) return [];
  return rows.map(closedOf).filter((row): row is ClosedView => row !== null);
}

/**
 * How many plates a project draws before its own inline expansion.
 *
 * Three is one desktop row: with the first `GROUP_CAP` cards on screen the next
 * project is still within the first screen of the bounded board, which is what
 * the owner's rule asks for ("inside a project the visible set is capped with an
 * inline expansion, so the next project is always within the first screen").
 */
export const GROUP_CAP = 3;

/**
 * The board's cards, one run per project.
 *
 * The order is the block's own: a project takes the place of its first card and
 * its remaining cards join it there, so grouping never reorders the board the
 * producer already sorted. Each group carries its own formatted count, which is
 * what the heading prints - the number is the project's, never the board's.
 *
 * Only **active** cards are grouped (owner rule, 01.12.2026): a finished card is
 * history and is read in the day's closures, never as a heading with a hundred
 * finished rows under it. A project with nothing active therefore draws no
 * heading at all - it is absent from `order`, not an empty section.
 */
export function groupsOf(cards: CardView[]): CardGroup[] {
  const order: string[] = [];
  const byRepo = new Map<string, CardView[]>();
  for (const card of cards) {
    if (!card.active) continue;
    const bucket = byRepo.get(card.repoKey);
    if (bucket === undefined) {
      byRepo.set(card.repoKey, [card]);
      order.push(card.repoKey);
      continue;
    }
    bucket.push(card);
  }
  return order.map((repoKey) => {
    const bucket = byRepo.get(repoKey) ?? [];
    const repo = bucket[0]?.repo ?? DASH;
    const count = exactNum(bucket.length);
    const shown = bucket.slice(0, GROUP_CAP);
    const hidden = bucket.length - shown.length;
    return {
      repo,
      repoKey,
      count,
      title: t("sif.group.title", { repo, n: count }),
      cards: bucket,
      shown,
      more: hidden > 0 ? t("sif.group.more", { n: exactNum(hidden) }) : "",
    };
  });
}

/** The board: the block's payload in, every string the section prints out. */
export function boardOf(payload: unknown): BoardView {
  const cards = cardsOf(payload);
  const closed = closedRowsOf(payload);
  const active = cards.filter((card) => card.active);
  return {
    cards,
    groups: groupsOf(cards),
    count: t("sif.count", { n: exactNum(active.length) }),
    closedCount: numberText(closed.length),
    closed,
    empty: active.length === 0,
  };
}
