<!--
  The «Evals» view (frontend-vue item 22): the run block and the matrix,
  ported from `renderEvalsRun` / `renderEvalSpaces` / `renderEvalAdvanced` /
  `renderEvals` in `src/main.js`.

  Two panels:

    * **Regression check** - the run block on `useEvalRun` (task 16, owned
      there and not modified here): a task picker, one Run button, progress,
      cancel, and the outcome panel. `allowRun === false` means no button at
      all - a closed dashboard is not a button that answers 403. The judge and
      close actions ride the same feature (`start()` with their own bodies),
      so every `POST /api/eval-run` this page causes goes through the one
      contract that owns the frames, the poll and the cancel.
    * **Eval matrix** - rows are tasks, columns are runs in chronological
      order, a pass followed by a fail is a regression (row + legend +
      table), and an open Orca space adds the "dispatched" column with its
      Judge & write button.

  Both halves read the board through the store's guards, gated per block
  (live-dashboard task 14): `evals.runs` carries `evals`, `evals.setup` carries
  `evalTasks`/`orcaSpaces`, and `meta.shell` - which the shell subscribes on
  every route - carries `allowRun` and `sources`. A block that has not arrived
  reads as absent rather than as an empty measurement. The golden's
  `<volatile>` `orcaSpaces`/`evalTasks` still read as an empty list
  (Requirement 9.5's negative), and a `spaces` block that is neither an array
  nor the sentinel keeps the legacy "restart serve.py" sentence - the one case
  that sentence was written for. After a run settles, the blocks the run moved
  (`evals.runs`, `evals.setup`) arrive on the socket by themselves, so the
  page appends the legacy Orca note from the frames it holds and refreshes it
  when the next `evals.setup` frame lands - never with a `/api/state` read.

  The outcome panel's head is this slice's own `evals.runOutcome` key: the
  legacy head printed the server's argv, which `useEvalRun`'s result does not
  carry, so the page states what it knows - the seconds the run took and the
  code it exited with. The legacy `runWrote` note follows a `run`/`check`
  start (the modes whose argv writes `evals.jsonl`), and a tail that says
  "worktree is gone" still gets the legacy explanation.
-->
<template>
  <div class="evals">
    <section class="panel" data-panel="evals-run">
      <header class="panel-head">
        <h2>{{ t("evals.runHead") }}</h2>
        <span class="muted mono">{{ t("evals.runMeta", { runs: runCount }) }}</span>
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
          :disabled="running"
          @click="startRun"
        >
          {{ t("evals.runOne") }}
        </button>
      </div>
      <p class="caption">{{ canStart ? t("evals.runOneHint") : t("evals.runOff") }}</p>

      <p v-if="running" class="run-progress">{{ progressLine }}</p>
      <div v-if="running" class="run-live">
        <button type="button" class="btn" :disabled="cancelAsked" @click="onCancel">
          {{ t("evals.runStop") }}
        </button>
      </div>
      <pre v-if="resultText !== ''" class="run-result" :data-state="resultState">{{ resultText }}</pre>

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
        <h3 class="spaces-head">{{ t("evals.spacesHead") }}</h3>
        <p v-if="spacesStale" class="caption warn-line">{{ t("evals.spacesStale") }}</p>
        <p v-else-if="spaces.length === 0" class="caption">{{ t("evals.spacesEmpty") }}</p>
        <table v-else class="spaces-table">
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
      </details>
    </section>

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
                  {{ column.id }}<span class="run-date">{{ shortTime(column.at) }} · {{ t("evals.passRate", { n: column.rate }) }}</span>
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

        <template v-if="matrix.regressions.length > 0">
          <h3>{{ t("evals.regressionsHead") }}</h3>
          <table>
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
                <td class="num">{{ item.credits }}</td>
              </tr>
            </tbody>
          </table>
        </template>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { useAppState } from "@/entities/app-state";
import { useEvalRun } from "@/features/eval-run";
import { t } from "@/shared/i18n";
import { DASH, money, moneyCell, num, shortTime } from "@/shared/lib";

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

/** `evalTasks[]` from `evals.setup`: the `<volatile>` sentinel reads as no options. */
const tasks = computed(() =>
  arrived(SETUP_BLOCK) ? board.asArray(board.data?.evalTasks).map((id) => String(id)) : [],
);

/** The server's `--no-run` from `meta.shell`: `false` means no button, no request. */
const allowRun = computed(() => arrived(SHELL_BLOCK) && board.data?.allowRun === true);

const { canRun, running, error, result, start, cancel } = useEvalRun({ allowRun });

/** The task the picker holds; it follows the list, oldest rule first. */
const picked = ref("");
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

/** The button exists only when runs are open AND a task is there to run. */
const canStart = computed(() => canRun.value && tasks.value.length > 0);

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
  rate: number;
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
        });
      }
      previous = cell;
    }
  }

  const columns: RunColumn[] = runs.map((run) => ({
    id: run.id,
    at: run.at,
    rate: run.total > 0 ? Math.round((100 * run.pass) / run.total) : 0,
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
  const reg = hasReg ? t("evals.regressions", { n: view.regressions.length }) : t("evals.noRegressions");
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
 * rewritten when the next `evals.setup` frame lands, and no `/api/state` read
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
    ? `${t("evals.runRunning")} ${elapsed.value} ${t("evals.runSeconds")}`
    : t("evals.runRunning"),
);

/** The outcome panel: the head line, the notes, the output - or the failure. */
const resultText = computed(() => {
  if (error.value !== null) return t("evals.runFailed", { msg: error.value });
  const outcome = result.value;
  if (outcome === null) return "";
  const parts = [t("evals.runOutcome", { sec: settledSeconds.value, code: outcome.code ?? DASH })];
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
/* The run panel, the matrix and the spaces table, ported from the legacy page
   stylesheet's blocks this page owns ("page-level styling belongs to page
   slices", base.css). */

.run-simple {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 4px 0 8px;
  flex-wrap: wrap;
}
.run-task {
  min-width: 180px;
}
.run-main {
  font-weight: 600;
  padding: 6px 18px;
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

.run-live {
  display: flex;
  justify-content: flex-end;
  margin-top: 10px;
}
.run-live .btn {
  border-color: rgba(255, 123, 123, 0.4);
  color: #ffc9c9;
}
@media (hover: hover) and (pointer: fine) {
  .run-live .btn:hover {
    background: rgba(255, 123, 123, 0.12);
  }
}

.run-result {
  margin: 12px 0 0;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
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
  border-color: rgba(95, 211, 141, 0.35);
  color: #b3ecc9;
}
.run-result[data-state="fail"] {
  border-color: rgba(255, 123, 123, 0.38);
  color: #ffc9c9;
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
}
@media (max-width: 900px) {
  .run-row {
    grid-template-columns: 1fr;
  }
  .run-row .code-block {
    justify-content: flex-start;
  }
}

.spaces-head {
  margin-top: 18px;
}
.spaces-table {
  margin-top: 8px;
}
.spaces-table tbody tr.space-live td {
  background: rgba(77, 179, 255, 0.05);
}
.spaces-table .space-close {
  font-size: 11.5px;
  padding: 3px 9px;
}
.space-path {
  white-space: normal;
  max-width: 380px;
}
.warn-line {
  color: #f4d8a3;
}

.matrix td {
  text-align: center;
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
}

.cell-pass {
  color: #b3ecc9;
}
.cell-fail {
  color: #ffbaba;
}
.cell-regression {
  color: #ff9a9a;
}
.eval-pill {
  display: inline-block;
  min-width: 62px;
  padding: 1px 7px;
  border-radius: 4px;
}
td.cell-fail .eval-pill {
  background: rgba(255, 123, 123, 0.1);
}
td.cell-regression .eval-pill {
  background: rgba(255, 123, 123, 0.14);
  box-shadow: inset 0 0 0 1px rgba(255, 123, 123, 0.4);
}

.legend {
  display: flex;
  gap: 16px;
  margin-top: 6px;
  color: var(--muted);
  font-size: 11px;
}
.legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.swatch {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
}
.swatch-pass {
  background: #3fbf8f;
}
.swatch-fail {
  background: #e35b5f;
}
.swatch-regression {
  background: #6b333b;
}
.regression {
  color: #ffbaba;
}
</style>
