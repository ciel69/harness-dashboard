// What one card of «Спеки в работе» says, as ready strings and ready states.
//
// The block (`specs.in-flight`, `summary.specsInFlight`) already decided
// everything: which specs are in flight, which stage is proven, whether a
// dispatch is live, what is stuck, how idle the spec is. This module **prints**
// that decision and decides nothing of its own - no counter is summed, no
// minute is measured, no verdict is judged. Three rules follow from that and
// are the reason the arithmetic here is limited to clamping a bar's width:
//
//   * a number is printed through `exactNum`, so `52543` never reaches a
//     screen and a missing value prints the formatter's dash, not `undefined`;
//   * a stage's state comes from the block (`proven` / `missing` / `gaps`); the
//     `gaps` state prints the gate's own verdict text, or the converge count,
//     and the word "не одобрен" only when the block recorded a state without a
//     sentence to go with it;
//   * a mark of the task bar is one task of the spec, and its state is read
//     from the block's counters - `done`, `inProgress`, `stuck.count` - in that
//     order, then the rest are "not started". The bar therefore shows the real
//     distribution of the work; it does **not** claim which numbered task sits
//     where, because the contract carries no per-task row.
//
// The last sentence is a finding, not a preference: the owner's report asks a
// mark to name its task's number, title, worker and last gate verdict, and
// `cards[]` carries none of those per task. The widget renders what the
// contract holds (position + state, focusable, with its own detail) and the
// report names the missing field; computing a per-task row here would be the
// second arithmetic the spec forbids.
//
// The spec's name is normalised through `entities/task`'s `specNameOf`, the
// same function the table derives `specName` with, so the value a click puts
// into `filters.spec` is byte-identical to the value the table compares.

import { specNameOf } from "@/entities/task";
import { t } from "@/shared/i18n";
import { DASH, exactNum, localDateTime } from "@/shared/lib";

/** A stage's state, straight from the block: proven, absent, or recorded-but-not-approving. */
export type StageState = "proven" | "missing" | "gaps";

/** One task mark's state on the bar. */
export type MarkState = "done" | "progress" | "blocked" | "open";

/** One of the four technical stages, as a marker on the bar. */
export interface StageView {
  /** The block's own id: `written` / `gate` / `waves` / `converge`. */
  id: string;
  /** The short rail label («спека», «гейт», «волны», «сверка»). */
  label: string;
  /** What hover and focus read out: the stage's full name and its state. */
  aria: string;
  state: StageState;
  /** The state's glyph, so the state is never carried by colour alone. */
  glyph: string;
}

/** One task of the spec, as one mark of the bar. */
export interface MarkView {
  key: string;
  state: MarkState;
  /** What hover, focus and `aria-label` all read out. */
  label: string;
}

/** The pair a click puts into the table's filters. */
export interface SpecRequest {
  spec: string;
  repo: string;
}

/** One card: a spec in flight, printed. */
export interface CardView {
  key: string;
  repo: string;
  /** The spec's bare name, as `row.specName` spells it. */
  spec: string;
  /** The mode the spec runs in (`stabilize`), printed as the block wrote it. */
  mode: string;
  /** What a click applies to the table. */
  request: SpecRequest;
  /** `done / total`, both through the formatter. */
  counts: string;
  /** The same figure with the open counts spelled out. */
  countsTitle: string;
  /** The current wave, or the sentence that says it cannot be determined. */
  wave: string;
  /** The wave's task numbers, when the block named them. */
  waveTitle: string;
  /** The gate's verdict text, or the sentence that says none was recorded. */
  gate: string;
  gateState: StageState;
  stages: StageView[];
  marks: MarkView[];
  /** The bar's own sentence: how many tasks are in each state. */
  railLabel: string | null;
  /** Who moves the spec right now; `null` when no dispatch is live. */
  worker: string | null;
  /** How long since the last event, and the idle flag; `null` when unknown. */
  idle: string | null;
  /** Hung work, as its own line - independent of the worker line. */
  stuck: string | null;
}

/** One repository's specs: all of them, the visible head, and the rest behind a toggle. */
export interface ProjectGroup {
  repo: string;
  cards: CardView[];
  visible: CardView[];
  hidden: number;
}

/** One row of «закрыто за сутки». */
export interface ClosedRow {
  key: string;
  repo: string;
  spec: string;
  /** The closing moment, in the reader's own zone. */
  when: string;
  /** Whether a converge verdict stands behind the close. */
  converged: boolean;
  /** The whole line, ready to print. */
  text: string;
}

/** The block, as the widget reads it. */
export interface SpecsSection {
  cards: CardView[];
  closed: ClosedRow[];
}

/**
 * How many specs of one repository stay visible before the inline expansion.
 *
 * One, not three: the strip is an overview of what is in flight, and at this
 * height the reader's question is "which projects are moving", not "every spec
 * of this project". Three cards of one project inside a 250 px band is a
 * keyhole into a long list - the shape the owner rejected twice as a second
 * wall - while one card plus «ещё N» answers the question and keeps the next
 * project inside the first screen.
 */
export const VISIBLE_PER_PROJECT = 1;

/**
 * How many repositories stay visible before the same inline expansion.
 *
 * Two project blocks fill the strip's port; the rest sit behind one more
 * «ещё N», so the strip never becomes a scrolling list of repositories the
 * reader has to walk one at a time.
 */
export const VISIBLE_PROJECTS = 2;

/** How many closed-day rows stay visible before the same inline expansion. */
export const VISIBLE_CLOSED = 5;

/** The closed-day list: the head, and what waits behind the expansion. */
export interface ClosedHead {
  rows: ClosedRow[];
  hidden: number;
}

/** The four stages, in the order a spec passes through them. */
const STAGE_IDS = ["written", "gate", "waves", "converge"] as const;

/** A record, or `null` - a block of the wrong shape is no block at all. */
function record(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/**
 * A finite number, or `null`; absence is not a measurement of zero.
 *
 * A numeric string counts as the number it spells: the graph a block parses is
 * JSON written by hand, and `"done": "3"` there is still a count. The string is
 * never printed as it came - it is handed to the formatter like any number, so
 * `"1234"` prints `1 234` and not `1234`. A string that is not a number is no
 * measurement and prints the dash.
 */
function numOrNull(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string") {
    const text = value.trim();
    if (!/^[+-]?\d+(?:[.,]\d+)?$/.test(text)) return null;
    const n = Number(text.replace(",", "."));
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/** A trimmed string, or `""`. */
function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

/** A string, or the dash - the "nothing was recorded" spelling. */
function strOrDash(value: unknown): string {
  const text = str(value);
  return text === "" ? DASH : text;
}

/** A whole count from the block, floored at zero; anything else is no count. */
function countOr(value: unknown, standIn: number): number {
  const n = numOrNull(value);
  return n === null ? standIn : Math.max(0, Math.floor(n));
}

/**
 * The task bar's states, one per task.
 *
 * `done`, then `inProgress`, then `stuck.count` fill the bar from the left and
 * the remainder is "not started": that is the block's own distribution, drawn
 * proportionally. Each figure is clamped to the slots that are left, because a
 * bar cannot have a negative number of tasks - the printed counts beside the
 * bar stay exactly the block's numbers and are never clamped.
 */
function markStatesOf(card: Record<string, unknown>): MarkState[] {
  const total = countOr(card["total"], 0);
  const done = Math.min(countOr(card["done"], 0), total);
  const progress = Math.min(countOr(card["inProgress"], 0), total - done);
  const stuck = record(card["stuck"]);
  const blocked = Math.min(countOr(stuck?.["count"], 0), total - done - progress);
  const states: MarkState[] = [];
  for (let i = 0; i < total; i += 1) {
    if (i < done) states.push("done");
    else if (i < done + progress) states.push("progress");
    else if (i < done + progress + blocked) states.push("blocked");
    else states.push("open");
  }
  return states;
}

/** One mark, with the sentence that says what it is. */
function markView(state: MarkState, index: number, total: number): MarkView {
  return {
    key: `${state}-${index}`,
    state,
    label: t(`mark.${state}`, { n: exactNum(index + 1), total: exactNum(total) }),
  };
}

/** The bar's sentence: the distribution, in words, for a reader who cannot see colour. */
function railText(states: readonly MarkState[]): string {
  const of = (state: MarkState): number => states.filter((item) => item === state).length;
  return t("rail.label", {
    done: exactNum(of("done")),
    progress: exactNum(of("progress")),
    blocked: exactNum(of("blocked")),
    open: exactNum(of("open")),
  });
}

/** The `gaps` sentence of one stage: the gate's text, the converge count, or the bare state. */
function gapsText(id: string, card: Record<string, unknown>, stage: Record<string, unknown>): string {
  const verdicts = record(card["verdicts"]);
  if (id === "converge") {
    const gaps = numOrNull(stage["gaps"]);
    if (gaps !== null) return t("stage.gapsCount", { n: exactNum(gaps) });
  }
  const verdict = str(verdicts?.[id]);
  return verdict === "" ? t("stage.notApproved") : verdict;
}

/** One stage marker: its state, its short label, and the sentence hover and focus read. */
function stageView(id: string, card: Record<string, unknown>): StageView {
  const raw = Array.isArray(card["stages"]) ? card["stages"] : [];
  const own = raw.map(record).find((item) => item !== null && item["id"] === id) ?? null;
  const reported = str(own?.["state"]);
  const state: StageState =
    reported === "proven" || reported === "gaps" ? reported : "missing";
  const name = t(`stage.${id}`);
  const text =
    state === "proven"
      ? t("stage.proven")
      : state === "gaps"
        ? gapsText(id, card, own ?? {})
        : t("stage.missing");
  return {
    id,
    label: t(`stage.short.${id}`),
    aria: t("stage.aria", { stage: name, state: text }),
    state,
    glyph: t(`stage.glyph.${state}`),
  };
}

/** The worker line: «agent · role · runtime · model · task N · идёт M мин», plus the others. */
function workerText(worker: Record<string, unknown>): string {
  const line = t("worker.line", {
    agent: strOrDash(worker["agent"]),
    role: strOrDash(worker["role"]),
    runtime: strOrDash(worker["runtime"]),
    model: strOrDash(worker["model"]),
    task: exactNum(numOrNull(worker["taskNum"])),
    minutes: exactNum(numOrNull(worker["minutes"])),
  });
  const others = numOrNull(worker["others"]) ?? 0;
  return others > 0 ? `${line} · ${t("worker.others", { n: exactNum(others) })}` : line;
}

/** The idle line: how long ago the last event was, and whether the spec is idle. */
function idleText(card: Record<string, unknown>): string | null {
  const idle = record(card["idle"]);
  if (idle === null) return null;
  const line = t("idle.lastEvent", { minutes: exactNum(numOrNull(idle["minutes"])) });
  return idle["idle"] === true ? `${line} · ${t("idle.idle")}` : line;
}

/** The stuck line: hung work, its own sentence, independent of the worker line. */
function stuckText(card: Record<string, unknown>): string | null {
  const stuck = record(card["stuck"]);
  if (stuck === null) return null;
  const count = numOrNull(stuck["count"]) ?? 0;
  if (count <= 0) return null;
  return t("stuck.line", {
    n: exactNum(count),
    minutes: exactNum(numOrNull(stuck["oldestMinutes"])),
  });
}

/** The wave's own id: a number, or the text the graph spelled (a wave may be `T1`). */
function waveIdOf(card: Record<string, unknown>): number | string | null {
  const wave = record(card["wave"]);
  const id = numOrNull(wave?.["id"]);
  if (id !== null) return id;
  const text = str(wave?.["id"]);
  return text === "" ? null : text;
}

/** The wave line: the number the block named, or the sentence that it cannot be told. */
function waveText(card: Record<string, unknown>): string {
  const id = waveIdOf(card);
  if (id === null) return t("card.waveUnknown");
  return t("card.wave", { n: typeof id === "number" ? exactNum(id) : id });
}

/** The wave's tooltip: the task numbers the wave holds, when the block named them. */
function waveTitle(card: Record<string, unknown>): string {
  const wave = record(card["wave"]);
  const id = waveIdOf(card);
  const numbers = Array.isArray(wave?.["numbers"]) ? wave["numbers"] : [];
  const listed = numbers
    .map((item) => (typeof item === "string" ? item.trim() : numOrNull(item) === null ? "" : exactNum(item)))
    .filter((item) => item !== "");
  if (id === null) return t("card.waveUnknown");
  const name = typeof id === "number" ? exactNum(id) : id;
  if (listed.length === 0) return t("card.wave", { n: name });
  return t("card.waveTitle", { n: name, numbers: listed.join(", ") });
}

/** One card of the block, printed; `null` when the entry does not name a spec. */
function cardView(raw: unknown, index: number): CardView | null {
  const card = record(raw);
  if (card === null) return null;
  const spec = specNameOf(card["spec"]);
  if (spec === "") return null;
  const repo = str(card["repo"]);
  const stages = STAGE_IDS.map((id) => stageView(id, card));
  const states = markStatesOf(card);
  const gateVerdict = str(record(card["verdicts"])?.["gate"]);
  const worker = record(card["worker"]);
  const countsTitle = t("card.countsTitle", {
    done: exactNum(numOrNull(card["done"])),
    total: exactNum(numOrNull(card["total"])),
    open: exactNum(numOrNull(card["open"])),
    optional: exactNum(numOrNull(card["optional"])),
  });
  return {
    key: `${repo}/${spec}#${index}`,
    repo,
    spec,
    mode: strOrDash(card["mode"]),
    request: { spec, repo },
    counts: `${exactNum(numOrNull(card["done"]))} / ${exactNum(numOrNull(card["total"]))}`,
    countsTitle,
    wave: waveText(card),
    waveTitle: waveTitle(card),
    gate: gateVerdict === "" ? t("card.gateMissing") : t("card.gate", { verdict: gateVerdict }),
    gateState: stages.find((stage) => stage.id === "gate")?.state ?? "missing",
    stages,
    marks: states.map((state, at) => markView(state, at, states.length)),
    railLabel: states.length === 0 ? null : railText(states),
    worker: worker === null ? null : workerText(worker),
    idle: idleText(card),
    stuck: stuckText(card),
  };
}

/** Every card of the block, in the block's own order. */
export function cardViews(raw: unknown): CardView[] {
  const list = Array.isArray(raw) ? raw : [];
  return list.map(cardView).filter((view): view is CardView => view !== null);
}

/** One row of «закрыто за сутки»: repository, spec, date, and whether it was converged. */
function closedRow(raw: unknown, index: number): ClosedRow | null {
  const row = record(raw);
  if (row === null) return null;
  const spec = specNameOf(row["spec"]);
  if (spec === "") return null;
  const repo = str(row["repo"]);
  const when = localDateTime(row["closedAt"]);
  const converged = row["converged"] === true;
  return {
    key: `${repo}/${spec}#${index}`,
    repo,
    spec,
    when,
    converged,
    text: t("closed.line", {
      repo: strOrDash(repo),
      spec,
      when,
      state: converged ? t("closed.converged") : t("closed.unconverged"),
    }),
  };
}

/** Every closed spec of the last day, in the block's own order. */
export function closedRows(raw: unknown): ClosedRow[] {
  const list = Array.isArray(raw) ? raw : [];
  return list.map(closedRow).filter((row): row is ClosedRow => row !== null);
}

/**
 * The block out of the board: `summary.specsInFlight`.
 *
 * One path, read once. A board that has not carried the block answers an empty
 * section, which the widget renders as nothing at all - the table is the page's
 * subject and an in-flight strip that says "nothing" over a board that has not
 * arrived would be a claim about data nobody sent.
 */
export function specsInFlightSection(data: unknown): SpecsSection {
  const block = record(record(record(data)?.["summary"])?.["specsInFlight"]);
  return { cards: cardViews(block?.["cards"]), closed: closedRows(block?.["closedLast24h"]) };
}

/**
 * The cards grouped by repository - the owner's first rule: progress is read per
 * project, never as one flat list.
 *
 * A group keeps every card it has and exposes the head of it: `visible` is what
 * is drawn, `hidden` is what waits behind the inline expansion, so the next
 * project is always within the first screen. Groups are ordered by repository
 * name, so two frames of the same block print the same list.
 */
export function groupsOf(cards: readonly CardView[], cap: number = VISIBLE_PER_PROJECT): ProjectGroup[] {
  const byRepo = new Map<string, CardView[]>();
  for (const card of cards) {
    const bucket = byRepo.get(card.repo);
    if (bucket === undefined) byRepo.set(card.repo, [card]);
    else bucket.push(card);
  }
  return [...byRepo.entries()]
    .sort((left, right) => left[0].localeCompare(right[0]))
    .map(([repo, group]) => ({
      repo,
      cards: group,
      visible: group.slice(0, Math.max(0, cap)),
      hidden: Math.max(0, group.length - Math.max(0, cap)),
    }));
}

/** The projects drawn, and how many wait behind the strip's own expansion. */
export interface ProjectHead {
  groups: ProjectGroup[];
  hidden: number;
}

/**
 * The head of the project list: two repositories, and the rest behind «ещё N».
 *
 * A project's own cap (above) keeps each block short; this cap keeps the strip
 * from stacking one project after another into the same wall. Both are opened
 * by the inline expansion the reader already uses, so nothing is hidden for
 * good - only moved one click away.
 */
export function projectHead(
  groups: readonly ProjectGroup[],
  expanded: boolean,
  cap: number = VISIBLE_PROJECTS,
): ProjectHead {
  if (expanded) return { groups: [...groups], hidden: 0 };
  const head = groups.slice(0, Math.max(0, cap));
  return { groups: head, hidden: Math.max(0, groups.length - head.length) };
}

/**
 * The closed-day list, capped the same way a project's cards are.
 *
 * Twenty rows under one heading is the same wall as one flat list of specs, so
 * the count stays in the heading, the head of the list is drawn, and the tail
 * waits behind the inline expansion the reader already uses for a project.
 */
export function closedHead(
  rows: readonly ClosedRow[],
  expanded: boolean,
  cap: number = VISIBLE_CLOSED,
): ClosedHead {
  if (expanded) return { rows: [...rows], hidden: 0 };
  const head = rows.slice(0, Math.max(0, cap));
  return { rows: head, hidden: Math.max(0, rows.length - head.length) };
}
