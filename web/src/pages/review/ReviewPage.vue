<!--
  The «Ревью» view (frontend-vue item 22): the newest harness review, ported
  panel by panel from `renderReview` in `src/main.js`.

  The report's own blocks, each in its bucket with a count chip (red where a
  count means trouble): `history` as the four stat cards, `propose`, `decide`
  (the table the Rules page's verdicts came from), `revert` with the revoke
  commands, `regressions`, and `markdown` - named in the head as the file the
  JSON was written with, and read through `parsed.nextActions` for the
  "What next" list. The summary beside the report is the live half of the
  legacy sentence: `summary.evals` says how many runs are recorded now, and a
  report whose markdown carries no next actions falls back to the legacy
  `derivedActions()` over `rules[]`, `summary.evals`, `summary.workP90` and
  `summary.fixShare`.

  Every read is guarded by the block that carries its path (task 13,
  requirement 5.9): `reviews` by `review.list`, `rules` by `rules.list`,
  `summary.evals` by `evals.runs`, `summary.workP90`/`summary.fixShare` by
  `overview.kpi`, and `sources` by `meta.shell`. A block that has not arrived
  leaves its paths as they were absent, so the page renders its quietest honest
  state instead of crashing (Requirement 7.6) - the empty panel names the
  command that writes the first report, with the reviews directory the legacy
  page named.

  While no block of this page has arrived the page renders nothing at all: the
  shell owns the loading chrome, and an empty view beats a lying one.

  A block that answered with an `error` frame is named where its data would be
  (requirement 17.3, the rule `redesign-foundation` writes): the empty report
  and the latest report print `BlockError` for `review.list`, the evals caption
  for `evals.runs`, each bucket repeats the report's code under its own
  "nothing" phrase, the empty report also names `meta.shell` because the
  command comes from it, and "What next" names `rules.list`, `evals.runs` and
  `overview.kpi` and drops the derived list rather than claiming an action from
  a block that did not answer. The report's own markdown list stays: it is the
  report's content, not a derivation.
-->
<template>
  <template v-if="started">
    <section v-if="review === null" class="panel empty-state">
      <h3>{{ t("review.emptyTitle") }}</h3>
      <p>{{ t("review.emptyBody") }}</p>
      <div class="code-block">
        <code>{{ reviewCommand }}</code>
        <button type="button" class="copy-btn" :data-copy="reviewCommand" @click="onCopy">
          {{ t("app.copy") }}
        </button>
      </div>
      <BlockError v-if="reviewsError !== null" :code="reviewsError" />
      <BlockError v-if="shellError !== null" :code="shellError" />
      <p class="caption">{{ t("review.emptyFoot", { dir: reviewsDir }) }}</p>
    </section>

    <div v-else class="harness__data" data-section="data">
      <section class="panel">
        <header class="panel-head">
          <h2>{{ latestTitle }}</h2>
          <span v-if="reviewAgeDays !== null" class="review-age mono" data-review-age>{{ t("review.age", { days: int(reviewAgeDays) }) }}</span>
          <span class="muted mono">{{ fileLine }}</span>
        </header>
        <BlockError v-if="reviewsError !== null" :code="reviewsError" />
        <div class="review-grid">
          <div v-for="stat in stats" :key="stat.label" class="stat">
            <div class="k">{{ stat.label }}</div>
            <div class="v">{{ stat.value }}</div>
          </div>
        </div>
        <p class="caption">{{ historyCaption }}</p>
        <p class="caption">{{ evalsCaption }}</p>
        <BlockError v-if="evalsError !== null" :code="evalsError" />
      </section>

      <section class="panel bucket" :class="{ 'bucket--empty': propose.length === 0 }">
        <h3>{{ t("review.propose") }} <span class="chip chip-neutral">{{ int(propose.length) }}</span></h3>
        <ul v-if="propose.length > 0">
          <li v-for="item in propose" :key="`${item.label}\u0000${item.count ?? ''}`">
            <span class="mono">{{ item.label }}</span>
            <span v-if="item.count !== null" class="dim"> · {{ item.count }}</span>
          </li>
        </ul>
        <p v-else class="nothing">{{ t("review.nothingUncovered") }}</p>
        <BlockError v-if="reviewsError !== null" :code="reviewsError" />
      </section>

      <section class="panel bucket" :class="{ 'bucket--empty': decide.length === 0 }">
        <h3>{{ t("review.decide") }} <span class="chip chip-neutral">{{ int(decide.length) }}</span></h3>
        <div v-if="decide.length > 0" class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{{ t("review.colRule") }}</th>
                <th>{{ t("review.colStatus") }}</th>
                <th class="num">{{ t("review.colBeforeAfter") }}</th>
                <th>{{ t("review.colVerdict") }}</th>
                <th class="num">{{ t("review.colNAfter") }}</th>
                <th>{{ t("review.colReason") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in decide" :key="row.id" :data-decision="row.id">
                <td class="mono strong">{{ row.id }}</td>
                <td class="dim">{{ row.status }}</td>
                <td class="num">{{ row.before }} <span class="dim">→</span> {{ row.after }}</td>
                <td><span class="chip" :class="row.verdictChip">{{ row.verdict }}</span></td>
                <td class="num">{{ row.nAfter }}</td>
                <td class="muted reason">{{ row.reason }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="nothing">{{ t("review.noDecisions") }}</p>
        <BlockError v-if="reviewsError !== null" :code="reviewsError" />
      </section>

      <section class="panel bucket" :class="{ 'bucket--empty': revert.length === 0 }">
        <h3>
          {{ t("review.revert") }}
          <span class="chip" :class="revert.length > 0 ? 'chip-red' : 'chip-neutral'">{{ int(revert.length) }}</span>
        </h3>
        <ul v-if="revert.length > 0">
          <li v-for="item in revert" :key="item.id">
            <span class="mono">{{ item.id }}</span>
            <span v-if="item.reason !== ''"> — {{ item.reason }}</span>
            <div class="code-block">
              <code>{{ item.revoke }}</code>
              <button type="button" class="copy-btn" :data-copy="item.revoke" @click="onCopy">
                {{ t("app.copy") }}
              </button>
            </div>
          </li>
        </ul>
        <p v-else class="nothing">{{ t("review.nothingToRevert") }}</p>
        <BlockError v-if="reviewsError !== null" :code="reviewsError" />
      </section>

      <section class="panel bucket" :class="{ 'bucket--empty': regressionCount === 0 }">
        <h3>
          {{ t("review.regressions") }}
          <span class="chip" :class="regressionCount > 0 ? 'chip-red' : 'chip-neutral'">{{ int(regressionCount) }}</span>
        </h3>
        <p v-if="regressionCount === 0" class="nothing">{{ t("review.noRegressions") }}</p>
        <p v-else class="bucket__line">
          <span class="dim" aria-hidden="true">→</span>
          <a class="bucket__link" href="#/evals">{{ t("tab.evals") }}</a>
        </p>
        <BlockError v-if="reviewsError !== null" :code="reviewsError" />
      </section>

      <section class="panel bucket bucket--wide">
        <h3>{{ t("review.actions") }} <span class="chip chip-neutral">{{ actionsSource }}</span></h3>
        <BlockError v-if="rulesError !== null" :code="rulesError" />
        <BlockError v-if="evalsError !== null" :code="evalsError" />
        <BlockError v-if="kpiError !== null" :code="kpiError" />
        <ol>
          <li v-for="action in actions" :key="action">{{ action }}</li>
        </ol>
        <p v-if="moreFiles !== ''" class="caption">{{ moreFiles }}</p>
      </section>
    </div>
  </template>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { DASH, int, num } from "@/shared/lib";
import { BlockError } from "@/shared/ui/empty";

/** A payload block as a record, or `{}` for anything that is not one. */
function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/** A string field, or `""` for anything else. */
function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/**
 * A decision's count as text: a JSON number goes through `int`, so `10154`
 * prints `10 154`; anything else prints as it came, because an unparseable
 * record must not be replaced by the dash that would hide it (the error table
 * in `.opencode/specs/board-number-rule/design.md`).
 */
function countCell(value: unknown): string {
  if (value === null || value === undefined) return DASH;
  return typeof value === "number" ? int(value) : String(value);
}

/** The chip class a verdict gets - the legacy `VERDICT_CLASS` map, in full. */
const VERDICT_CLASS: Record<string, string> = {
  keep: "chip-green",
  revert: "chip-red",
  gathering: "chip-blue",
  unmeasured: "chip-neutral",
  "awaiting-probe": "chip-yellow",
  unknown: "chip-neutral",
};

function chipClass(verdict: string): string {
  return VERDICT_CLASS[verdict] ?? "chip-neutral";
}

/** A number the summary captions print, or `0` where the block says nothing. */
function zeroFilled(value: unknown): number {
  const n = board.asNumber(value);
  return n === null ? 0 : n;
}

const board = useAppState();

/** The four blocks this page renders from (`route.blocks` in `./index.ts`). */
const REVIEW_BLOCKS = ["review.list", "rules.list", "evals.runs", "overview.kpi"] as const;

/** The shell's block: it carries `sources`, hence the empty state's command. */
const SHELL_BLOCK = "meta.shell";

/** Whether a block has arrived (boot or live) - the guard of requirement 5.9. */
function arrived(id: string): boolean {
  return board.has([id]);
}

/**
 * One `summary` path, read only when the block whose `carries` names it has
 * arrived. A missing block leaves the path an empty record, so the page prints
 * the same dashes and zeros an absent path produced in the legacy document.
 */
function summaryPath(blockId: string, path: string): Record<string, unknown> {
  return arrived(blockId) ? record(record(board.data?.summary)[path]) : {};
}

/** The live half of the page, once at least one of its blocks has arrived. */
const started = computed(() => REVIEW_BLOCKS.some((id) => arrived(id)));

/**
 * The failure code of a block, or `null` while it is fine - the one-liner the
 * sibling pages use, so `BlockError` receives exactly what `data-block-error`
 * holds (requirement 17.3).
 */
function failureCode(id: string): string | null {
  return board.blockError(id)?.code ?? null;
}

const reviewsError = computed(() => failureCode("review.list"));
const shellError = computed(() => failureCode(SHELL_BLOCK));
const evalsError = computed(() => failureCode("evals.runs"));
const rulesError = computed(() => failureCode("rules.list"));
const kpiError = computed(() => failureCode("overview.kpi"));

/** `sources` is carried whole by `meta.shell`, which the shell always subscribes. */
const sources = computed(() => (arrived(SHELL_BLOCK) ? record(board.data?.sources) : {}));

/** Every review file, oldest first; the newest one is the report. */
const reviews = computed(() =>
  arrived("review.list") ? board.asArray(board.data?.reviews) : [],
);

/** The rule registry (`rules.list`), or no rules before that block lands. */
const rules = computed(() => (arrived("rules.list") ? board.asArray(board.data?.rules) : []));

/** The live eval counters (`evals.runs`), or `{}` when that block is absent. */
const liveEvals = computed(() => summaryPath("evals.runs", "evals"));

/** The two KPI chips the derived actions read (`overview.kpi`). */
const workP90 = computed(() => summaryPath("overview.kpi", "workP90"));
const fixShare = computed(() => summaryPath("overview.kpi", "fixShare"));

/** The newest review, or `null` before one lands. */
const review = computed(() =>
  reviews.value.length > 0 ? record(reviews.value[reviews.value.length - 1]) : null,
);

/** The newest review's `parsed` block, or `{}` when it carried none. */
const parsed = computed(() => record(review.value?.parsed));

/** `history` as the four stat cards - a missing number is a dash, never a zero. */
interface StatView {
  label: string;
  value: string;
}

const stats = computed<StatView[]>(() => {
  const history = record(review.value?.history);
  return [
    { label: t("review.statMerged"), value: int(history.merged) },
    { label: t("review.statWorkP90"), value: `${num(history.workP90, 0)} ${t("unit.min")}` },
    { label: t("review.statFix"), value: `${num(history.fixShare, 0)}%` },
    { label: t("review.statViol"), value: int(history.violations) },
  ];
});

/** The head: the review's own date line and the files it was written from. */
const latestTitle = computed(() =>
  t("review.latest", { date: text(review.value?.date) || t("review.undated") }),
);

/**
 * How old the report is, in whole days, or `null` while it says nothing worth
 * marking (R13.4).
 *
 * Both dates are UTC - `reviews[].date` is a `YYYY-MM-DD` string and "today"
 * is read the same way - so the threshold does not swing on a midnight
 * boundary. Nothing is printed at seven days or less: a report from yesterday
 * needs no excuse, and an undated report has no age to claim.
 */
const reviewAgeDays = computed<number | null>(() => {
  const date = text(review.value?.date);
  if (date === "") return null;
  const today = new Date().toISOString().slice(0, 10);
  const days = Math.floor((Date.parse(today) - Date.parse(date)) / 86400000);
  return Number.isFinite(days) && days > 7 ? days : null;
});

const fileLine = computed(() => {
  const markdownFile = text(record(review.value?.markdown).file);
  const file = text(review.value?.file);
  return markdownFile !== "" ? `${file} + ${markdownFile}` : file;
});

/** The history caption: the review's own line, or the legacy explanation. */
const historyCaption = computed(() => {
  const line = text(parsed.value.historyLine);
  return line !== "" ? t("review.historyLine", { line }) : t("review.historyCaption");
});

/** Runs at review time against runs live now - the legacy two-sided sentence. */
const evalsCaption = computed(() => {
  const atReview = record(review.value?.evals);
  const live = liveEvals.value;
  return t("review.evalsAtReview", {
    runs: zeroFilled(atReview.runs),
    rows: zeroFilled(atReview.rows),
    liveRuns: zeroFilled(live.runs),
    liveRows: zeroFilled(live.rows),
  });
});

/** `propose`: the uncovered violations, with their occurrence counts. */
interface ProposeView {
  label: string;
  count: string | null;
}

const propose = computed<ProposeView[]>(() =>
  board.asArray(review.value?.propose).map((raw) => {
    const item = record(raw);
    return {
      label: text(item.rule) || text(item.id) || JSON.stringify(item),
      count:
        item.count !== undefined ? t("review.occurrences", { n: int(item.count) }) : null,
    };
  }),
);

/** `decide`: the table the Rules page's verdicts come from. */
interface DecideView {
  id: string;
  status: string;
  before: string;
  after: string;
  verdict: string;
  verdictChip: string;
  nAfter: string;
  reason: string;
}

const decide = computed<DecideView[]>(() =>
  board.asArray(review.value?.decide).map((raw) => {
    const entry = record(raw);
    const verdict = text(entry.verdict) || "unknown";
    return {
      id: text(entry.id),
      status: text(entry.status) || DASH,
      before: countCell(entry.before),
      after: countCell(entry.after),
      verdict,
      verdictChip: chipClass(verdict),
      // Absent and null both print the formatter's dash: `—` says "no value",
      // where the legacy `String(null)` printed the word `null`.
      nAfter: countCell(entry.tasks_after),
      reason: text(entry.reason),
    };
  }),
);

/** `revert`: what the report took back, each with its revoke command. */
interface RevertView {
  id: string;
  reason: string;
  revoke: string;
}

const revert = computed<RevertView[]>(() =>
  board.asArray(review.value?.revert).map((raw) => {
    const item = record(raw);
    const id = text(item.id) || text(item.rule) || String(raw);
    return { id, reason: text(item.reason), revoke: `harness-review.ps1 -Revoke ${id} -Apply` };
  }),
);

/**
 * `regressions`: how many rows the report was written with, and nothing else.
 *
 * The table itself left this page for the Evals page (R13.2), so not one cell
 * of a row is drawn here any more - the bucket counts them and links across.
 * Building `minutes`/`credits` strings for rows no template reads would put two
 * formatted numbers on the board with no reader, and the point table has no row
 * for either (R3.1: a row that is not in the code does not stay in the table).
 */
const regressionCount = computed<number>(() => board.asArray(review.value?.regressions).length);

/**
 * The legacy `derivedActions`: what the registry and the summary say when the
 * report's markdown named nothing. Each line reads a guarded block, so a
 * board without `summary` pushes only what it can honestly claim.
 */
function derivedActions(): string[] {
  const actions: string[] = [];
  const statusCount = (status: string): number =>
    rules.value.filter((raw) => record(raw).status === status).length;
  const legacy = statusCount("legacy");
  const proposed = statusCount("proposed");
  const active = statusCount("active");
  if (legacy > 0) actions.push(t("action.legacy", { n: int(legacy) }));
  if (proposed > 0) actions.push(t("action.proposed", { n: int(proposed) }));
  if (active === 0) actions.push(t("action.noActive"));
  // Absent is not zero: `noEvals` claims a baseline is missing only when the
  // summary actually says no run is recorded.
  if (board.asNumber(liveEvals.value.runs) === 0) {
    actions.push(t("action.noEvals"));
  }
  if (workP90.value.status === "red") {
    actions.push(t("action.workRed", { value: num(workP90.value.value, 1) }));
  }
  if (fixShare.value.status === "red") {
    actions.push(t("action.fixRed", { value: num(fixShare.value.value, 1) }));
  }
  return actions;
}

/** Whether a block the derived list reads has failed; it silences the fallback. */
const derivedBlocked = computed(
  () => rulesError.value !== null || evalsError.value !== null || kpiError.value !== null,
);

/**
 * The next actions: the report's own list when it has one, else the derived one
 * - and no derivation at all while a block it reads has failed, because an
 * action invented over an absent answer reads as a fact (R17.3: the list stays
 * empty and the section prints the code instead).
 */
const actions = computed<string[]>(() => {
  const next = board.asArray(parsed.value.nextActions).map((action) => String(action));
  if (next.length > 0) return next;
  return derivedBlocked.value ? [] : derivedActions();
});

/** Which of the two sources the list came from - the chip beside the head. */
const actionsSource = computed(() =>
  board.asArray(parsed.value.nextActions).length > 0
    ? t("review.fromMarkdown")
    : t("review.derived"),
);

/** The caption under the actions when older files sit beside the newest. */
const moreFiles = computed(() => {
  if (review.value === null || reviews.value.length <= 1) return "";
  return t("review.moreFiles", { n: int(reviews.value.length), date: text(review.value.date) });
});

/**
 * The empty state's command: `harness-review.ps1`, located the way the legacy
 * page located it - two path segments up from the ledger's file, then
 * `scripts/`. A board with no `sources` names the bare script.
 */
const reviewCommand = computed(() => {
  const ledger = text(sources.value.ledger);
  const stateDir = ledger.replace(/[\\/][^\\/]+$/, "");
  const opencode = stateDir.replace(/[\\/][^\\/]+$/, "");
  const script = opencode !== "" ? `${opencode}\\scripts\\harness-review.ps1` : "harness-review.ps1";
  return `powershell -File ${script}`;
});

/** The reviews directory the empty state names. */
const reviewsDir = computed(() => text(sources.value.reviews));

/** The legacy copy affordance: clipboard first, the code selected as a fallback. */
async function onCopy(event: MouseEvent): Promise<void> {
  const button = event.currentTarget;
  if (!(button instanceof HTMLElement)) return;
  const command = button.dataset["copy"] ?? "";
  try {
    await navigator.clipboard.writeText(command);
    flash(button);
  } catch {
    selectCodeOf(button);
  }
}

/** `flash`: the legacy 1.1 s confirmation swap on the button itself. */
function flash(button: HTMLElement): void {
  const original = button.textContent;
  button.textContent = t("app.copied");
  window.setTimeout(() => {
    button.textContent = original;
  }, 1100);
}

/** A host without a clipboard (or a non-secure origin) gets the text selected. */
function selectCodeOf(button: HTMLElement): void {
  try {
    const code = button.parentElement?.querySelector("code");
    if (code === null || code === undefined) return;
    const range = document.createRange();
    range.selectNodeContents(code);
    const selection = window.getSelection();
    if (selection === null) return;
    selection.removeAllRanges();
    selection.addRange(range);
  } catch {
    /* no selection support: the command is still on screen to copy by hand. */
  }
}
</script>

<style scoped>
/* The stat grid and the buckets, ported from the legacy page stylesheet's blocks
   this page owns ("page-level styling belongs to page slices", base.css), then
   laid out as one data half: a 12-column grid whose two-column bucket pair
   collapses into one column below 1280 px (design.md, «Раскладка по маршрутам»). */

/* The data half. There is no actions half on this page: nothing here spends
   money or changes state, so nothing here gets a divider. */
.harness__data {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  align-items: start;
  gap: var(--space-4);
  min-width: 0;
}

.harness__data > * {
  grid-column: span 12;
  min-width: 0;
  margin-bottom: 0;
}

/* Two buckets per row from 1280 px; "Что делать" keeps the full width. */
@media (min-width: 1280px) {
  .harness__data > .bucket:not(.bucket--wide) {
    grid-column: span 6;
  }
}

.review-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 12px;
}
@media (max-width: 900px) {
  .review-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.stat {
  background: var(--panel-2);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: 8px 10px;
}
.stat .k {
  color: var(--dim);
  font-size: 10.5px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.stat .v {
  font-family: var(--mono);
  font-size: 18px;
  margin-top: 2px;
}

/* The report's age: a quiet mark beside the date, never a second heading. */
.review-age {
  margin-right: auto;
  color: var(--dim);
  font-size: 11px;
  letter-spacing: 0;
}

/* `tables.css` pins the header under the 64 px application bar, but a
   `.table-wrap` is itself a scrollport, so the header is displaced 64 px down
   and covers the first row of the decisions table. The wrapper scrolls
   sideways at 390 px and never down, so the header stays in flow inside it. */
.table-wrap thead th {
  top: 0;
}

.bucket {
  margin-bottom: 0;
}
.bucket h3 {
  display: flex;
  align-items: center;
  gap: 8px;
}
.bucket ul {
  margin: 4px 0 0;
  padding-left: 18px;
}
.bucket li {
  margin: 2px 0;
}
.nothing {
  color: var(--dim);
  font-size: 11.5px;
}

/* An empty bucket is a row, not a panel (R13.3): three of them cost 3 × 44 px
   instead of 3 × 220 px, and the page stops looking half-filled. It keeps the
   heading and its zero chip - the reader still sees that the bucket exists. */
.bucket--empty {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-3);
  min-height: 44px;
  padding: var(--space-2) var(--space-4);
  border-radius: var(--r-sm);
  background: var(--panel-2);
  background-image: none;
  box-shadow: inset 0 0 0 1px var(--line-soft);
}
.bucket--empty h3 {
  margin-bottom: 0;
}
.bucket--empty .nothing {
  margin: 0;
}

/* The regressions bucket stopped being a table (R13.2): it points at the one
   place the table lives. */
.bucket__line {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 2px 0 0;
  font-size: var(--type-small-size);
}

.reason {
  white-space: normal;
  max-width: 420px;
}
</style>
