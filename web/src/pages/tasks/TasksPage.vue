<!--
  The "Tasks" page (frontend-vue item 21): the ledger table and its side panel,
  the view the legacy client's `renderTasks` owned - the same twenty-three
  columns, the same filters, the same sort with missing values last, the same
  compact/full density switch, and the same deep link `#/tasks/<key>` that
  selects a row and opens the panel.

  What changed is the plumbing, not the behaviour:

    * the board comes from the store (`entities/app-state`), never fetched
      here - the shell subscribes `meta.shell` plus this route's blocks, and
      the `tasks.rows` block carries the whole `ledger` the table renders;
    * the three fields legacy decorated into every row are computed on copies
      by `entities/task` (Requirement 4.6), so the payload stays as the server
      wrote it - the owner test freezes one to prove it;
    * the selected row lives in the URL, not in component state: a row click
      is a `router.replace`, so the address bar, the back button and the
      panel all agree, and a bookmark `#/tasks/<key>` opens the panel cold.
      A key whose row the filters hide closes the panel - the legacy rule -
      and a key that names no row at all keeps its URL and shows nothing.

  The table renders once the `tasks.rows` block has arrived (`store.has`,
  requirement 5.9); before that it is blank, exactly as the legacy view was
  before its first payload. A filter that matches nothing is one row with the
  empty-state sentence, never "no data" over a table that simply has nothing
  to show.
-->
<template>
  <section class="panel">
    <div class="panel-head">
      <h2>{{ t('tasks.title') }}</h2>
      <div class="head-right">
        <span v-if="hasBoard" class="muted" v-html="countText" />
        <div class="seg" role="group" :aria-label="t('tasks.columns')">
          <button
            type="button"
            :class="{ on: density === 'compact' }"
            :aria-pressed="density === 'compact'"
            @click="setDensity('compact')"
            >{{ t('tasks.compact') }}</button
          >
          <button
            type="button"
            :class="{ on: density === 'full' }"
            :aria-pressed="density === 'full'"
            @click="setDensity('full')"
            >{{ t('tasks.full') }}</button
          >
        </div>
      </div>
    </div>

    <template v-if="hasBoard">
      <div class="filters">
        <div class="field grow">
          <label for="f-q">{{ t('filter.search') }}</label>
          <input id="f-q" v-model="filters.q" type="search" :placeholder="t('filter.searchHint')" />
        </div>
        <div v-if="repoValues.length > 1" class="field">
          <label for="f-repo">{{ t('filter.repo') }}</label>
          <select id="f-repo" v-model="filters.repo">
            <option value="">{{ t('filter.all') }}</option>
            <option v-for="value in repoValues" :key="value" :value="value">{{ value }}</option>
          </select>
        </div>
        <div v-if="specValues.length" class="field">
          <label for="f-spec">{{ t('filter.spec') }}</label>
          <select id="f-spec" v-model="filters.spec">
            <option value="">{{ t('filter.all') }}</option>
            <option v-for="value in specValues" :key="value" :value="value">{{ value }}</option>
          </select>
        </div>
        <div v-if="outcomeValues.length > 1" class="field">
          <label for="f-outcome">{{ t('filter.outcome') }}</label>
          <select id="f-outcome" v-model="filters.outcome">
            <option value="">{{ t('filter.all') }}</option>
            <option v-for="value in outcomeValues" :key="value" :value="value">{{ value }}</option>
          </select>
        </div>
        <div v-if="modeValues.length" class="field">
          <label for="f-mode">{{ t('filter.mode') }}</label>
          <select id="f-mode" v-model="filters.mode">
            <option value="">{{ t('filter.all') }}</option>
            <option v-for="value in modeValues" :key="value" :value="value">{{ value }}</option>
          </select>
        </div>
        <div v-if="runtimeValues.length > 1" class="field">
          <label for="f-runtime">{{ t('filter.runtime') }}</label>
          <select id="f-runtime" v-model="filters.runtime">
            <option value="">{{ t('filter.all') }}</option>
            <option v-for="value in runtimeValues" :key="value" :value="value">{{ value }}</option>
          </select>
        </div>
        <div class="field">
          <label for="f-minMax">{{ t('filter.workMin') }}</label>
          <input id="f-minMax" v-model="filters.minMax" type="number" step="1" min="0" />
        </div>
        <div class="field">
          <label for="f-maxMax">{{ t('filter.workMax') }}</label>
          <input id="f-maxMax" v-model="filters.maxMax" type="number" step="1" min="0" />
        </div>
        <button type="button" class="btn reset" @click="resetFilters">{{ t('filter.reset') }}</button>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th
                v-for="column in visibleColumns"
                :key="column.key"
                class="sortable"
                :class="{ num: column.type === 'num' }"
                :title="headerTitle(column)"
                @click="sortBy(column)"
              >
                {{ t(column.label) }}<span v-if="sort.key === column.key" class="arrow">{{
                  sort.dir === 1 ? '▲' : '▼'
                }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in sortedRows"
              :key="keyOf(row)"
              :class="{ selected: keyOf(row) === selectedKey }"
              tabindex="0"
              @click="select(keyOf(row))"
              @keydown.enter.prevent="select(keyOf(row))"
              @keydown.space.prevent="select(keyOf(row))"
            >
              <td
                v-for="column in visibleColumns"
                :key="column.key"
                :class="cellOf(row, column).cls"
                :title="cellOf(row, column).title || undefined"
              >
                <template v-if="column.key === 'task'">
                  {{ row['task'] }}
                  <svg
                    v-if="kindsOf(row).length > 0"
                    class="warn-mark"
                    width="10"
                    height="10"
                    viewBox="0 0 10 10"
                    role="img"
                    :aria-label="kindsText(row)"
                  >
                    <title>{{ kindsText(row) }}</title>
                    <path d="M5 1 L9.4 9 L0.6 9 Z" fill="#e35b5f" />
                  </svg>
                </template>
                <template v-else-if="column.key === 'outcome'">
                  <span class="chip" :class="'chip-' + outcomeStatus(row['outcome'])">{{
                    outcomeLabel(row)
                  }}</span>
                </template>
                <template v-else-if="column.key === 'claim'">
                  <span class="claim-glyph" :class="claimView(row).glyphClass" :title="claimView(row).title">{{
                    claimView(row).glyph
                  }}</span>{{ claimView(row).minutes }}
                  <span v-if="claimView(row).stale" class="chip chip-red claim-chip">{{
                    t('claim.noCommit')
                  }}</span>
                  <span v-if="claimView(row).orphan" class="chip chip-red claim-chip">{{
                    t('claim.orphan')
                  }}</span>
                </template>
                <template v-else-if="column.key === 'finalVerdict'">
                  <span v-if="verdictLabel(row)" class="chip" :class="'chip-' + verdictStatus(row['finalVerdict'])">{{
                    verdictLabel(row)
                  }}</span>
                  <span v-else class="dim">—</span>
                </template>
                <template v-else>
                  {{ cellOf(row, column).text }}
                </template>
              </td>
            </tr>
            <tr v-if="sortedRows.length === 0">
              <td :colspan="visibleColumns.length" class="empty-cell">{{ t('tasks.empty') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="caption">{{ t('tasks.caption') }}</p>
    </template>
  </section>

  <TaskPanel :row="selectedRow" :grafana-base="grafanaBase" @close="clearSelection" />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useAppState } from "@/entities/app-state";
import { useGrafanaBase } from "@/entities/grafana-link";
import { useTaskRows, type DerivedTaskRow } from "@/entities/task";
import { t } from "@/shared/i18n";
import { DASH, cellClass, compactNum, int, moneyCell, num, shortTime } from "@/shared/lib";
import { TaskPanel } from "@/widgets/task-panel";

/* ------------------------------------------------------------------ */
/* the board                                                           */
/* ------------------------------------------------------------------ */

const board = useAppState();
const route = useRoute();
const router = useRouter();

/** The Grafana base for the panel's trace link; `null` means "no link". */
const grafanaBase = useGrafanaBase();

/** A board exists: the table renders, and never half-draws before that. */
const hasBoard = computed(() => board.has(["tasks.rows"]));

/** The ledger through the store's guard: a block of the wrong shape reads empty. */
const ledger = computed(() => (hasBoard.value ? board.asArray(board.data?.["ledger"]) : []));

/** The rows with the legacy fields derived on copies (Requirement 4.6). */
const rows = useTaskRows(ledger);

/* ------------------------------------------------------------------ */
/* density                                                             */
/* ------------------------------------------------------------------ */

/** Where the density choice persists, the legacy key unchanged. */
const DENSITY_KEY = "harness.density";

type Density = "compact" | "full";

/** The stored density, `compact` for anything the list does not name. */
function storedDensity(): Density {
  try {
    return window.localStorage.getItem(DENSITY_KEY) === "full" ? "full" : "compact";
  } catch {
    return "compact";
  }
}

const density = ref<Density>(storedDensity());

/** Switches the density and persists it; private mode keeps the session choice. */
function setDensity(next: Density): void {
  density.value = next;
  try {
    window.localStorage.setItem(DENSITY_KEY, next);
  } catch {
    /* private mode: the choice lives for this session */
  }
}

/* ------------------------------------------------------------------ */
/* columns                                                             */
/* ------------------------------------------------------------------ */

/** One column of the legacy `TASK_COLUMNS`, as this table spells it. */
interface TaskColumn {
  key: string;
  label: string;
  type: "text" | "num";
  /** Compact density keeps only the columns marked here. */
  compact: boolean;
  /** What the column measures, when it needs saying; else the sort hint. */
  titleKey?: string;
}

/* The same twenty-three columns, in the same order, compact flags included:
   compact is nine columns a human can scan, full is everything the ledger
   keeps. Rubles come first in the money block - this is the bill - and Kiro
   credits are a different unit with their own column, never a ruble sign. */
const TASK_COLUMNS: readonly TaskColumn[] = [
  { key: "task", label: "col.task", type: "text", compact: true },
  { key: "taskNum", label: "col.taskNum", type: "text", compact: false },
  { key: "repo", label: "col.repo", type: "text", compact: true },
  { key: "outcome", label: "col.outcome", type: "text", compact: true },
  { key: "claim", label: "col.claim", type: "text", compact: true },
  { key: "mode", label: "col.mode", type: "text", compact: false },
  { key: "runtime", label: "col.runtime", type: "text", compact: false },
  { key: "attempts", label: "col.attempts", type: "num", compact: false },
  { key: "continuations", label: "col.continuations", type: "num", compact: false },
  { key: "gateRounds", label: "col.gateRounds", type: "num", compact: false },
  { key: "costRub", label: "col.cost", type: "num", compact: true },
  { key: "costWorkRub", label: "col.costWork", type: "num", compact: false },
  { key: "costGateRub", label: "col.costGate", type: "num", compact: false },
  { key: "credits", label: "col.credits", type: "num", compact: false },
  { key: "tokensIn", label: "col.tokensIn", type: "num", compact: false },
  { key: "tokensOut", label: "col.tokensOut", type: "num", compact: false },
  { key: "cacheRead", label: "col.cache", type: "num", compact: false },
  { key: "workMinutesMax", label: "col.workMax", type: "num", compact: false, titleKey: "tasks.workMaxTitle" },
  { key: "minutesToFirstGate", label: "col.toGate", type: "num", compact: false, titleKey: "col.toGateTitle" },
  { key: "fixRounds", label: "col.fixRounds", type: "num", compact: false },
  { key: "minutesTotal", label: "col.total", type: "num", compact: false, titleKey: "tasks.totalTitle" },
  { key: "finalVerdict", label: "col.verdict", type: "text", compact: false },
  { key: "createdAtParsed", label: "col.created", type: "text", compact: true },
];

/** The columns the current density shows. */
const visibleColumns = computed(() =>
  density.value === "full" ? TASK_COLUMNS : TASK_COLUMNS.filter((column) => column.compact),
);

/* ------------------------------------------------------------------ */
/* filters                                                             */
/* ------------------------------------------------------------------ */

/** The filter state, the legacy shape: strings, numbers as strings. */
interface TaskFilters {
  q: string;
  repo: string;
  spec: string;
  outcome: string;
  mode: string;
  runtime: string;
  minMax: string;
  maxMax: string;
}

const filters = reactive<TaskFilters>({
  q: "",
  repo: "",
  spec: "",
  outcome: "",
  mode: "",
  runtime: "",
  minMax: "",
  maxMax: "",
});

/** The distinct values a select offers, from the rows as they are derived. */
function uniqueValues(key: string): string[] {
  const values = new Set<string>();
  for (const row of rows.value) {
    const value = row[key];
    if (typeof value === "string" && value !== "") values.add(value);
  }
  return [...values].sort();
}

/* A select with no values is a dead control; the ledger simply has no such
   field filled. Repo, outcome and runtime need a choice to be worth their
   pixel; spec and mode render as soon as one value exists (legacy rules). */
const repoValues = computed(() => uniqueValues("repo"));
const specValues = computed(() => uniqueValues("specName"));
const outcomeValues = computed(() => uniqueValues("outcome"));
const modeValues = computed(() => uniqueValues("mode"));
const runtimeValues = computed(() => uniqueValues("runtime"));

/** The rows the filters keep - the legacy `filteredRows`, rule for rule. */
const filteredRows = computed(() => {
  const query = filters.q.trim().toLowerCase();
  const minMax = filters.minMax === "" ? null : Number(filters.minMax);
  const maxMax = filters.maxMax === "" ? null : Number(filters.maxMax);
  return rows.value.filter((row) => {
    if (filters.repo !== "" && row["repo"] !== filters.repo) return false;
    if (filters.spec !== "" && row.specName !== filters.spec) return false;
    if (filters.outcome !== "" && row["outcome"] !== filters.outcome) return false;
    if (filters.mode !== "" && row["mode"] !== filters.mode) return false;
    if (filters.runtime !== "" && row["runtime"] !== filters.runtime) return false;
    const work = row["workMinutesMax"];
    const workMinutes = typeof work === "number" && Number.isFinite(work) ? work : null;
    if (minMax !== null && !(workMinutes !== null && workMinutes >= minMax)) return false;
    if (maxMax !== null && !(workMinutes !== null && workMinutes <= maxMax)) return false;
    if (query !== "") {
      const haystack = [row["key"], row["task"], row["taskNum"], row["spec"], row["agent"], row["model"], row["runId"], row["parent"]]
        .filter((value): value is string => typeof value === "string" && value !== "")
        .join(" ")
        .toLowerCase();
      if (!haystack.includes(query)) return false;
    }
    return true;
  });
});

/** Clears every filter at once - the reset button's whole job. */
function resetFilters(): void {
  filters.q = "";
  filters.repo = "";
  filters.spec = "";
  filters.outcome = "";
  filters.mode = "";
  filters.runtime = "";
  filters.minMax = "";
  filters.maxMax = "";
}

/* ------------------------------------------------------------------ */
/* sorting                                                             */
/* ------------------------------------------------------------------ */

/** The sort: newest first until a header says otherwise. */
const sort = reactive<{ key: string; dir: 1 | -1 }>({ key: "createdAtParsed", dir: -1 });

/** A header click: the same key flips, a new key starts with its own default. */
function sortBy(column: TaskColumn): void {
  if (sort.key === column.key) {
    sort.dir = sort.dir === 1 ? -1 : 1;
    return;
  }
  sort.key = column.key;
  sort.dir = column.key === "createdAtParsed" || column.type === "num" ? -1 : 1;
}

/** The filtered rows in sort order: missing values last, never in the middle. */
const sortedRows = computed(() => {
  const { key, dir } = sort;
  return [...filteredRows.value].sort((left, right) => {
    const a = left[key];
    const b = right[key];
    const aMissing = a === null || a === undefined || a === "";
    const bMissing = b === null || b === undefined || b === "";
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1;
    if (bMissing) return -1;
    if (typeof a === "number" && typeof b === "number") return (a - b) * dir;
    return String(a).localeCompare(String(b), undefined, { numeric: true }) * dir;
  });
});

/** The count line: shown of total, and how many carry a violation. */
const countText = computed(() =>
  t("tasks.count", {
    shown: `<span class="mono">${sortedRows.value.length}</span>`,
    total: rows.value.length,
    violating: `<span class="mono">${sortedRows.value.filter((row) => kindsOf(row).length > 0).length}</span>`,
  }),
);

/* ------------------------------------------------------------------ */
/* cell views                                                          */
/* ------------------------------------------------------------------ */

/** A plain cell: text, its classes, and an optional tooltip. */
interface CellView {
  text: string;
  cls: string;
  title: string;
}

/** The row's key as the URL spells it. */
function keyOf(row: DerivedTaskRow): string {
  return typeof row["key"] === "string" ? row["key"] : "";
}

/** A record, or `null` - a block of the wrong shape is no block at all. */
function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A finite number, or `null`; absence is not a measurement of zero. */
function numOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** A finite number, or the stand-in the caller names. */
function numOr(value: unknown, standIn: number): number {
  return numOrNull(value) ?? standIn;
}

/** A string, or the dash - the "nothing was recorded" spelling. */
function strOrDash(value: unknown): string {
  return value === null || value === undefined || value === "" ? DASH : String(value);
}

/** The violation kinds a row carries, as strings. */
function kindsOf(row: DerivedTaskRow): string[] {
  return Array.isArray(row["violationKinds"]) ? row["violationKinds"].map((kind) => String(kind)) : [];
}

/** The kinds as a reader reads them - the warn mark's label and tooltip. */
function kindsText(row: DerivedTaskRow): string {
  return kindsOf(row)
    .map((kind) => t(`kind.${kind}`))
    .join(", ");
}

/** The outcome's chip colour: the map the legacy badge used. */
function outcomeStatus(outcome: unknown): string {
  const status: Record<string, string> = { merged: "green", closed: "neutral", active: "blue", open: "yellow" };
  return typeof outcome === "string" ? (status[outcome] ?? "neutral") : "neutral";
}

/** The outcome's label: its own word, or "unknown" when nothing was recorded. */
function outcomeLabel(row: DerivedTaskRow): string {
  return strOrDash(row["outcome"]) === DASH ? "unknown" : String(row["outcome"]);
}

/** The verdict's chip colour: approved green, requested changes red. */
function verdictStatus(verdict: unknown): string {
  if (verdict === "APPROVED") return "green";
  if (verdict === "CHANGES REQUESTED") return "red";
  return "neutral";
}

/** The verdict's label, or '' when the row records no verdict. */
function verdictLabel(row: DerivedTaskRow): string {
  const verdict = row["finalVerdict"];
  return typeof verdict === "string" && verdict !== "" ? verdict : "";
}

/** The claim cell's state: a glyph, its colour, the minutes and the red flags. */
interface ClaimView {
  glyph: string;
  glyphClass: string;
  title: string;
  minutes: string;
  stale: boolean;
  orphan: boolean;
}

function claimView(row: DerivedTaskRow): ClaimView {
  const claim = recordOf(row["claim"]) ?? {};
  const marker = claim["specMarker"];
  const inWork = marker === "~";
  const done = marker === "x";
  const minutesSinceStart = numOrNull(claim["minutesSinceStart"]);
  return {
    glyph: inWork ? "◐" : done ? "●" : "○",
    glyphClass: inWork ? "claim-glyph--work" : done ? "claim-glyph--done" : "",
    title: inWork ? t("claim.inWork") : done ? t("claim.done") : t("claim.notStarted"),
    minutes: minutesSinceStart === null ? "" : ` ${int(minutesSinceStart)} ${t("unit.min")}`,
    stale: claim["stale"] === true,
    orphan: claim["orphan"] === true,
  };
}

/** The price cell: exact, estimate, or the two combined under one `≈`. */
function priceCell(row: DerivedTaskRow): CellView {
  const costRub = numOr(row["costRub"], 0);
  const estimate = recordOf(row["creditsEstimate"]);
  const creditsRub = numOr(estimate?.["rub"], 0);
  const hasEstimate = estimate !== null && estimate["rub"] !== null && estimate["rub"] !== undefined;
  const credits = num(numOr(row["credits"], 0), 2);
  const rateRef = String(estimate?.["rateRef"] ?? "");
  if (row.isPriced && hasEstimate) {
    return {
      text: `≈ ${moneyCell(costRub + creditsRub)}`,
      cls: "num",
      title: t("col.priceTitleBoth", {
        exact: `${moneyCell(costRub)} ${t("unit.rub")}`,
        est: `${moneyCell(creditsRub)} ${t("unit.rub")}`,
        credits,
        ref: rateRef,
      }),
    };
  }
  if (row.isPriced) return { text: moneyCell(costRub), cls: "num", title: "" };
  if (hasEstimate) {
    return {
      text: `≈ ${moneyCell(creditsRub)}`,
      cls: "num estimate",
      title: t("col.priceTitleEstimateOnly", {
        est: `${moneyCell(creditsRub)} ${t("unit.rub")}`,
        credits,
        ref: rateRef,
      }),
    };
  }
  return { text: DASH, cls: "num dim", title: "" };
}

/** A ruble cell: the figure when priced, a dash with its reason when not. */
function rubCell(value: unknown, priced: boolean): CellView {
  return {
    text: priced ? moneyCell(value) : DASH,
    cls: cellClass("num", priced ? "" : "dim"),
    title: priced ? "" : t("value.notPriced"),
  };
}

/* A dispatched task cannot have consumed zero input or output tokens: a
   stored zero is the producer's "not collected", so it is shown as unknown.
   A zero cache read is real, and stays a zero. */
function tokenCell(value: unknown, key: string): CellView {
  const missing = value === null || value === undefined || (value === 0 && key !== "cacheRead");
  if (missing) return { text: DASH, cls: "num dim", title: t("field.tokensMissing") };
  return { text: compactNum(value), cls: "num", title: "" };
}

/** A minutes cell: the value, its hours when it has them, and its band. */
function minutesCell(value: unknown, titleKey: string, band: number | null): CellView {
  if (value === null || value === undefined) return { text: DASH, cls: "num dim", title: "" };
  const minutes = numOrNull(value) ?? 0;
  const hours = minutes >= 60 ? ` (${num(minutes / 60, 1)} ${t("unit.hour")})` : "";
  const viol = band !== null && minutes > band;
  return {
    text: `${num(minutes, 1)} ${t("unit.min")}${hours}`,
    cls: cellClass("num", viol ? "viol" : ""),
    title: titleKey === "" ? "" : t(titleKey),
  };
}

/** The credits tooltip: the split when it is known, the unit's story if not. */
function creditsTitle(row: DerivedTaskRow): string {
  const parts: string[] = [];
  if (row["creditsWork"] !== null && row["creditsWork"] !== undefined) {
    parts.push(`${t("field.creditsWork")} ${num(row["creditsWork"], 3)} ${t("unit.credits")}`);
  }
  if (row["creditsGate"] !== null && row["creditsGate"] !== undefined) {
    parts.push(`${t("field.creditsGate")} ${num(row["creditsGate"], 3)} ${t("unit.credits")}`);
  }
  return parts.length > 0 ? parts.join(" · ") : t("field.creditsTitle");
}

/** One cell of one row - the special columns' classes, the plain ones' everything. */
function cellOf(row: DerivedTaskRow, column: TaskColumn): CellView {
  switch (column.key) {
    case "task":
      return { text: String(row["task"] ?? ""), cls: "strong", title: "" };
    case "taskNum":
      return { text: strOrDash(row["taskNum"]), cls: "mono dim", title: "" };
    case "repo":
      return { text: strOrDash(row["repo"]), cls: "dim", title: "" };
    case "mode":
      return { text: strOrDash(row["mode"]), cls: "dim", title: "" };
    case "runtime":
      return { text: strOrDash(row["runtime"]), cls: "dim", title: "" };
    case "attempts":
      return { text: int(row["attempts"]), cls: "num", title: "" };
    case "continuations":
      return {
        text: int(row["continuations"]),
        cls: cellClass("num", numOr(row["continuations"], 0) > 0 ? "viol" : ""),
        title: "",
      };
    case "gateRounds":
      return { text: int(row["gateRounds"]), cls: "num", title: "" };
    case "costRub":
      return priceCell(row);
    case "costWorkRub":
      return rubCell(row["costWorkRub"], row.isPriced);
    case "costGateRub":
      return rubCell(row.costGateRub, row.isPriced);
    case "credits":
      return {
        text: row["credits"] === null ? DASH : num(row["credits"], 2),
        cls: cellClass("num", row["credits"] === null ? "dim" : ""),
        title: creditsTitle(row),
      };
    case "tokensIn":
      return tokenCell(row["tokensIn"], "tokensIn");
    case "tokensOut":
      return tokenCell(row["tokensOut"], "tokensOut");
    case "cacheRead":
      return tokenCell(row["cacheRead"], "cacheRead");
    case "workMinutesMax":
      return minutesCell(row["workMinutesMax"], "tasks.workMaxTitle", 30);
    case "minutesToFirstGate":
      return minutesCell(row["minutesToFirstGate"], "col.toGateTitle", 90);
    case "fixRounds":
      return { text: int(row["fixRounds"]), cls: "num", title: "" };
    case "minutesTotal":
      return minutesCell(row["minutesTotal"], "tasks.totalTitle", null);
    case "createdAtParsed":
      return { text: shortTime(row["createdAtParsed"]), cls: "mono dim", title: "" };
    default:
      return { text: "", cls: "", title: "" };
  }
}

/** The header's tooltip: what the column measures, or how to sort by it. */
function headerTitle(column: TaskColumn): string {
  if (column.titleKey !== undefined) return t(column.titleKey);
  return t("tasks.sortBy", { label: t(column.label) });
}

/* ------------------------------------------------------------------ */
/* selection                                                           */
/* ------------------------------------------------------------------ */

/** The selected row's key, straight from the address - the panel's identity. */
const selectedKey = computed(() => {
  const key = route.params["key"];
  return typeof key === "string" ? key : null;
});

/** The selected row, if the filters still show it; else the panel is closed. */
const selectedRow = computed(
  () => sortedRows.value.find((row) => keyOf(row) === selectedKey.value) ?? null,
);

/** Selects a row: the URL is the selection, so the back button agrees. */
function select(key: string): void {
  if (key === "" || key === selectedKey.value) return;
  void router.replace({ name: "tasks", params: { key } });
}

/** Closes the panel by leaving the key out of the address. */
function clearSelection(): void {
  if (selectedKey.value !== null) void router.replace({ name: "tasks", params: {} });
}

/* A key whose row the filters have hidden closes the panel - the legacy rule.
   A key that names no row at all is a stale bookmark: it keeps its URL and
   shows nothing, exactly as the legacy `openTask` refused an unknown key. */
watch(
  () => {
    const key = selectedKey.value;
    if (key === null || selectedRow.value !== null) return null;
    return rows.value.some((row) => keyOf(row) === key) ? key : null;
  },
  (hidden) => {
    if (hidden !== null) void router.replace({ name: "tasks", params: {} });
  },
);

/** Escape closes the panel, from anywhere on the page. */
function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") clearSelection();
}

onMounted(() => document.addEventListener("keydown", onKeydown));
onBeforeUnmount(() => document.removeEventListener("keydown", onKeydown));
</script>

<style scoped>
/* The filter bar, as the legacy styles carried it: labelled fields that wrap,
   the search that grows, numbers in the mono face. */
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: flex-end;
  margin-bottom: 10px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.field > label {
  color: var(--dim);
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.field input,
.field select {
  background: var(--bg-soft);
  border: 1px solid var(--line);
  border-radius: 4px;
  color: var(--text);
  font: inherit;
  font-size: 11.5px;
  padding: 4px 7px;
  min-width: 90px;
}

.field input:focus,
.field select:focus {
  outline: 1px solid var(--blue);
  border-color: var(--blue);
}

.field input[type="number"] {
  width: 82px;
  font-family: var(--mono);
}

.field.grow {
  flex: 1 1 180px;
}

.field.grow input {
  width: 100%;
}

.filters .reset {
  margin-left: auto;
}

/* The claim cell: a glyph that carries its own colour, and tight red flags. */
.claim-glyph {
  color: var(--dim);
}

.claim-glyph--work {
  color: var(--blue);
}

.claim-glyph--done {
  color: var(--green);
}

.claim-chip {
  font-size: 10px;
  padding: 1px 4px;
  margin-left: 3px;
}

/* The violation mark beside a task name: a small red wedge, baseline-aligned,
   with its reason in the tooltip for the pointer and the label for a reader. */
.warn-mark {
  vertical-align: baseline;
  margin-left: 4px;
}
</style>
