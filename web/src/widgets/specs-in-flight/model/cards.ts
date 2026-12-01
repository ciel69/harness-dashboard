// The `specs.in-flight` view model: the block's payload in, ready strings out.
//
// The slice is thin on purpose: every decision about what a spec row says lives
// here, and `SpecsInFlight.vue` only lays the strings out. The block publishes
// one row per task of `tasks.md` (`cards[].tasks[]`), so the model does not
// invent a task: it takes the row, keeps its number, title and key, and answers
// the four questions a dot has to answer at a glance and on hover:
//
//   * what it is - `#3 — «Название задачи»` and its link into the ledger;
//   * its state - done / in progress / blocked / not started;
//   * who is on it, when a run is live - role and model;
//   * how long and how the last gate judged it - the task's own minutes and the
//     task's own verdict, never the spec's.
//
// Three rules keep the model honest:
//
//   * **Nothing is computed that the block already answered.** The counters,
//     the stages, the wave and the verdicts are printed as they arrive; a
//     missing field is said to be missing, never inferred from a sibling.
//   * **Numbers go through the project formatter** (`exactNum`): the grouping
//     and the dash are the board's, so a raw interpolation cannot reach a page.
//   * **A mark is a task.** The block's rows are used as they came, in the file's
//     own order; only a payload that published counters and no rows falls back to
//     one synthetic mark per counted task, and those say "not recorded" where the
//     number and title would be.
//
// Texts come from the slice's own catalogue and are resolved through `t`, so a
// language switch re-renders the board without this module holding a sentence.

import { t } from "@/shared/i18n";
import { DASH, exactNum, localDateTime } from "@/shared/lib";

/** The three states a stage can carry (`sif-block` R1.3). */
export type StageState = "proven" | "missing" | "gaps";

/** The four states one task's dot can carry (owner rule, 01.12.2026). */
export type MarkState = "done" | "active" | "blocked" | "open";

/**
 * One stage of the lifecycle, drawn as a thin marker above the dot bar.
 *
 * `caption` is the whole sentence ("гейт: CHANGES REQUESTED") and doubles as the
 * marker's tooltip and accessible name: the fill says how far, the words say
 * what was decided.
 */
export interface StageView {
  /** The stage id the payload uses: `written` / `gate` / `waves` / `converge`. */
  id: string;
  /** The stage's name, from the catalogue ("гейт", "сверка"). */
  label: string;
  state: StageState;
  /** What the stage says now: "пройден", "не зафиксировано", a verdict, a count. */
  text: string;
  /** "гейт: не зафиксировано" - the marker's tooltip and accessible name. */
  caption: string;
}

/**
 * One dot of a spec's bar: one task, already in words.
 *
 * The dot is the unit the owner's rule asks about (`#3 — «Название»`, state,
 * worker, minutes, gate), so every field here is either answered or explicitly
 * said to be missing. `href` is the deep link into the ledger: the task's own
 * key plus the card's filter, `encodeURIComponent` on the key, because a task
 * key carries a slash (`repo/task`) and the router matches one segment. A key
 * the journal has no row for falls back to the card's filtered address - the
 * link always exists (R3.2, D-4).
 */
export interface MarkView {
  /** Stable inside one card: the block's number, or `state-index` without rows. */
  key: string;
  state: MarkState;
  /** `#3 — «Название задачи»`, or the sentence that says what is not recorded. */
  heading: string;
  /** "в работе · backend · deepseek-v4.1-flash" - the state and, when live, who. */
  stateLine: string;
  /** "12 мин · гейт: APPROVED", every part either answered or said to be missing. */
  factsLine: string;
  /** `#/tasks/<encoded key>?spec=…&repo=…`, or the card's own address without a key. */
  href: string;
  /** The whole tooltip as one sentence: the dot's `aria-label`, link aside. */
  label: string;
}

/** One spec row, every value already a string. */
export interface CardView {
  /** `repo/spec` - the `v-for` key. */
  key: string;
  spec: string;
  repo: string;
  /** `#/tasks?spec=…&repo=…` - the journal already filtered to this spec (R3.1). */
  ledgerHref: string;
  /** `3 / 7`, each side through `exactNum` - the figure beside the bar. */
  progress: string;
  /** "гейт: APPROVED", the sentence the bar cannot draw. */
  gate: string;
  /** "волна 2", or the sentence that says the graph could not place it. */
  wave: string;
  /**
   * Who is on the spec - `agent · role · runtime · model · задача N · идёт M мин`,
   * plus "ещё K в работе" - or, when no run is live, the idle sentence out of
   * `idle`. One line per spec, visible without a hover (R1.1-R1.3, R1.7).
   */
  workerLine: string;
  /** `worker == null` and the block says the last event is older than its gap. */
  stalled: boolean;
  /** "зависло 1, старейший 421 мин" - the card's own hang, or `null` (R2.1). */
  stuck: string | null;
  /** The four lifecycle markers, in stage order. */
  stages: StageView[];
  /** The stages as one sentence, for a reader who cannot see the markers. */
  stagesLabel: string;
  /** One dot per task, in the file's own order. */
  marks: MarkView[];
  /** The dot bar as one sentence - its counts, zeros included. */
  marksLabel: string;
  /** Whether the block still counts this spec as work (its own R1.1). */
  active: boolean;
  /** The value the ledger filters `specName` by. */
  specKey: string;
  /** The value the ledger filters `repo` by. */
  repoKey: string;
}

/** One project's run of specs: a heading and the specs that belong to it. */
export interface CardGroup {
  /** The project as the block spelled it; the dash when it named none. */
  repo: string;
  /** The value the ledger filters `repo` by. */
  repoKey: string;
  /** How many active specs of this project there are, through the formatter. */
  count: string;
  /** What that figure counts, for the heading's tooltip. */
  title: string;
  /** Every active card of the project, in the block's order. */
  cards: CardView[];
  /** The first `GROUP_CAP` of them: what the group draws while it is folded. */
  shown: CardView[];
  /** "ещё 4", or `""` when the project fits under the cap. */
  more: string;
}

/** One row of `closedLast24h`, already assembled. */
export interface ClosedView {
  key: string;
  /** "repo · spec · date", with the formatter's dash for a missing part. */
  text: string;
  /** "сверено" or "без сверки". */
  state: string;
  converged: boolean;
}

/** The whole board: the rows, their projects, and the day's closures. */
export interface BoardView {
  /** Every card the block published, active or not. */
  cards: CardView[];
  /** The active ones, one run per repository, in the order the block sorted them. */
  groups: CardGroup[];
  /** "N в работе", N through the formatter. */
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
      /* One spelling for the marker's tooltip and the stage sentence: the
         marker and the words beside the bar cannot drift apart. */
      caption: t("sif.stage.caption", { stage: name, text }),
    };
  });
}

/** The gate's own words for the facts line, or the sentence that says it is unread. */
function gateText(stages: StageView[], verdicts: Record<string, unknown>): string {
  const verdict = text(verdicts["gate"]);
  if (verdict !== "") return t("sif.gate.verdict", { verdict });
  /* A gate that was never recorded says so; a gate that recorded a state but no
     verdict is still the stage's own caption ("гейт: не одобряет"). */
  return stages[1]?.state === "missing"
    ? t("sif.gate.missing")
    : (stages[1]?.caption ?? t("sif.gate.missing"));
}

/** The state a task row's dot carries; an unknown word is "not started". */
function markState(value: unknown): MarkState {
  if (value === "done") return "done";
  if (value === "progress" || value === "active") return "active";
  if (value === "blocked") return "blocked";
  return "open";
}

/** The dot's own word: what the tooltip's state line opens with. */
function markStateText(state: MarkState): string {
  switch (state) {
    case "done":
      return t("sif.mark.done");
    case "active":
      return t("sif.mark.active");
    case "blocked":
      return t("sif.mark.blocked");
    default:
      return t("sif.mark.open");
  }
}

/** "backend · deepseek-v4.1-flash", or `null` when nothing is running on the task. */
function workerText(raw: unknown): string | null {
  const worker = record(raw);
  if (worker === null) return null;
  const parts = [text(worker["role"]), text(worker["model"])].filter((part) => part !== "");
  return parts.length === 0 ? t("sif.mark.workerUnknown") : parts.join(" \u00b7 ");
}

/** "12 мин", or the sentence that says the minutes were not recorded. */
function minutesText(raw: unknown): string {
  const worker = record(raw);
  const minutes = worker === null ? null : count(worker["minutes"]);
  return minutes === null ? t("sif.mark.minutesMissing") : t("sif.mark.minutes", { m: numberText(minutes) });
}

/**
 * The ledger's query for one card: `spec=…&repo=…`, each part encoded.
 *
 * An empty part is dropped, never printed as `spec=`: an empty filter is no
 * filter, and the address should say what it means (R3.1).
 */
function ledgerQuery(repoKey: string, specKey: string): string {
  const parts: string[] = [];
  if (specKey !== "") parts.push(`spec=${encodeURIComponent(specKey)}`);
  if (repoKey !== "") parts.push(`repo=${encodeURIComponent(repoKey)}`);
  return parts.length === 0 ? "" : `?${parts.join("&")}`;
}

/** The card's address: the journal filtered to this spec of this repo (R3.1). */
function ledgerHref(repoKey: string, specKey: string): string {
  return `#/tasks${ledgerQuery(repoKey, specKey)}`;
}

/**
 * The dot's address: the task's own key plus the card's filter, so the journal
 * opens filtered *and* with the task selected.
 *
 * A key the journal has no row for is not a dead end any more: the card's
 * address keeps the filter useful and the tooltip's link stays true (R3.2, D-4).
 * The key carries a slash (`repo/task`) and the router matches one segment, so
 * it travels percent-encoded.
 */
function taskHref(raw: unknown, repoKey: string, specKey: string): string {
  const key = text(raw);
  const query = ledgerQuery(repoKey, specKey);
  return key === "" ? `#/tasks${query}` : `#/tasks/${encodeURIComponent(key)}${query}`;
}

/** The tooltip's own headline: number and title, each either answered or said to be missing. */
function headingOf(num: string, title: string): string {
  const number = num === "" ? "" : `#${num}`;
  if (number !== "" && title !== "") return t("sif.tip.heading", { num: number, title });
  if (number !== "") return t("sif.tip.headingNoTitle", { num: number });
  if (title !== "") return t("sif.tip.headingNoNum", { title });
  return t("sif.tip.headingNone");
}

/** "stuck 1, oldest 9 min", or `null` when the block says nothing is stuck. */
function stuckLine(raw: unknown): string | null {
  const stuck = record(raw);
  if (stuck === null) return null;
  const cards = count(stuck["count"]);
  const oldest = count(stuck["oldestMinutes"]);
  if (cards === null && oldest === null) return null;
  return t("sif.stuck", { n: numberText(cards), m: numberText(oldest) });
}

/**
 * "последнее событие 41 мин назад", or that the journal has no last event.
 *
 * `idle` arrives on every card (`{minutes, idle}`), so a spec without a run says
 * when it was last heard from instead of going silent (R1.3).
 */
function idleLineOf(raw: unknown): string {
  const idle = record(raw);
  const minutes = idle === null ? null : count(idle["minutes"]);
  return minutes === null
    ? t("sif.card.idleMissing")
    : t("sif.card.idle", { m: numberText(minutes) });
}

/**
 * The card's state line: the live run's own parts, or the idle sentence.
 *
 * `worker: null` is a fact of its own - nothing is running - and it belongs to
 * `idle`, never to a row of dashes (R1.3, D-2). An object that arrived with its
 * identity fields empty is the *other* case: a run exists and its author was not
 * recorded, so whatever it did carry is kept.
 *
 * Parts are the block's, in its order: `agent · role · runtime · model · задача N
 * · идёт M мин · ещё K в работе`. Empty parts are dropped, so a missing model
 * never prints a stray separator, and a line that would be nothing but a duration
 * is anchored with "исполнитель не записан" - a bare number must not read as a
 * name. A run that recorded neither a name, a task nor a minute is one phrase.
 */
function workerLineOf(card: Record<string, unknown>): string {
  const worker = record(card["worker"]);
  if (worker === null) return idleLineOf(card["idle"]);
  const identities = [worker["agent"], worker["role"], worker["runtime"], worker["model"]]
    .map((value) => text(value))
    .filter((part) => part !== "");
  const minutes = count(worker["minutes"]);
  const taskNum = count(worker["taskNum"]);
  const others = count(worker["others"]);
  const more = others !== null && others > 0;
  const rest: string[] = [];
  if (taskNum !== null) rest.push(t("sif.card.task", { n: numberText(taskNum) }));
  rest.push(
    minutes === null ? t("sif.card.minutesMissing") : t("sif.card.running", { m: numberText(minutes) }),
  );
  if (more) rest.push(t("sif.card.others", { k: numberText(others) }));
  if (identities.length > 0) return [...identities, ...rest].join(" \u00b7 ");
  /* Nothing but "minutes not recorded" left: the object carries no fact at all,
     and one phrase says that better than two in a row. */
  if (minutes === null && taskNum === null && !more) return t("sif.card.workerUnknown");
  return [t("sif.card.workerUnknown"), ...rest].join(" \u00b7 ");
}

/**
 * One dot, from one row of `cards[].tasks[]`.
 *
 * The row's own `gateVerdict` is used, never the spec's: the block joins each
 * task to its own diff-gate rows, and repeating the spec-level approval here
 * would claim an approval for a task nobody approved.
 *
 * The filter comes from the card, not from the row: `repo` and `spec` are the
 * card's facts, and a row carries neither (R3.2).
 */
function markOf(
  row: Record<string, unknown>,
  index: number,
  repoKey: string,
  specKey: string,
): MarkView {
  const num = text(row["num"]);
  const title = text(row["title"]);
  const state = markState(row["state"]);
  /* The run is attached by the block to the task it is on, so a non-null worker
     is a live dispatch on this task - never the spec's run copied sideways. */
  const worker = workerText(row["worker"]);
  const stateLine =
    worker === null
      ? markStateText(state)
      : `${markStateText(state)} \u00b7 ${worker}`;
  const gate = text(row["gateVerdict"]);
  const factsLine = [
    minutesText(row["worker"]),
    gate === "" ? t("sif.gate.missing") : t("sif.gate.verdict", { verdict: gate }),
  ].join(" \u00b7 ");
  const heading = headingOf(num, title);
  return {
    key: num === "" ? `${state}-${index}` : num,
    state,
    heading,
    stateLine,
    factsLine,
    href: taskHref(row["key"], repoKey, specKey),
    label: [heading, stateLine, factsLine].filter((part) => part !== "").join(" \u00b7 "),
  };
}

/** How many dots one state contributes when the block published counters only. */
interface MarkCounts {
  done: number;
  active: number;
  blocked: number;
  open: number;
  total: number;
}

/** A whole number inside a range; a broken counter never draws a negative dot. */
function whole(value: number, low: number, high: number): number {
  return Math.min(Math.max(Math.trunc(value), low), high);
}

/**
 * The fallback split, for a payload that published counters and no rows.
 *
 * The live work is reserved first: a spec the journal marked `[x]` with a live
 * dispatch on the same task is inconsistent data, and the one fact that must
 * never be hidden by that inconsistency is "something is running now".
 */
function markCounts(card: Record<string, unknown>): MarkCounts {
  const total = Math.max(0, Math.trunc(count(card["total"]) ?? 0));
  const active = whole(count(card["inProgress"]) ?? 0, 0, total);
  const done = whole(count(card["done"]) ?? 0, 0, total - active);
  const blocked = whole(count(record(card["stuck"])?.["count"]) ?? 0, 0, total - active - done);
  return { done, active, blocked, open: total - done - active - blocked, total };
}

/** One dot per counted task, each saying its number and title were not recorded. */
function fallbackMarks(card: Record<string, unknown>, repoKey: string, specKey: string): MarkView[] {
  const counts = count(card["total"]);
  if (counts === null) return [];
  const split = markCounts(card);
  const href = ledgerHref(repoKey, specKey);
  const marks: MarkView[] = [];
  for (const state of ["done", "active", "blocked", "open"] as const) {
    for (let index = 0; index < split[state]; index += 1) {
      const heading = headingOf("", "");
      const stateLine = markStateText(state);
      const factsLine = [
        t("sif.mark.minutesMissing"),
        t("sif.gate.missing"),
      ].join(" \u00b7 ");
      marks.push({
        key: `${state}-${index + 1}`,
        state,
        heading,
        stateLine,
        factsLine,
        href,
        label: [heading, stateLine, factsLine].join(" \u00b7 "),
      });
    }
  }
  return marks;
}

/** The four states with their words, in dot order: the bar's accessible summary. */
function marksLabelOf(marks: MarkView[]): string {
  if (marks.length === 0) return t("sif.bar.unknown");
  const of = (state: MarkState): number => marks.filter((mark) => mark.state === state).length;
  return t("sif.bar.label", {
    done: exactNum(of("done")),
    total: exactNum(marks.length),
    active: exactNum(of("active")),
    blocked: exactNum(of("blocked")),
    open: exactNum(of("open")),
  });
}

/** "wave N", or the sentence that says the graph could not place it. */
function waveOf(raw: unknown): string {
  const wave = record(raw);
  const id = wave === null ? null : count(wave["id"]);
  return id === null ? t("sif.waveUnknown") : t("sif.wave", { n: numberText(id) });
}

/** One card, or `null` when the element is not a record at all. */
export function cardOf(value: unknown): CardView | null {
  const card = record(value);
  if (card === null) return null;
  const spec = text(card["spec"]);
  const repo = text(card["repo"]);
  const verdicts = record(card["verdicts"]) ?? {};
  const stages = stagesOf(card["stages"], verdicts);
  const specText = spec === "" ? DASH : spec;
  /* The hang is the card's own fact (R2.1): it is not attached to a dot, because
     "this task is blocked" and "a dispatch has been silent for six hours" are
     different sets and the dot cannot speak for both. */
  const stuck = stuckLine(card["stuck"]);
  const worker = record(card["worker"]);
  /* A run in flight is never called idle, whatever the flag says: `idle.idle` is
     a fact about the last event, not permission to name a working spec idle (D-2,
     R1.4). */
  const stalled = worker === null && record(card["idle"])?.["idle"] === true;
  const rows = Array.isArray(card["tasks"]) ? card["tasks"] : null;
  const marks =
    rows === null
      ? fallbackMarks(card, repo, spec)
      : rows.map((row, index) => markOf(record(row) ?? {}, index, repo, spec));
  /* The block's own membership rule (R1.1), as the owner restated it: a spec is
     in flight while `open > 0` or `inProgress > 0`. A counter the payload did not
     answer is unknown, not zero - an unreadable card is never silently dropped. */
  const open = count(card["open"]);
  const inProgress = count(card["inProgress"]);
  const active = open === null && inProgress === null ? true : (open ?? 0) > 0 || (inProgress ?? 0) > 0;
  return {
    key: `${repo}/${spec}`,
    spec: specText,
    repo: repo === "" ? DASH : repo,
    ledgerHref: ledgerHref(repo, spec),
    progress: `${numberText(card["done"])} / ${numberText(card["total"])}`,
    gate: gateText(stages, verdicts),
    wave: waveOf(card["wave"]),
    workerLine: workerLineOf(card),
    stalled,
    stuck,
    stages,
    stagesLabel: t("sif.stage.summary", { stages: stages.map((stage) => stage.caption).join(" \u00b7 ") }),
    marks,
    marksLabel: marksLabelOf(marks),
    active,
    specKey: spec,
    repoKey: repo,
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
 * How many specs a project draws before its own inline expansion.
 *
 * Five is the owner's number (01.12.2026): a project with more than five specs
 * in flight is read as its five freshest, and the rest are one inline click
 * away, so the next project's heading stays on the first screen.
 */
export const GROUP_CAP = 5;

/**
 * The board's cards, one run per project.
 *
 * The order is the block's own: a project takes the place of its first card and
 * its remaining cards join it there, so grouping never reorders the board the
 * producer already sorted (live work first, then the most recent event). Each
 * group carries its own formatted count, which is what the heading prints.
 *
 * Only **active** cards are grouped: a finished card is history and is read in
 * the day's closures, never as a heading with a hundred finished rows under it.
 * A project with nothing active therefore draws no heading at all.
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
    closedCount: exactNum(closed.length),
    closed,
    empty: active.length === 0,
  };
}

/**
 * The board's payload out of a whole `/api/live` data object.
 *
 * The block nests its answer as `summary.specsInFlight` (registry R2.6), and
 * both the page's count and the widget's rows read it: one spelling, so the two
 * cannot disagree about which object is the board.
 */
export function specsInFlightOf(data: unknown): unknown {
  const summary = record(data)?.["summary"];
  return record(summary)?.["specsInFlight"];
}
