<!--
  The «Прогоны» view (redesign-harness R14.1-R14.3): the runs the harness
  recorded, and the one place on the board where money is spent.

  The page is two halves, and the order is the point (design.md «Общий скелет
  Данные / Действия»):

    1. **Данные** - the eval matrix (rows are tasks, columns are runs in
       chronological order) and, in a panel of its own, the regressions. A pass
       followed by a fail on the same task is a regression; that table exists
       here and nowhere else (R13.2) - the Review page links to this page
       instead of repeating it.
    2. **Действия** - the regression check (task picker, a two-step Run button,
       progress, cancel, the outcome panel and the actual cost once the run
       wrote its row) and the Orca spaces of the fixture. Everything that
       changes state or spends money lives under the divider, never inside
       the data half.

  The two-step run is the guard R14.2 asks for: the first click only arms the
  button (`data-step="confirm"`), and only the second one posts. Before the
  run the cost is a promise rather than a number - `evals.runCostAfter` says
  where the amount will appear - and after it the row is found by `jobId`, the
  only key the start answer and the ledger share. A missing `jobId` (an older
  `evals.jsonl`) prints `DASH` and the same sentence: guessing "the last run of
  this task" would show another run's money.

  Both halves read the board through the store's guards, gated per block
  (live-dashboard task 14): `evals.runs` carries `evals`, `evals.setup` carries
  `evalTasks`/`orcaSpaces`, and `meta.shell` - which the shell subscribes on
  every route - carries `allowRun` and `sources`. A block that has not arrived
  reads as absent rather than as an empty measurement. `allowRun === false`
  means no button at all - a closed dashboard is not a button that answers 403.
  The golden's `<volatile>` `orcaSpaces`/`evalTasks` still read as an empty
  list, and a `spaces` block that is neither an array nor the sentinel keeps
  the legacy "restart serve.py" sentence. After a run settles, the blocks the
  run moved arrive on the socket by themselves, so the page appends the legacy
  Orca note from the frames it holds.

  Colours on this page are the ladder's (`--pos`, `--neg`, `--warn`) and the
  radii are the ladder's too (`--r-md` panels and shells, `--r-sm` controls and
  strips, `--r-xs` on a matrix plaque, pill chips).
-->
<template>
  <div class="evals">
    <h3 class="harness__divider" data-divider="data">{{ t("evals.sectionData") }}</h3>

    <div class="harness__data" data-section="data">
      <section class="panel" data-panel="evals-matrix">
        <header class="panel-head">
          <h2>{{ t("evals.title") }}</h2>
          <span class="muted">{{ metaLine.head }}<span :class="{ regression: metaLine.hasReg }">{{ metaLine.reg }}</span></span>
        </header>
        <p class="caption">{{ t("evals.caption") }}</p>

        <div v-if="evals.length === 0" class="empty-state">
          <h3>{{ t("evals.emptyTitle") }}</h3>
          <p>{{ t("evals.emptyBody", { file: evalsFile }) }}</p>
          <p>{{ t("evals.emptyStep") }}</p>
          <div class="code-block">
            <code>{{ liveRecordCommand }}</code>
            <button type="button" class="copy-btn" :data-copy="liveRecordCommand" @click="onCopy">
              {{ t("app.copy") }}
            </button>
          </div>
          <p class="caption">{{ t("evals.emptyFoot") }}</p>
        </div>

        <template v-else>
          <div class="table-wrap">
            <table class="matrix">
              <thead>
                <tr>
                  <th>{{ t("evals.colTask") }}</th>
                  <th v-for="column in matrix.columns" :key="column.id" class="run">
                    {{ column.id }}<span class="run-date">{{ localDateTime(column.at) }} · {{ t("evals.passRate", { n: column.rate }) }}</span>
                  </th>
                  <th v-if="matrix.dispatchedCount > 0" class="run">
                    {{ t("evals.colDispatched") }}<span class="run-date">{{ t("evals.colDispatchedSub") }}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="task in matrix.taskRows" :key="task.name" :data-task="task.name">
                  <td class="task-name mono">{{ task.name }}</td>
                  <td
                    v-for="(cell, index) in task.cells"
                    :key="matrix.columns[index].id"
                    :class="cell === null ? 'dim' : cell.cls"
                    :title="cell === null ? undefined : cell.title"
                  >
                    <span v-if="cell !== null" class="eval-pill">{{ cell.label }}<span class="mins">{{ cell.mins }}</span></span>
                    <template v-else>{{ DASH }}</template>
                  </td>
                  <td v-if="matrix.dispatchedCount > 0" class="dispatch-cell">
                    <template v-if="task.space !== null">
                      <span v-if="task.space.exists" class="chip chip-blue">{{ t("evals.dispatched") }}</span>
                      <span v-else class="chip chip-yellow">{{ t("evals.dispatchLost") }}</span>
                      <button
                        v-if="task.space.exists"
                        type="button"
                        class="btn judge-btn"
                        :disabled="running"
                        @click="judge(task.name)"
                      >
                        {{ t("evals.judge") }}
                      </button>
                    </template>
                    <span v-else class="dim">{{ DASH }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="matrix.dispatchedCount > 0" class="caption">{{ t("evals.dispatchHint") }}</p>
          <div class="legend">
            <span><i class="swatch swatch-pass"></i>{{ t("evals.legendPass") }}</span>
            <span><i class="swatch swatch-fail"></i>{{ t("evals.legendFail") }}</span>
            <span><i class="swatch swatch-regression"></i>{{ t("evals.legendRegression") }}</span>
          </div>
        </template>

        <BlockError v-if="runsError !== null" :code="runsError" />
      </section>

      <section v-if="runsArrived" class="panel" data-panel="evals-regressions">
        <header class="panel-head">
          <h2>{{ t("evals.regressionsHead") }}</h2>
        </header>
        <div v-if="matrix.regressions.length > 0" class="table-wrap">
          <table class="regressions">
            <thead>
              <tr>
                <th>{{ t("evals.colTask") }}</th>
                <th>{{ t("evals.colRun") }}</th>
                <th class="num">{{ t("evals.colMinutes") }}</th>
                <th class="num">{{ t("evals.colCredits") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in matrix.regressions" :key="`${item.task}\u0000${item.run}`">
                <td class="mono">{{ item.task }}</td>
                <td class="mono">{{ item.run }}</td>
                <td class="num">{{ item.minutes }}</td>
                <td class="num">{{ item.credits }}<small v-if="item.creditsKnown" class="unit">{{ t("unit.rub") }}</small></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="empty-cell">{{ t("evals.noRegressions") }}</p>
      </section>
    </div>

    <h3 class="harness__divider" data-divider="actions">{{ t("evals.sectionActions") }}</h3>

    <div class="harness__actions" data-section="actions">
      <section class="panel" data-panel="evals-run">
        <header class="panel-head">
          <h2>{{ t("evals.runHead") }}</h2>
          <span class="muted mono">{{ t("evals.runMeta", { runs: int(runCount) }) }}</span>
        </header>
        <p class="caption">{{ t("evals.runHint") }}</p>

        <div class="run-simple">
          <select v-model="picked" class="run-task" :aria-label="t('evals.pickTest')">
            <option v-for="task in tasks" :key="task" :value="task">{{ task }}</option>
          </select>
          <button
            v-if="canStart"
            type="button"
            class="btn run-main"
            :data-step="armed ? 'confirm' : 'idle'"
            :disabled="running"
            @click="onRunClick"
          >
            {{ armed ? t("evals.runStart") : t("evals.runOne") }}
          </button>
          <button v-if="canStart && armed" type="button" class="btn run-cancel" @click="disarm">
            {{ t("evals.runStop") }}
          </button>
        </div>

        <template v-if="canStart && armed">
          <p class="run-confirm">{{ t("evals.runConfirm") }}</p>
          <p class="run-cost-hint">{{ t("evals.runCostAfter") }}</p>
        </template>
        <!-- While the button asks for confirmation, the "one click" sentence
             would contradict it: the strip above says what the click now costs. -->
        <p v-if="!armed" class="caption">{{ canStart ? t("evals.runOneHint") : t("evals.runOff") }}</p>

        <p v-if="running" class="run-progress">{{ progressLine }}</p>
        <div v-if="running" class="run-live">
          <button type="button" class="btn" :disabled="cancelAsked" @click="onCancel">
            {{ t("evals.runStop") }}
          </button>
        </div>
        <pre v-if="resultText !== ''" class="run-result" :data-state="resultState">{{ resultText }}<template v-if="runCost !== null"><span class="run-cost">{{ runCost.cell }}<small v-if="runCost.known">{{ t("unit.rub") }}</small></span><span v-if="!runCost.known" class="run-cost-hint">{{ t("evals.runCostAfter") }}</span></template></pre>

        <details class="run-more">
          <summary>{{ t("evals.more") }}</summary>
          <div v-for="mode in advanced" :key="mode.id" class="run-row">
            <div class="run-label">{{ mode.label }}</div>
            <div class="code-block">
              <code>{{ mode.argv }}</code>
              <button type="button" class="copy-btn" :data-copy="mode.argv" @click="onCopy">
                {{ t("app.copy") }}
              </button>
            </div>
          </div>
        </details>

        <BlockError v-if="shellError !== null" :code="shellError" />
      </section>

      <section class="panel" data-panel="evals-spaces">
        <header class="panel-head">
          <h2>{{ t("evals.spacesHead") }}</h2>
          <span class="muted mono">{{ int(spaces.length) }}</span>
        </header>
        <p class="caption">{{ t("evals.spacesHint") }}</p>
        <p v-if="spacesStale" class="caption warn-line">{{ t("evals.spacesStale") }}</p>
        <p v-else-if="spaces.length === 0" class="empty-cell">{{ t("evals.spacesEmpty") }}</p>
        <div v-else class="table-wrap">
          <table class="spaces-table">
            <thead>
              <tr>
                <th class="space-task">{{ t("evals.spaceTask") }}</th>
                <th class="space-status">{{ t("evals.spaceStatus") }}</th>
                <th>{{ t("evals.spacePath") }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="space in spaces"
                :key="`${space.key}\u0000${space.status}`"
                :data-space="space.key"
                :class="{ 'space-live': space.exists }"
              >
                <td class="mono strong">{{ space.key }}</td>
                <td><span class="chip" :class="space.chipClass">{{ space.status }}</span></td>
                <td class="mono dim space-path">
                  {{ space.path }}
                  <span v-if="!space.exists">({{ t("evals.spaceGone") }})</span>
                </td>
                <td class="num">
                  <button
                    v-if="allowRun && space.status !== 'closed'"
                    type="button"
                    class="btn space-close"
                    :disabled="running"
                    @click="closeSpace(space.task)"
                  >
                    {{ t("evals.spaceClose") }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <BlockError v-if="setupError !== null" :code="setupError" />
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { useAppState } from "@/entities/app-state";
import { useEvalRun } from "@/features/eval-run";
import { t } from "@/shared/i18n";
import { DASH, int, localDateTime, money, moneyCell, num } from "@/shared/lib";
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

/** One Orca space, narrowed from its payload record. */
interface SpaceView {
  task: string;
  key: string;
  status: string;
  chipClass: string;
  path: string;
  exists: boolean;
}

function spaceView(raw: unknown): SpaceView {
  const space = record(raw);
  const status = text(space.status) || "?";
  return {
    task: text(space.task),
    key: text(space.task) || text(space.key),
    status,
    chipClass: status === "closed" ? "chip-neutral" : "chip-blue",
    path: text(space.path) || DASH,
    exists: space.exists === true,
  };
}

/** The two blocks this page declares (`pages/evals/index.ts`) and the shell's. */
const RUNS_BLOCK = "evals.runs";
const SETUP_BLOCK = "evals.setup";
const SHELL_BLOCK = "meta.shell";

const board = useAppState();

/** Whether a block has arrived (boot or live); a missing one reads as absent. */
function arrived(id: string): boolean {
  return board.has([id]);
}

/** `evals[]` from `evals.runs`; anything but an array reads as empty. */
const evals = computed(() => (arrived(RUNS_BLOCK) ? board.asArray(board.data?.evals) : []));

/** Whether the run rows arrived at all - the matrix and regressions panels follow it. */
const runsArrived = computed(() => arrived(RUNS_BLOCK));

/**
 * The block `error` frames, one per panel that owns the block (R14, foundation
 * 17.3). A block that never arrived keeps its failure in the store's
 * `missingErrors`, so the frame prints beside the empty state rather than
 * instead of it; the regressions panel needs the row block itself and stays
 * away until it lands.
 */
const runsError = computed(() => board.blockError(RUNS_BLOCK)?.code ?? null);
const setupError = computed(() => board.blockError(SETUP_BLOCK)?.code ?? null);
const shellError = computed(() => board.blockError(SHELL_BLOCK)?.code ?? null);

/** `evalTasks[]` from `evals.setup`: the `<volatile>` sentinel reads as no options. */
const tasks = computed(() =>
  arrived(SETUP_BLOCK) ? board.asArray(board.data?.evalTasks).map((id) => String(id)) : [],
);

/** The server's `--no-run` from `meta.shell`: `false` means no button, no request. */
const allowRun = computed(() => arrived(SHELL_BLOCK) && board.data?.allowRun === true);

const { canRun, running, error, result, start, cancel } = useEvalRun({ allowRun });

/** The task the picker holds; it follows the list, oldest rule first. */
const picked = ref("");

/** True once the run button has been clicked and is waiting for confirmation. */
const armed = ref(false);

watch(
  tasks,
  (list) => {
    if (list.length === 0) {
      picked.value = "";
      return;
    }
    if (!list.includes(picked.value)) picked.value = list[0];
  },
  { immediate: true },
);

/** A confirmation belongs to one task and one run: changing either drops it. */
watch([picked, running], () => {
  armed.value = false;
});

/** The button exists only when runs are open AND a task is there to run. */
const canStart = computed(() => canRun.value && tasks.value.length > 0);

/** The two-step guard of R14.2: the first click arms, the second one posts. */
function onRunClick(): void {
  if (!armed.value) {
    armed.value = true;
    return;
  }
  armed.value = false;
  startRun();
}

/** Cancel of the confirmation: no request is sent, the button returns to idle. */
function disarm(): void {
  armed.value = false;
}

/** How many distinct runs the ledger holds - the run panel's meta line. */
const runCount = computed(() => new Set(evals.value.map((raw) => record(raw).run)).size);

/** The file the empty state names, or the default the legacy page fell back to. */
const evalsFile = computed(
  () => (arrived(SHELL_BLOCK) ? text(record(board.data?.sources).evals) : "") || "evals.jsonl",
);

/** `orcaSpaces`, narrowed: the raw block, kept apart for the stale check. */
const spacesRaw = computed<unknown>(() =>
  arrived(SETUP_BLOCK) ? board.data?.orcaSpaces : undefined,
);

/**
 * A spaces block that is neither an array nor the `<volatile>` sentinel is an
 * older server: the legacy "restart serve.py" sentence, and nothing else.
 * The sentinel itself reads as an empty list, the way the guards promise.
 */
const spacesStale = computed(() => {
  const value = spacesRaw.value;
  return value !== undefined && !board.isVolatile(value) && !Array.isArray(value);
});

/** The open spaces the section lists - the legacy `open` filter. */
const spaces = computed(() =>
  board
    .asArray(spacesRaw.value)
    .map(spaceView)
    .filter((space) => space.status !== "closed" || space.exists),
);

/** The dispatched column: open spaces that name a task (legacy `dispatched`). */
const dispatched = computed(() => {
  const map = new Map<string, SpaceView>();
  for (const space of board.asArray(spacesRaw.value).map(spaceView)) {
    if (space.status !== "closed" && space.task !== "") map.set(space.task, space);
  }
  return map;
});

/** One matrix column: a run, its date and its pass rate. */
interface RunColumn {
  id: string;
  at: string;
  /** The rate as the formatter's string: a percentage-like ratio, `num(v, 0)`. */
  rate: string;
}

/** One matrix cell: a run's outcome for a task. */
interface CellView {
  label: string;
  mins: string;
  title: string;
  cls: string;
}

/** One matrix row: a task, its cell per run, and its Orca dispatch. */
interface TaskView {
  name: string;
  cells: Array<CellView | null>;
  space: SpaceView | null;
}

/** One regression: a pass that a later run turned into a fail. */
interface RegressionView {
  task: string;
  run: string;
  minutes: string;
  credits: string;
  /** False when the row carries no amount: the cell prints `DASH` and no unit. */
  creditsKnown: boolean;
}

/**
 * The whole matrix, derived in one pass - the legacy algorithm, kept step for
 * step: runs keyed and sorted by their earliest timestamp, tasks as the union
 * of the ledger's and the dispatched ones, and a regression counted only when
 * the same task passed and then failed across consecutive runs.
 */
const matrix = computed(() => {
  interface RunInfo {
    id: string;
    at: string;
    pass: number;
    fail: number;
    total: number;
  }
  const runInfo = new Map<string, RunInfo>();
  for (const raw of evals.value) {
    const row = record(raw);
    const id = text(row.run);
    let info = runInfo.get(id);
    if (info === undefined) {
      info = { id, at: text(row.atParsed), pass: 0, fail: 0, total: 0 };
      runInfo.set(id, info);
    }
    info.total += 1;
    const at = text(row.atParsed);
    if (at !== "" && (info.at === "" || at < info.at)) info.at = at;
    if (row.result === "pass") info.pass += 1;
    else if (row.result === "fail") info.fail += 1;
  }
  const runs = [...runInfo.values()].sort(
    (left, right) => left.at.localeCompare(right.at) || left.id.localeCompare(right.id),
  );

  const cellKey = (run: string, task: string): string => `${run}\u0000${task}`;
  const cells = new Map<string, Record<string, unknown>>();
  for (const raw of evals.value) {
    const row = record(raw);
    cells.set(cellKey(text(row.run), text(row.task)), row);
  }

  const names = new Set<string>();
  for (const raw of evals.value) names.add(text(record(raw).task));
  for (const task of dispatched.value.keys()) names.add(task);
  const taskNames = [...names].sort((left, right) => left.localeCompare(right, undefined, { numeric: true }));

  const regressions: RegressionView[] = [];
  const regressionCells = new Set<string>();
  for (const task of taskNames) {
    let previous: Record<string, unknown> | null = null;
    for (const run of runs) {
      const cell = cells.get(cellKey(run.id, task));
      if (cell === undefined) continue;
      if (previous !== null && previous.result === "pass" && cell.result === "fail") {
        regressionCells.add(cellKey(run.id, task));
        regressions.push({
          task,
          run: run.id,
          minutes: num(cell.minutes, 1),
          credits: moneyCell(cell.credits),
          creditsKnown: cell.credits !== null && cell.credits !== undefined,
        });
      }
      previous = cell;
    }
  }

  const columns: RunColumn[] = runs.map((run) => ({
    id: run.id,
    at: run.at,
    // A percent is a fractional measurement, and the builder prints it: the
    // template interpolates the string, never the raw ratio (`num(v, 0)`).
    rate: num(run.total > 0 ? (100 * run.pass) / run.total : 0, 0),
  }));

  const taskRows: TaskView[] = taskNames.map((name) => ({
    name,
    cells: runs.map((run) => {
      const cell = cells.get(cellKey(run.id, name));
      if (cell === undefined) return null;
      const isRegression = regressionCells.has(cellKey(run.id, name));
      return {
        label: `${isRegression ? "\u25bc " : ""}${text(cell.result) || "?"}`,
        mins: `${num(cell.minutes, 1)}m`,
        title: t("evals.cellTitle", {
          task: name,
          run: run.id,
          result: text(cell.result) || "?",
          minutes:
            cell.minutes !== null
              ? `${num(cell.minutes, 1)} ${t("unit.min")}`
              : t("evals.minutesMissing"),
          credits: cell.credits !== null ? `, ${money(cell.credits)}` : "",
          regression: isRegression ? t("evals.regressionNote") : "",
        }),
        cls: isRegression ? "cell-regression" : cell.result === "pass" ? "cell-pass" : "cell-fail",
      };
    }),
    space: dispatched.value.get(name) ?? null,
  }));

  return {
    columns,
    taskRows,
    regressions,
    dispatchedCount: dispatched.value.size,
    runsCount: runs.length,
    rowsCount: evals.value.length,
    tasksCount: taskNames.length,
  };
});

/** The matrix meta line: the counts, then the regressions word - red when it counts one. */
const metaLine = computed(() => {
  const view = matrix.value;
  // The legacy empty branch replaced the whole meta line with one word.
  if (view.rowsCount === 0) return { head: t("evals.noRuns"), reg: "", hasReg: false };
  const hasReg = view.regressions.length > 0;
  const reg = hasReg ? t("evals.regressions", { n: int(view.regressions.length) }) : t("evals.noRegressions");
  // The legacy sentence keeps its own separators; the word itself is the span
  // so a regression can be red without a second sentence to keep in step.
  const head = t("evals.meta", {
    runs: view.runsCount,
    rows: view.rowsCount,
    tasks: view.tasksCount,
    reg: "",
  });
  return { head, reg, hasReg };
});

/** The copyable commands of the Advanced section - the legacy argv spellings. */
function evalArgv(mode: "control" | "compare" | "check", task: string): string {
  const base = "powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1";
  if (mode === "control") return `${base} -Control`;
  if (mode === "compare") return `${base} -Compare`;
  return `${base} -CheckResult -Task ${task || "<task>"} -Record`;
}

const advanced = computed(() => {
  const first = tasks.value[0] ?? "";
  return [
    { id: "control", label: t("evals.advControl"), argv: evalArgv("control", first) },
    { id: "compare", label: t("evals.advCompare"), argv: evalArgv("compare", first) },
    { id: "check", label: t("evals.advCheck"), argv: evalArgv("check", first) },
  ];
});

/** The command the empty state shows: one recorded Live run. */
const liveRecordCommand = "powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1 -Live -Record";

/* ---- the run itself: progress, cancel, the outcome, the Orca note ---- */

/** When this run started; 0 until the first click. */
let startedAt = 0;
/** The body this run was started with, for the note that follows it. */
let lastMode: "run" | "check" | "close" | null = null;
let lastTask = "";
/** Guards a slow post-settle refresh against a newer run's panel. */
let runSeq = 0;

const elapsed = ref(0);
const settledSeconds = ref(0);
const spaceNote = ref("");
const cancelAsked = ref(false);
let ticker: number | null = null;

watch(running, (isRunning, was) => {
  if (isRunning) {
    elapsed.value = 0;
    cancelAsked.value = false;
    if (ticker === null) {
      ticker = window.setInterval(() => {
        elapsed.value = Math.max(1, Math.round((Date.now() - startedAt) / 1000));
      }, 1000);
    }
    return;
  }
  if (ticker !== null) {
    window.clearInterval(ticker);
    ticker = null;
  }
  // `was === true` is the settle of a run this page started: a refused
  // `start()` flips nothing here.
  if (was !== true) return;
  settledSeconds.value = startedAt === 0 ? 0 : Math.round((Date.now() - startedAt) / 1000);
  if (result.value === null || lastMode === null) return;
  afterSettle(runSeq, lastMode, lastTask);
});

/** The settled run whose Orca note is still to be confirmed by a frame. */
let pendingNote: { seq: number; mode: string; task: string } | null = null;

/**
 * The board the run moved - `evals.runs` (a written row) and `evals.setup` (an
 * opened or closed space) - arrives on the socket by itself: the store holds
 * whatever frames it has, and this page reads the note off that. The note is
 * rewritten when the next `evals.setup` frame lands, and no snapshot read
 * is made from here (requirement 5.1/6.2).
 */
function afterSettle(seq: number, mode: string, task: string): void {
  if (seq !== runSeq) return; // a newer run owns the panel now
  pendingNote = { seq, mode, task };
  spaceNote.value = spaceNoteFor(mode, task);
}

// A frame that moves the spaces also refreshes a note a settled run left open.
watch(spacesRaw, () => {
  const note = pendingNote;
  if (note === null || note.seq !== runSeq) return;
  spaceNote.value = spaceNoteFor(note.mode, note.task);
});

/**
 * The Orca note the legacy panel appended after a run: where the task's space
 * landed, or that a close worked - read off the refreshed board. A `check`
 * note never existed, and a run without a task has nothing to name.
 */
function spaceNoteFor(mode: string, task: string): string {
  if (task === "") return "";
  const space = board
    .asArray(board.data?.orcaSpaces)
    .map(spaceView)
    .find((item) => item.task === task);
  if (mode === "close") {
    return space !== undefined && space.status === "closed"
      ? t("evals.spaceClosedNote", { task })
      : t("evals.spaceStillOpen", { task });
  }
  if (mode !== "run") return "";
  return space !== undefined
    ? t("evals.spaceAfter", { key: space.key, status: space.status, path: space.path })
    : t("evals.spaceAfterNone", { task });
}

/** The line under the button while the run is in flight: "running… N s". */
const progressLine = computed(() =>
  elapsed.value > 0
    ? `${t("evals.runRunning")} ${int(elapsed.value)} ${t("evals.runSeconds")}`
    : t("evals.runRunning"),
);

/** The outcome panel: the head line, the notes, the output - or the failure. */
const resultText = computed(() => {
  if (error.value !== null) return t("evals.runFailed", { msg: error.value });
  const outcome = result.value;
  if (outcome === null) return "";
  const parts = [t("evals.runOutcome", { sec: int(settledSeconds.value), code: outcome.code ?? DASH })];
  // `run` and `check` are the modes whose argv writes evals.jsonl; a close
  // moves the Orca record, and the legacy "row was appended" line would be a
  // claim the close never made.
  if (outcome.ok && (lastMode === "run" || lastMode === "check")) {
    parts.push(t("evals.runWrote"));
  }
  if (/worktree is gone/i.test(outcome.output)) parts.push(t("evals.worktreeGone"));
  parts.push(outcome.output || t("evals.runNoOutput"));
  if (spaceNote.value !== "") parts.push(spaceNote.value);
  return parts.join("\n\n");
});

/**
 * The money the finished run cost, read off the row it wrote (R14.2).
 *
 * The start answer carries only `jobId`, so the row is matched by `jobId` and
 * by nothing else: a missing field, a missing row or a null amount prints
 * `DASH` with the "where the amount appears" sentence instead of borrowing the
 * last run's figure. The digits come from `moneyCell`, the same formatter the
 * matrix column uses, with the unit in its own `<small>`.
 */
const runCost = computed<{ cell: string; known: boolean } | null>(() => {
  const outcome = result.value;
  if (outcome === null || outcome.jobId === "") return null;
  const row = evals.value
    .map(record)
    .find((entry) => text(entry.jobId) === outcome.jobId);
  const credits = row?.credits ?? null;
  const known = row !== undefined && credits !== null && credits !== undefined;
  return { cell: moneyCell(known ? credits : null), known };
});

/** The panel's colour: green only for a run that ended `ok`. */
const resultState = computed(() => {
  if (error.value !== null) return "fail";
  return result.value?.ok === true ? "ok" : "fail";
});

/** The one button: dispatch, wait, judge, record - the legacy `mode: "run"`. */
function startRun(): void {
  lastMode = "run";
  lastTask = picked.value;
  startedAt = Date.now();
  runSeq += 1;
  spaceNote.value = "";
  void start({ mode: "run", task: picked.value, record: true });
}

/** Judge & write on a dispatched cell: the legacy `mode: "check"` body. */
function judge(task: string): void {
  lastMode = "check";
  lastTask = task;
  startedAt = Date.now();
  runSeq += 1;
  spaceNote.value = "";
  void start({ mode: "check", task, record: true });
}

/** Close space on an open Orca record: the legacy `mode: "close"` body. */
function closeSpace(task: string): void {
  lastMode = "close";
  lastTask = task;
  startedAt = Date.now();
  runSeq += 1;
  spaceNote.value = "";
  void start({ mode: "close", task, record: false });
}

function onCancel(): void {
  cancelAsked.value = true;
  cancel();
}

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

onBeforeUnmount(() => {
  if (ticker !== null) window.clearInterval(ticker);
});
</script>

<style scoped>
/* The run panel, the matrix, the regressions and the Orca spaces, ported from
   the legacy page stylesheet's blocks this page owns ("page-level styling
   belongs to page slices", base.css). Every colour is a token from
   `tokens.css`; every radius is a step of the one ladder. */

.evals {
  min-width: 0;
}

/* ---------- the data / actions skeleton (design.md «Общий скелет») ---------- */

/* A divider is a band, not a surface: one hairline above a 40 px strip whose
   word says which half of the page follows. It is deliberately square - the
   radius ladder belongs to surfaces (design.md, «Радиусы»). */
.harness__divider {
  display: flex;
  align-items: center;
  margin: var(--space-6) 0 0;
  height: 40px;
  padding: 0;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

/* The two groups: one column each, and the gap is the only space between the
   panels inside them. `.panel` carries a bottom margin for a page that stacks
   panels directly, which a grid gap would double. */
.harness__data,
.harness__actions {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-4);
  min-width: 0;
}

.harness__data > .panel,
.harness__actions > .panel {
  margin-bottom: 0;
}

/* ---------- the run block ---------- */

.run-simple {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 4px 0 8px;
  flex-wrap: wrap;
}
.run-task {
  min-width: 180px;
  border-radius: var(--r-sm);
}
.run-main {
  font-weight: 600;
  padding: 6px 18px;
  border-radius: var(--r-sm);
}
/* The second step of the guard (R14.2): the same button, painted with the
   level the action carries. The wash is the chip's own recipe - a tone mixed
   into the surface - so no literal colour and no grey text on a coloured
   ground. */
.run-main[data-step="confirm"] {
  background: color-mix(in srgb, var(--neg) 14%, var(--panel-2));
  border-color: color-mix(in srgb, var(--neg) 45%, transparent);
  color: var(--ink);
}
@media (hover: hover) and (pointer: fine) {
  .run-main[data-step="confirm"]:hover {
    background: color-mix(in srgb, var(--neg) 20%, var(--panel-2));
    border-color: color-mix(in srgb, var(--neg) 58%, transparent);
  }
}
.run-cancel {
  border-radius: var(--r-sm);
}
/* The legacy `.run-btn:disabled`: a busy run is progress, not a dead button. */
.run-main:disabled,
.judge-btn:disabled,
.space-close:disabled {
  opacity: 0.6;
  cursor: progress;
}
.run-progress {
  color: var(--muted);
  font-size: 12px;
  font-family: var(--mono);
}

/* The confirmation strip: two lines under the button that only appear once the
   first click was read as a question rather than as an order. */
.run-confirm {
  margin: var(--space-2) 0 0;
  padding: 7px 10px;
  border-radius: var(--r-sm);
  background: color-mix(in srgb, var(--neg) 12%, var(--panel-2));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--neg) 32%, transparent);
  color: var(--ink);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  font-weight: 600;
}
.run-cost-hint {
  margin: var(--space-1) 0 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.run-live {
  display: flex;
  justify-content: flex-end;
  margin-top: 10px;
}
.run-live .btn {
  border-color: color-mix(in srgb, var(--neg) 40%, transparent);
  color: var(--neg);
  border-radius: var(--r-sm);
}
@media (hover: hover) and (pointer: fine) {
  .run-live .btn:hover {
    background: color-mix(in srgb, var(--neg) 12%, transparent);
  }
}

.run-result {
  margin: 12px 0 0;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: var(--bg);
  color: var(--muted);
  font-family: var(--mono);
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  max-height: 220px;
  overflow: auto;
}
.run-result[data-state="ok"] {
  border-color: color-mix(in srgb, var(--pos) 35%, transparent);
  color: var(--pos);
}
.run-result[data-state="fail"] {
  border-color: color-mix(in srgb, var(--neg) 38%, transparent);
  color: var(--neg);
}
/* The cost line: the digits in the matrix's own formatter, the unit separate,
   and the "where the amount appears" sentence when the ledger has no amount.
   Both sit after the state colours so the tone of the panel does not reach
   them. */
.run-result .run-cost {
  display: block;
  margin-top: 10px;
  color: var(--ink);
  font-size: 12px;
}
.run-result .run-cost small {
  margin-left: 3px;
  color: var(--muted);
  font-size: 10px;
}
.run-result .run-cost-hint {
  display: block;
  margin-top: 2px;
  color: var(--muted);
  font-size: 10.5px;
}

.run-more summary {
  cursor: pointer;
  color: var(--muted);
  font-size: 12px;
  margin-top: 12px;
}
.run-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 6px 14px;
  align-items: center;
  padding: 8px 0;
  border-top: 1px solid var(--line-soft);
}
.run-row:first-child {
  border-top: 0;
}
.run-label {
  color: var(--muted);
  font-size: 12px;
}
.run-row .code-block {
  margin-top: 0;
  justify-content: flex-end;
}
.run-row code {
  font-size: 11px;
  border-radius: var(--r-sm);
}
@media (max-width: 900px) {
  .run-row {
    grid-template-columns: 1fr;
  }
  .run-row .code-block {
    justify-content: flex-start;
  }
}

/* ---------- Orca spaces ---------- */

.spaces-table {
  margin-top: 0;
}
.spaces-table th.space-task {
  width: 200px;
}
.spaces-table th.space-status {
  width: 120px;
}
.spaces-table tbody td {
  height: 36px;
  padding-top: 0;
  padding-bottom: 0;
}
.spaces-table tbody tr.space-live td {
  background: color-mix(in srgb, var(--accent) 5%, transparent);
}
.spaces-table .space-close {
  font-size: 11.5px;
  padding: 3px 9px;
  border-radius: var(--r-sm);
}
.space-path {
  white-space: normal;
  /* A workspace path is one unbreakable token; without this the spaces table's
     min-content width pushes the close button off-screen at 390 px. */
  overflow-wrap: anywhere;
  max-width: 380px;
}
.warn-line {
  color: var(--warn);
}

/* ---------- the matrix ---------- */

/* `tables.css` pins the header under the 64 px application bar, but a
   `.table-wrap` is itself a scrollport (`overflow: auto`, for the sideways
   scroll at 390 px), so the header is displaced 64 px down and covers the
   first data row - measured on this page: the header sat 65 px below the
   wrapper's top while row one sat 17 px above it. The wrapper never scrolls
   down, so inside it the header belongs in flow. */
.table-wrap thead th {
  top: 0;
}

.matrix td {
  text-align: center;
}
.matrix tbody td {
  height: 24px;
  padding-top: 0;
  padding-bottom: 0;
}
.matrix td.task-name {
  text-align: left;
}
.matrix th.run {
  text-align: center;
}
.matrix .run-date {
  display: block;
  color: var(--dim);
  font-size: 9.5px;
  font-weight: 400;
  text-transform: none;
  letter-spacing: 0;
}
.matrix td .mins {
  display: block;
  color: var(--dim);
  font-size: 10px;
}
.matrix td.dispatch-cell {
  text-align: left;
  white-space: nowrap;
}
.matrix td.dispatch-cell .chip {
  margin-right: 8px;
}
.judge-btn {
  font-size: 11px;
  padding: 2px 9px;
  border-radius: var(--r-sm);
}

.cell-pass {
  color: var(--pos);
}
.cell-fail {
  color: var(--neg);
}
.cell-regression {
  color: var(--neg);
  font-weight: 600;
}
.eval-pill {
  display: inline-block;
  min-width: 62px;
  padding: 1px 7px;
  border-radius: var(--r-xs);
}
td.cell-fail .eval-pill {
  background: color-mix(in srgb, var(--neg) 10%, transparent);
}
td.cell-regression .eval-pill {
  background: color-mix(in srgb, var(--neg) 14%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--neg) 40%, transparent);
}

/* ---------- the legend and the regressions ---------- */

.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 6px;
  color: var(--muted);
  font-size: var(--type-micro-size);
}
.legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.swatch {
  width: 9px;
  height: 9px;
  border-radius: var(--r-xs);
  display: inline-block;
}
.swatch-pass {
  background: var(--pos);
}
.swatch-fail {
  background: var(--neg);
}
/* The regression swatch is the fail's tone at half strength: a darker plaque
   reads as "the same failure, one step further" without a fourth colour. */
.swatch-regression {
  background: color-mix(in srgb, var(--neg) 55%, var(--panel));
}
.regression {
  color: var(--neg);
}

.regressions tbody td {
  height: 36px;
}
.regressions .unit {
  margin-left: 3px;
  color: var(--muted);
  font-size: 10px;
}

/* ---------- width breaks ---------- */

@media (max-width: 639px) {
  .harness__data,
  .harness__actions {
    grid-template-columns: minmax(0, 1fr);
  }
  .spaces-table th.space-task,
  .spaces-table th.space-status {
    width: auto;
  }
}
</style>
