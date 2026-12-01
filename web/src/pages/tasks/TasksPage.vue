<!--
  The "Tasks" page (frontend-vue item 21): the ledger table and its side panel,
  the view the legacy client's `renderTasks` owned - the same twenty-three
  columns, the same filters, the same sort with missing values last, the same
  compact/full density switch, and the same deep link `#/tasks/<key>` that
  selects a row and opens the panel.

  The screen carries two subjects, so it is two tabs and not one column (owner
  order, 01.12.2026): the board of specs in flight (the primary surface, open
  first) and the ledger, one click away in the head's strip. The tab lives in the
  component, not in the address: on this page the address is the *selection*, and
  a second parameter would let it describe a panel over a hidden table. A key in
  the address therefore always opens the ledger, and opening the board drops the
  key.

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
  <!-- Three sticky layers, each with its own opaque fill: the page header from
       64 px, the filters from 137 px, and the table's own head under both. The
       numbers live once, on this root, so the head's offset cannot drift from
       the band's real height. The head carries the tab strip as its second row,
       so the switch between the page's two surfaces never scrolls away. -->
  <section
    class="panel"
    data-tasks-band
    :data-band-stuck="bandStuck ? 'true' : 'false'"
    :data-filters-open="open ? 'true' : 'false'"
    :data-tab="activeTab"
  >
    <div class="panel-head">
      <div class="panel-head__row">
        <h2>{{ t('tasks.title') }}</h2>
        <div class="head-right">
          <span class="muted tasks-count" :title="countPlain" v-html="countMarkup" />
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

      <!-- The two surfaces of this screen: what is being built right now, and
           the ledger of every task row. Two, not one column: the board is the
           primary surface and the ledger is one click away (owner order,
           01.12.2026). -->
      <div class="panel-head__tabs">
        <div
          ref="tablist"
          class="tasks-tabs"
          role="tablist"
          :aria-label="t('tasks.views')"
          @keydown="onTabKeydown"
        >
          <button
            v-for="item in TABS"
            :id="`tasks-tab-${item.id}`"
            :key="item.id"
            type="button"
            role="tab"
            class="tasks-tabs__tab"
            :data-tab="item.id"
            :aria-selected="activeTab === item.id"
            :aria-controls="`tasks-panel-${item.id}`"
            :tabindex="activeTab === item.id ? 0 : -1"
            @click="selectTab(item.id)"
          >
            {{ t(item.labelKey) }}
          </button>
        </div>
      </div>
    </div>

    <!-- The board of specs in flight (sif-cards R1.1): its own block, its own
         arrival, and its own bounded surface. Its click is the page's own
         filter object, applied in the ledger below and opened there. -->
    <div
      id="tasks-panel-board"
      class="tasks-tabpanel"
      role="tabpanel"
      aria-labelledby="tasks-tab-board"
      :hidden="activeTab !== 'board'"
    >
      <SpecsInFlight @select="focusSpec" />
    </div>

    <div
      id="tasks-panel-ledger"
      class="tasks-tabpanel"
      role="tabpanel"
      aria-labelledby="tasks-tab-ledger"
      :hidden="activeTab !== 'ledger'"
    >
      <!-- The filters answer to the same block as the table: while it has not
           arrived they are drawn, disabled, and say why in their tooltip. -->
      <div
        class="filters"
        data-tasks-filters
        :aria-disabled="hasBoard ? undefined : 'true'"
        :data-block-error="blockErrorCode ?? undefined"
        :title="hasBoard ? undefined : t('tasks.blockMissing')"
      >
        <div class="filters-row">
          <div class="field grow">
            <label for="f-q">{{ t('filter.search') }}</label>
            <input
              id="f-q"
              v-model="filters.q"
              type="search"
              :placeholder="t('filter.searchHint')"
              :disabled="!hasBoard"
            />
          </div>
          <button
            type="button"
            class="btn filters-toggle"
            :aria-expanded="open"
            :disabled="!hasBoard"
            @click="open = !open"
          >
            {{ t('tasks.filters') }}
            <Chip v-if="activeCount > 0" status="neutral">{{ int(activeCount) }}</Chip>
          </button>
          <button
            v-if="hasFilters"
            type="button"
            class="btn reset"
            :disabled="!hasBoard"
            @click="resetFilters"
          >
            {{ t('filter.reset') }}
          </button>
        </div>

        <div v-if="open" class="filters-more">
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
        </div>
      </div>

      <!-- A key the ledger does not name is a stale bookmark: the address keeps
           it, and the page says which key it cannot find instead of showing
           nothing at all. -->
      <p v-if="unknownKey !== null" class="tasks-unknown-key" data-unknown-key>
        <span>{{ t('tasks.unknownKey', { key: unknownKey }) }}</span>
        <button type="button" class="btn" @click="clearSelection">{{ t('filter.reset') }}</button>
      </p>

      <template v-if="hasBoard">
        <div class="table-wrap tasks-table-wrap" :data-density="density">
          <table :data-density="density">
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
                :data-key="keyOf(row)"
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
                    <Chip
                      v-if="kindsOf(row).length > 0"
                      status="red"
                      class="warn-badge"
                      role="img"
                      :title="kindsText(row)"
                      :aria-label="kindsText(row)"
                      >{{ kindsShort(row) }}</Chip
                    >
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

      <!-- Before the block arrives there is no table at all: a section that says
           which block it is waiting for, and the failure code when there is one. -->
      <template v-else>
        <EmptyState
          :kind="blockPhase === 'failed' ? 'unavailable' : 'loading'"
          for="tasks.rows"
          data-tasks-empty
        >
          <template #title>{{ t('tasks.blockMissing') }}</template>
        </EmptyState>
        <BlockError v-if="blockErrorCode !== null" :code="blockErrorCode">{{
          t('tasks.blockError', { code: blockErrorCode })
        }}</BlockError>
      </template>
    </div>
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
import { DASH, cellClass, compactNum, int, localDateTime, moneyCell, num } from "@/shared/lib";
import { BlockError, EmptyState, blockState } from "@/shared/ui/empty";
import { Chip } from "@/shared/ui/status";
import { SpecsInFlight, type SpecsSelection } from "@/widgets/specs-in-flight";
import { TaskPanel } from "@/widgets/task-panel";

/* The block this page draws from, named once: the store is asked about it, the
   empty state is keyed to it, and the shell subscribes exactly this id. */
const TASKS_BLOCK = "tasks.rows";

/* ------------------------------------------------------------------ */
/* the board                                                           */
/* ------------------------------------------------------------------ */

const board = useAppState();
const route = useRoute();
const router = useRouter();

/** The Grafana base for the panel's trace link; `null` means "no link". */
const grafanaBase = useGrafanaBase();

/** A board exists: the table renders, and never half-draws before that. */
const hasBoard = computed(() => board.has([TASKS_BLOCK]));

/** The ledger through the store's guard: a block of the wrong shape reads empty. */
const ledger = computed(() => (hasBoard.value ? board.asArray(board.data?.["ledger"]) : []));

/** The rows with the legacy fields derived on copies (Requirement 4.6). */
const rows = useTaskRows(ledger);

/* The block's three states (foundation requirement 17.3), from the two store
   readings: waiting, failed with a code, or loaded. */
const blockStatus = computed(() => blockState(hasBoard.value, board.blockError(TASKS_BLOCK)));
const blockPhase = computed(() => blockStatus.value.phase);
const blockErrorCode = computed(() => blockStatus.value.error?.code ?? null);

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

/**
 * A click on a spec card: the page's *existing* filter object, set to the values
 * the table itself filters by (sif-cards D-4) - `specName` for the spec and
 * `repo` for the repository, never the raw `spec` path - and the ledger, which
 * is where those values act.
 *
 * The repository is set only when its field is on screen (the select renders
 * once the ledger names more than one repo): a filter that narrowed the table
 * while no control showed it would be a state the reader cannot undo. The spec
 * is always set - the spec select is the page's own control and the reset button
 * is beside it.
 */
function focusSpec(selection: SpecsSelection): void {
  if (selection.spec !== "") filters.spec = selection.spec;
  if (selection.repo !== "" && repoValues.value.length > 1) filters.repo = selection.repo;
  selectTab(KEYED_TAB);
}

/** Whether the eight filters are folded away: the search is always on screen. */
const open = ref(false);

/** The seven fields behind the button; the search is visible, so it never counts. */
const MORE_FIELDS = ["repo", "spec", "outcome", "mode", "runtime", "minMax", "maxMax"] as const;

/** How many of the folded fields are filled - the figure on the button. */
const activeCount = computed(() => MORE_FIELDS.filter((key) => filters[key] !== "").length);

/** Whether anything at all is set, the search included: the reset's condition. */
const hasFilters = computed(() => filters.q !== "" || activeCount.value > 0);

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

/** A phone has one line in the header: the count keeps its first phrase. */
const narrow = ref(false);

/** How many visible rows carry at least one violation kind. */
const violatingCount = computed(() => sortedRows.value.filter((row) => kindsOf(row).length > 0).length);

/** The count line as text: the sentence itself, no markup. */
const countPlain = computed(() =>
  t("tasks.count", {
    shown: int(sortedRows.value.length),
    total: int(rows.value.length),
    violating: int(violatingCount.value),
  }),
);

/** The count line with both figures in the mono face, for the wide header. */
const countText = computed(() =>
  t("tasks.count", {
    shown: `<span class="mono">${int(sortedRows.value.length)}</span>`,
    total: int(rows.value.length),
    violating: `<span class="mono">${int(violatingCount.value)}</span>`,
  }),
);

/** The first phrase of `countPlain` - "498 of 498 rows" - and the rest in `title`. */
const countCompact = computed(() => countPlain.value.split(" · ")[0] ?? countPlain.value);

/* Before the block arrives the header prints the dash, never a zero: a count
   over an unknown ledger is not a measurement (foundation R17.1). */
const countMarkup = computed(() => {
  if (!hasBoard.value) return DASH;
  return narrow.value ? countCompact.value : countText.value;
});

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
  return kindsOf(row).map((kind) => t(`kind.${kind}`)).join(", ");
}

/** The marker's own word: the whole list up to two kinds, the first plus "+N" beyond. */
function kindsShort(row: DerivedTaskRow): string {
  const kinds = kindsOf(row).map((kind) => t(`kind.${kind}`));
  if (kinds.length <= 2) return kinds.join(", ");
  return `${kinds[0]} +${kinds.length - 1}`;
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
      /* A reader compares the row with their own clock: local, not the UTC
         prefix `shortTime` prints. */
      return { text: localDateTime(row["createdAtParsed"]), cls: "mono dim", title: "" };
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

/* A key that names no row at all is a stale bookmark. The address keeps it -
   the URL is the selection, and rewriting it silently would hide the reason -
   so the page names the key it cannot find and offers to drop it. */
const unknownKey = computed<string | null>(() => {
  const key = selectedKey.value;
  if (key === null || !hasBoard.value) return null;
  return rows.value.some((row) => keyOf(row) === key) ? null : key;
});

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
   A key that names no row at all keeps its URL; `unknownKey` above says why. */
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

/* ------------------------------------------------------------------ */
/* the page's two surfaces                                             */
/* ------------------------------------------------------------------ */

/* The screen carries two subjects, so it is two tabs and not one column: the
   board of specs in flight - what is being built right now - and the ledger of
   every task row. The board is the primary surface and opens first; the ledger
   is one click away and never pushes it down the page (owner order, 01.12.2026).

   The tab is the screen's own state, not the address's: on this page the
   address is the *selection* (`#/tasks/<key>`), and a second parameter would let
   it describe a panel over a hidden table - the one state this page forbids.
   A key in the address therefore always means the ledger, and opening the board
   drops the key (below). */

/** The page's surfaces, in the order the strip shows them. */
type TasksTabId = "board" | "ledger";

/** One tab: its identity and the catalogue key of its label. */
interface TasksTab {
  readonly id: TasksTabId;
  readonly labelKey: string;
}

const TABS: readonly TasksTab[] = [
  { id: "board", labelKey: "tasks.tab.board" },
  { id: "ledger", labelKey: "tasks.tab.ledger" },
];

/** The tab `/tasks` opens, and the one a click on a card switches to. */
const DEFAULT_TAB: TasksTabId = "board";

/** The tab a key in the address forces: the row it names lives in the ledger. */
const KEYED_TAB: TasksTabId = "ledger";

/** The tab on screen; see the block comment for why it is not in the URL. */
const activeTab = ref<TasksTabId>(selectedKey.value === null ? DEFAULT_TAB : KEYED_TAB);

/** The strip, for the arrow keys' focus move. */
const tablist = ref<HTMLElement | null>(null);

/**
 * Opens a tab.
 *
 * The board has no selected row - the panel belongs to the ledger - so opening
 * the board drops the selection and the address with it, rather than leaving a
 * panel open over a surface whose rows are not on screen.
 */
function selectTab(id: TasksTabId): void {
  if (activeTab.value !== id) activeTab.value = id;
  if (id === DEFAULT_TAB) clearSelection();
}

/** Moves the focus with the selection (automatic activation). */
function focusTab(id: TasksTabId): void {
  tablist.value?.querySelector<HTMLElement>(`[data-tab="${id}"]`)?.focus();
}

/**
 * Arrow keys, Home and End: the strip's whole keyboard contract.
 *
 * The keys are handled on the tablist rather than on each tab because the
 * roving `tabindex` leaves exactly one tab focusable; a handler per tab would
 * stop firing the moment focus sat on a `tabindex="-1"` cell.
 */
function onTabKeydown(event: KeyboardEvent): void {
  const at = TABS.findIndex((item) => item.id === activeTab.value);
  let next: number;
  switch (event.key) {
    case "ArrowRight":
      next = (at + 1) % TABS.length;
      break;
    case "ArrowLeft":
      next = (at - 1 + TABS.length) % TABS.length;
      break;
    case "Home":
      next = 0;
      break;
    case "End":
      next = TABS.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  const id = TABS[next].id;
  selectTab(id);
  focusTab(id);
}

/* A row can only be selected from the ledger, and a key that names one has to
   be shown by the surface that holds it: back/forward and a deep link both land
   on the ledger, never on a board with a panel floating over it. */
watch(selectedKey, (key) => {
  if (key !== null) activeTab.value = KEYED_TAB;
});

/* ------------------------------------------------------------------ */
/* the sticky band                                                     */
/* ------------------------------------------------------------------ */

/* The hairline under the band belongs to the scrolled state only: at rest the
   panels sit on the field with nothing between them. The flag is read from the
   page's own scroll, folded through one animation frame so a fast wheel does
   not queue a write per event. It trips a few pixels before the header really
   sticks - the content's top padding - which is a hint, not layout. */
const bandStuck = ref(false);

/** The frame a scroll write is waiting on; `0` when none is scheduled. */
let scrollFrame = 0;

function onScroll(): void {
  if (scrollFrame !== 0) return;
  scrollFrame = window.requestAnimationFrame(() => {
    scrollFrame = 0;
    bandStuck.value = window.scrollY > 0;
  });
}

/** The phone measurement the header folds into; absent in a bare DOM. */
let narrowQuery: MediaQueryList | null = null;

function onNarrowChange(event: MediaQueryListEvent): void {
  narrow.value = event.matches;
}

/** Escape closes the panel, from anywhere on the page. */
function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") clearSelection();
}

onMounted(() => {
  document.addEventListener("keydown", onKeydown);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
  /* `matchMedia` is absent from a bare DOM (jsdom): a page mounted without it
     keeps the wide header, which is the layout the tests describe. */
  if (typeof window.matchMedia === "function") {
    narrowQuery = window.matchMedia("(max-width: 639px)");
    narrow.value = narrowQuery.matches;
    narrowQuery.addEventListener("change", onNarrowChange);
  }
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  window.removeEventListener("scroll", onScroll);
  if (scrollFrame !== 0) window.cancelAnimationFrame(scrollFrame);
  scrollFrame = 0;
  narrowQuery?.removeEventListener("change", onNarrowChange);
  narrowQuery = null;
});
</script>

<style scoped>
/* ------------------------------------------------------------------ *
 * the sticky band                                                      *
 * ------------------------------------------------------------------ *
 * Three layers, three opaque fills: the page header from 64 px, the
 * filters from 120 px, the table's own head from 164 px. The numbers
 * live once, here on the page root, so the head's offset cannot drift
 * from the band's real height - it is derived, never typed twice.     */

section[data-tasks-band] {
  --tasks-band-top: 64px;
  --tasks-band-header-h: 73px;
  --tasks-band-filters-h: 44px;
  --tasks-band-h: calc(var(--tasks-band-header-h) + var(--tasks-band-filters-h));
}

/* The open band is its content plus a 12 px foot, and nothing else: one 32 px
   row of controls, an 8 px gap, then the field grid - two rows at four columns
   (32 + 8 + 72 + 12 = 124 px), three at three (164 px), four at two (204 px).
   The number is the content's own height, so the fields never spill over the
   table, and the head below follows `--tasks-band-h` wherever it goes.

   The first draft declared 132 px here, carried over from the design's
   pre-layout sentence. Measured, 132 was 8 px taller than its content: the
   grid's bottom sat 20 px above the band's foot instead of 12, and the extra
   8 px belonged to no element - a flex column does not stretch its children.
   The two narrower widths had always been exact, so the widest one now is
   too. */
section[data-tasks-band][data-filters-open="true"] {
  --tasks-band-filters-h: 124px;
}

@media (max-width: 1079px) {
  section[data-tasks-band][data-filters-open="true"] {
    --tasks-band-filters-h: 164px;
  }
}

@media (max-width: 639px) {
  section[data-tasks-band][data-filters-open="true"] {
    --tasks-band-filters-h: 204px;
  }
}

/* The header of the panel, pinned, in two rows: the page's title and figures,
   then the strip that switches its two surfaces. It bleeds over the panel's
   16 px padding so no row can travel through the gutters beside it. The height
   is declared, not grown: 8 px of air + a 32 px title row + a 33 px tab strip
   (32 px cells on a 1 px rule) - and every offset below is derived from it. */
.panel-head {
  position: sticky;
  top: var(--tasks-band-top);
  z-index: 2;
  display: flex;
  flex-direction: column;
  flex-wrap: nowrap;
  align-items: stretch;
  justify-content: flex-start;
  gap: 0;
  height: var(--tasks-band-header-h);
  margin: -16px -16px 0;
  padding: 8px 16px 0;
  background: var(--panel);
  border-radius: var(--radius) var(--radius) 0 0;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
  overflow: visible;
  min-width: 0;
}

/* One line, always: a wrap would change the head's height and desync every
   offset below it. */
.panel-head__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: nowrap;
  gap: var(--space-3);
  height: 32px;
  min-width: 0;
}

.panel-head__tabs {
  height: 33px;
  min-width: 0;
}

.panel-head h2 {
  flex: 0 0 auto;
}

.head-right {
  flex-wrap: nowrap;
  min-width: 0;
}

/* The counter is the one thing that may give way on a narrow window. */
.tasks-count {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ------------------------------------------------------------------ *
 * the tab strip                                                       *
 * ------------------------------------------------------------------ */

/* The same vocabulary the agents page's strip uses, because it is the same
   control: one rule on the panel's own fill, `--raised` for the open cell, and
   the one `--accent` bar under it. Two cells fit any width this page renders, so
   the strip never scrolls sideways. */
.tasks-tabs {
  display: flex;
  gap: var(--space-1);
  height: 33px;
  border-bottom: 1px solid var(--line);
  overflow: visible;
}

.tasks-tabs__tab {
  position: relative;
  flex: 0 0 auto;
  height: 32px;
  padding: 0 var(--space-3);
  border: 0;
  border-radius: var(--r-sm) var(--r-sm) 0 0;
  background: none;
  color: var(--muted);
  font: 500 var(--type-small-size) / 1 var(--sans);
  white-space: nowrap;
  cursor: pointer;
  transition:
    color var(--dur-fast) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .tasks-tabs__tab:hover {
    color: var(--ink);
    background: var(--bg-soft);
  }
}

.tasks-tabs__tab[aria-selected="true"] {
  color: var(--ink);
  background: var(--raised);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
}

/* The bar sits on the strip's own rule, one pixel below the cell's box, so the
   open tab reads as part of the line rather than floating above it. */
.tasks-tabs__tab[aria-selected="true"]::after {
  content: "";
  position: absolute;
  right: 0;
  bottom: -1px;
  left: 0;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: var(--accent);
}

.tasks-tabs__tab:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

/* The surface under the strip: one panel's worth of air above it, never a
   second fill of its own. */
.tasks-tabpanel {
  padding-top: var(--space-3);
  min-width: 0;
}


/* The counter is the one thing that may give way on a narrow window. */
.tasks-count {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* The hairline belongs to the scrolled state: at rest the band sits on the
   panel with nothing between them, and a line there would be a border for a
   surface that has none. The shadow is the wide, faint part of level 1. */
[data-band-stuck="true"] [data-tasks-filters] {
  box-shadow: 0 1px 0 var(--line), 0 34px 66px -46px #000;
}

/* ------------------------------------------------------------------ *
 * filters                                                             *
 * ------------------------------------------------------------------ */

/* The second layer of the band. Always drawn, even before the block arrives:
   a bar that appears and disappears moves the table under the reader's eyes. */
.filters {
  position: sticky;
  top: calc(var(--tasks-band-top) + var(--tasks-band-header-h));
  z-index: 2;
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: var(--tasks-band-filters-h);
  margin: 0 -16px;
  padding: 0 16px 12px;
  background: var(--panel);
  overflow: visible;
}

.filters-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.filters-more {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px 12px;
  min-width: 0;
}

@media (max-width: 1079px) {
  .filters-more {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 639px) {
  .filters-more {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

/* A field is one 32 px line: the label leads, the control takes the rest. A
   stacked label would put 46 px into a 32 px row and push the band out of its
   declared height. */
.field {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  height: 32px;
  min-width: 0;
}

.field > label {
  color: var(--dim);
  font-size: var(--type-micro-size);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.field input,
.field select {
  width: 100%;
  height: 32px;
  min-width: 0;
  background: var(--bg-soft);
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  color: var(--text);
  font: inherit;
  font-size: var(--type-small-size);
  padding: 0 8px;
}

.field input[type="number"] {
  font-family: var(--mono);
}

.field input:disabled,
.field select:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.field :is(input, select):focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.field.grow {
  flex: 1 1 240px;
  max-width: 420px;
  min-width: 0;
}

/* A focused field is never parked under the band: the browser stops short of
   the header's bottom edge instead of at the window's top. */
.panel-head :is(button, input, select, a),
[data-tasks-filters] :is(button, input, select, a),
[data-unknown-key] button {
  scroll-margin-top: calc(var(--tasks-band-top) + var(--tasks-band-header-h) + 8px);
}

/* ------------------------------------------------------------------ *
 * the table: one scroll                                               *
 * ------------------------------------------------------------------ */

/* The page is the scroller (R6.1). `overflow: visible` is what lets the head
   below stick to the window instead of to a box the height of the table. */
.table-wrap.tasks-table-wrap {
  overflow: visible;
  border-radius: var(--radius);
}

/* Twenty-three columns need a horizontal run of their own. The wrapper is then
   a scroll container, and a sticky head inside one parks at its own top edge -
   five rows above the header, not under the band - so it stops being sticky
   here on purpose (design.md, "Разрыв по ширине": the head gives way where the
   table needs a second axis). */
.tasks-table-wrap[data-density="full"] {
  overflow-x: auto;
}

.tasks-table-wrap[data-density="full"] thead th {
  position: static;
}

/* The head is the third layer: it parks under the band, not under the app bar. */
.tasks-table-wrap thead th {
  top: calc(var(--tasks-band-top) + var(--tasks-band-h));
  z-index: 1;
}

/* Row heights are the density's: 33 px for a scan of six columns, 28 px when
   twenty-three are on screen and air is the first thing to go. */
.tasks-table-wrap table {
  font-size: var(--type-small-size);
}

.tasks-table-wrap tbody td {
  height: 33px;
  padding: 0 10px;
  vertical-align: middle;
}

.tasks-table-wrap[data-density="full"] table {
  font-size: var(--type-micro-size);
}

.tasks-table-wrap[data-density="full"] tbody td {
  height: 28px;
  padding: 0 8px;
}

/* The empty sentence is a message, not a row of data. */
.tasks-table-wrap tbody td.empty-cell {
  height: auto;
  padding: 18px;
  text-align: center;
}

/* A row's wash is one band: its ends follow the surface rule, the grid between
   them stays square. */
.tasks-table-wrap tbody tr.selected td:first-child {
  border-top-left-radius: var(--radius-sm);
  border-bottom-left-radius: var(--radius-sm);
}

.tasks-table-wrap tbody tr.selected td:last-child {
  border-top-right-radius: var(--radius-sm);
  border-bottom-right-radius: var(--radius-sm);
}

@media (hover: hover) and (pointer: fine) {
  .tasks-table-wrap tbody tr:hover td:first-child {
    border-top-left-radius: var(--radius-sm);
    border-bottom-left-radius: var(--radius-sm);
  }

  .tasks-table-wrap tbody tr:hover td:last-child {
    border-top-right-radius: var(--radius-sm);
    border-bottom-right-radius: var(--radius-sm);
  }
}

/* A row that is focused or jumped to clears the band, not just the window. */
.tasks-table-wrap tbody tr,
.caption,
[data-unknown-key] {
  scroll-margin-top: calc(var(--tasks-band-top) + var(--tasks-band-h) + 8px);
}

/* Six columns fit a desktop and not a phone; the two that go first are the
   ones the detail repeats in full. Nothing is lost - the row opens.
   `th` and `td` are spelled out rather than written as `:is(th, td)`: the
   build emits a `:-webkit-any()` twin for `:is()`, and Blink counts that twin
   as one more class, so it would outrank the head's own padding rule below. */
@media (max-width: 1079px) {
  .tasks-table-wrap[data-density="compact"] th:nth-child(2),
  .tasks-table-wrap[data-density="compact"] th:nth-child(6),
  .tasks-table-wrap[data-density="compact"] td:nth-child(2),
  .tasks-table-wrap[data-density="compact"] td:nth-child(6) {
    display: none;
  }
}

@media (max-width: 639px) {
  .tasks-table-wrap[data-density="compact"] th:nth-child(4),
  .tasks-table-wrap[data-density="compact"] td:nth-child(4) {
    display: none;
  }

  /* Fixed layout so three columns share the phone's width instead of the
     table taking its intrinsic one: the grid is 46 / 26 / 28 and the name
     gets the room the three hidden columns leave behind. */
  .tasks-table-wrap[data-density="compact"] table {
    table-layout: fixed;
    width: 100%;
  }

  .tasks-table-wrap[data-density="compact"] th,
  .tasks-table-wrap[data-density="compact"] td {
    white-space: normal;
    padding: 0 8px;
    overflow-wrap: anywhere;
  }

  .tasks-table-wrap[data-density="compact"] th:nth-child(1),
  .tasks-table-wrap[data-density="compact"] td:nth-child(1) {
    width: 46%;
  }

  .tasks-table-wrap[data-density="compact"] th:nth-child(3),
  .tasks-table-wrap[data-density="compact"] td:nth-child(3) {
    width: 26%;
  }

  .tasks-table-wrap[data-density="compact"] th:nth-child(5),
  .tasks-table-wrap[data-density="compact"] td:nth-child(5) {
    width: 28%;
  }
}

/* ------------------------------------------------------------------ *
 * the two states outside the table                                    *
 * ------------------------------------------------------------------ */

/* A bookmark the ledger does not name: a sentence with the key in it, and the
   one action that clears the address. */
.tasks-unknown-key {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin: 12px 0;
  padding: 8px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--bg-soft);
  color: var(--muted);
  font-size: var(--type-small-size);
}

/* ------------------------------------------------------------------ *
 * the table's own cells                                               *
 * ------------------------------------------------------------------ */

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
  font-size: var(--type-micro-size);
  padding: 1px 6px;
  margin-left: 4px;
}

/* The violation marker is a word, not a wedge: the reason is what a reader
   needs, so it stands beside the task name as a chip. One or two kinds print
   in full; beyond that the first one plus a count, the list in the tooltip. */
.warn-badge {
  height: 18px;
  margin-left: 6px;
  vertical-align: middle;
  cursor: help;
}

@media (max-width: 639px) {
  .panel-head {
    padding: 8px 12px 0;
  }

  /* One tab cell may lose a little of its side air, never its word: the two
     labels are the page's two surfaces and both stay whole at 390 px. */
  .tasks-tabs__tab {
    padding: 0 var(--space-2);
  }

  .filters {
    padding: 0 12px 12px;
  }

  /* The search keeps its label for a reader and loses the line it costs; the
     one remaining track then holds the input alone. */
  .filters-row .field {
    grid-template-columns: minmax(0, 1fr);
  }

  .filters-row .field > label {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .filters-row {
    gap: 6px;
  }

  .filters-toggle,
  .filters-row .reset {
    padding: 0 8px;
  }

  /* The violation chip is a whole sentence, and on a phone it wraps inside its
     pill instead of widening the table past the screen. It follows the rule
     above on purpose: same specificity, so the last one wins. */
  .warn-badge {
    height: auto;
    min-height: 18px;
    padding: 2px 6px;
    white-space: normal;
  }

  /* A body row is 33 px because a row of six columns must scan; a header of
     three keeps its own breathing room. The selector carries the same weight
     as the cell rule above, so it is the one that ends up applying. */
  .tasks-table-wrap[data-density="compact"] thead th {
    padding: 6px 8px;
  }
}
</style>
