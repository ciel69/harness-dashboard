<!--
  «Покрытие» (otel-coverage): the runtime × field matrix, one mark per cell
  (R7.5, R8.6).

  **One surface, and it is the matrix.** This widget used to draw an ECharts
  heatmap above a table of sentences, and the table printed «не определяется по
  рантайму» in 36 of its 42 cells (measured 29.11.2026) - thirty-odd identical
  brown plaques from which a reader learned nothing after the first. The heatmap
  was no better as a second surface: it can only paint a point where an answer
  has series (invariant 1 forbids a point for "no data" and "not attributable"),
  so it showed one of the matrix's four states and duplicated that column's
  counts. Two encodings of one truth, one of them partial - so the canvas went
  and the matrix stayed. It is the surface that can carry all four states, the
  per-cell accessible name and the phone layout.

  **A cell is a mark, not a sentence.** `data` is a filled accent cell whose
  strength scales with the series count, with the count inside when the cell is
  wide enough for it; `no-data` is a hollow hairline box - the cell exists and is
  quiet; `not-attributable` is a diagonal hatch, because the field is not split
  by runtime at all; `unavailable` (a field whose answer was refused while the
  others landed) is a dashed negative outline. Shape carries the distinction, so
  grayscale, forced colours and a colour-blind reader keep all four apart
  (R7.5). The sentence is not lost: it is each cell's `title` and its accessible
  name, and it is written out once per state in the legend under the matrix.

  **When the stack cannot answer, the panel says so once.** The whole-matrix
  "metrics unavailable" state is the panel's empty state, not 42 cells repeating
  it: a dead stack is one fact about the board.

  Data: one instant `otelQuery` per field the catalog can split by runtime
  (`coverageQueries`; a field without a runtime label is never asked - its
  verdict comes from the catalog alone). The page shares one `range`; a change
  re-asks at once. Polling: 30 s, paused on a hidden tab (`usePolling`).
-->
<template>
  <section class="otel-coverage" data-widget="otel-coverage" :data-coverage-state="phase">
    <div class="otel-coverage__head">
      <h3 class="otel-coverage__title">{{ t("obs.coverage.title") }}</h3>
      <p class="otel-coverage__subtitle">{{ t("obs.coverage.subtitle") }}</p>
    </div>

    <EmptyState v-if="phase === 'loading'" kind="loading" for="otel-coverage">
      <template #body>{{ t("obs.coverage.loading") }}</template>
    </EmptyState>

    <EmptyState v-else-if="phase === 'unavailable'" kind="unavailable" for="otel-coverage">
      <template #body>{{ t("obs.coverage.unavailable") }}</template>
    </EmptyState>

    <template v-else>
      <div class="otel-coverage__scroll">
        <table class="otel-coverage__grid" :aria-label="t('obs.coverage.title')">
          <colgroup>
            <col class="otel-coverage__col-runtime" />
            <col v-for="field in fields" :key="field" />
          </colgroup>
          <thead>
            <tr>
              <th scope="col" class="otel-coverage__corner" aria-hidden="true"></th>
              <th
                v-for="field in fields"
                :key="field"
                scope="col"
                class="otel-coverage__colhead"
                :title="t(`obs.coverage.field.${field}`)"
              >
                {{ t(`obs.coverage.field.${field}`) }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.runtime">
              <th scope="row" class="otel-coverage__rowhead">{{ row.runtime }}</th>
              <td
                v-for="cell in row.cells"
                :key="cell.field"
                class="otel-coverage__cell"
                :data-field="cell.field"
                :data-runtime="cell.runtime"
                :data-mark="cell.mark"
                :title="cell.text"
              >
                <span
                  class="otel-coverage__mark"
                  :class="`otel-coverage__mark--${cell.mark}`"
                  :style="{ '--strength': String(cell.strength) }"
                  aria-hidden="true"
                >
                  <span v-if="cell.mark === 'data'" class="otel-coverage__count">
                    {{ cell.series }}
                  </span>
                </span>
                <!-- The sentence a cell no longer prints: its accessible name,
                     and the reason the mark is not a colour code. -->
                <span class="otel-coverage__sr">{{ cell.text }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <ul class="otel-coverage__legend" :aria-label="t('obs.coverage.legend')">
        <li
          v-for="entry in legend"
          :key="entry.mark"
          class="otel-coverage__legend-item"
          :data-mark="entry.mark"
        >
          <span
            class="otel-coverage__mark otel-coverage__mark--legend"
            :class="`otel-coverage__mark--${entry.mark}`"
            aria-hidden="true"
          />
          <span class="otel-coverage__legend-text">{{ entry.text }}</span>
        </li>
      </ul>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import type { Ref } from "vue";

import { coverageQueries, seriesMap } from "@/entities/otel";
import type { SeriesKey } from "@/entities/otel";
import { otelQuery } from "@/shared/api";
import type { Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { usePolling } from "@/shared/lib";
import { EmptyState } from "@/shared/ui/empty";

import { buildCoverageGrid, coverageLegend, fieldsOf } from "./model/grid";
import type { CoverageAnswers, CoverageGridCell } from "./model/grid";

/** The refresh period the design pins for the six OTel views (R8.6: 30 s). */
const DEFAULT_INTERVAL_MS = 30000;

interface OtelCoverageProps {
  /** The window the page shares across the six views; a change re-asks. */
  range: Ref<Range>;
  /** The refresh period, 30 s by default, paused on a hidden tab. */
  intervalMs?: number;
}

const props = defineProps<OtelCoverageProps>();

/**
 * The panel's own state. A dead refresh is a state of the panel, not of a cell:
 * `unavailable` replaces the matrix with one sentence (see the header comment).
 */
type Phase = "loading" | "ready" | "unavailable";
const phase = ref<Phase>("loading");

/** One answer per field, keyed by `SeriesKey`; `null` until the first refresh. */
const answers = ref<CoverageAnswers | null>(null);

/** The columns, in catalog order - the table's head and every row's cells. */
const fields = fieldsOf(seriesMap);

/** The cells with their marks and sentences; empty until the first answer. */
const grid = computed<CoverageGridCell[]>(() => {
  if (phase.value !== "ready") return [];
  return buildCoverageGrid(seriesMap, answers.value ?? {});
});

/** The same cells grouped by row, for the table. */
const rows = computed(() => {
  const out: Array<{ runtime: string; cells: CoverageGridCell[] }> = [];
  for (const cell of grid.value) {
    const last = out[out.length - 1];
    if (last !== undefined && last.runtime === cell.runtime) last.cells.push(cell);
    else out.push({ runtime: cell.runtime, cells: [cell] });
  }
  return out;
});

/** One legend line per state, read through `t()` so a language switch re-runs. */
const legend = computed(() => coverageLegend());

/**
 * One instant query per field the catalog can split by runtime. `expr === null`
 * means "not attributable by runtime" - no query exists for such a field, and
 * asking one would answer nothing.
 */
const attributable = coverageQueries(seriesMap).filter(
  (query): query is { field: string; runtime: string; expr: string } => query.expr !== null,
);

let inFlight = false;

/** Re-asks every attributable field and lands the answers as one object. */
async function refresh(): Promise<void> {
  if (inFlight) return;
  inFlight = true;
  try {
    const next: CoverageAnswers = {};
    const settled = await Promise.all(
      attributable.map(async (query) => {
        const answer = await otelQuery(query.expr);
        // The builder's `field` is an `Object.keys` string; the keys of the
        // catalog are exactly the `SeriesKey` union.
        return [query.field as SeriesKey, answer] as const;
      }),
    );
    for (const [field, answer] of settled) next[field] = answer;
    answers.value = next;
    phase.value = "ready";
  } catch {
    // `otelQuery` throws one error: the stack cannot answer (502/504, no
    // network). The panel then says «метрики недоступны» once - never «нет
    // данных», which would claim a quiet but reachable stack (R7.3).
    phase.value = "unavailable";
  } finally {
    inFlight = false;
  }
}

const polling = usePolling(refresh, props.intervalMs ?? DEFAULT_INTERVAL_MS);

// A new window is a new question even for an instant query: the page changes
// the period and every view re-asks (R8.6). The ref's value is replaced by the
// page; `deep` also covers an in-place resize of the same object.
watch(
  () => props.range.value,
  () => {
    void refresh();
  },
  { deep: true },
);

polling.start();

// The timer must not outlive the view.
onBeforeUnmount(() => polling.stop());
</script>

<style scoped>
/* Every colour here is a token (`tokens.css`): `--accent` for data, `--gray` for
   the two quiet states, `--neg` for the one fault. No hex is spelled in this
   file - the chart ink module is no longer involved because the widget no
   longer draws a canvas.

   Motion: one 150 ms colour ease (--dur-fast/--ease-out) when a cell's state
   changes on a refresh. Pure colour, nothing moves, so reduced motion only has
   the transition to switch off; there is no entrance animation on a polling
   board. */
.otel-coverage__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-bottom: 10px;
}

/* The title and the subtitle are the panel's header row, not a heading of the
   page: the title takes the panel step, the subtitle says *what* the matrix is
   about - quality of the data, not the business numbers above it (R12.4). */
.otel-coverage__title {
  margin: 0;
  font-size: var(--type-panel-size);
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--muted);
}

.otel-coverage__subtitle {
  margin: 0;
  font-size: var(--type-micro-size);
  color: var(--dim);
}

/* The table is wider than a phone: the matrix scrolls inside its own box
   instead of dragging the page with it, and the box takes the panel's radius so
   the scroll never shows a square corner inside a rounded panel. */
.otel-coverage__scroll {
  overflow-x: auto;
  border-radius: var(--r-md);
}

/* A scrolling box makes `thead th` sticky by the global table rule, and a head
   that pins 64 px down lands on the row underneath it (measured: it split the
   matrix between `opencode` and `codex`). This matrix is six rows tall and does
   not scroll vertically, so its head stays where it is written. */
.otel-coverage__scroll thead th {
  position: static;
}

/* No `min-width` on the table, and no fixed layout: both were the patch that
   made the heads break mid-word at 390 px («стоимо/сть», «инструм/ентов»).
   `table-layout: auto` lets the browser compute each column's floor from its
   longest *word*, so a head wraps between words and a word that does not fit
   widens its column instead of being cut; the scroll box above absorbs the
   overflow, and the row heads below stay pinned to the left edge. */
.otel-coverage__grid {
  width: 100%;
  border-collapse: separate;
  /* No horizontal spacing: the pinned row head has no gap beside it for a
     scrolled cell to show through. The 2 px padding on each cell draws the
     whitespace between marks. */
  border-spacing: 0 3px;
  font-size: 11px;
}

.otel-coverage__col-runtime {
  width: 92px;
}

.otel-coverage__corner {
  width: 92px;
}

/* Word boundaries only. `overflow-wrap: break-word` was here before and is
   exactly what split «стоимость» into «стоимо / сть» at 390 px. */
.otel-coverage__colhead {
  font-size: var(--type-micro-size);
  font-weight: 500;
  line-height: var(--type-micro-line);
  color: var(--muted);
  text-align: center;
  vertical-align: bottom;
  padding: 2px 6px 6px;
  /* The global table rule holds every head on one line (`white-space:
     nowrap`); here a head wraps between words instead. */
  white-space: normal;
  overflow-wrap: normal;
  word-break: normal;
  hyphens: manual;
}

/* The runtime a row is: pinned to the left of the scroll box, so a reader who
   has scrolled to the last column still knows which row they are on. The fill
   is the panel's own, because a pinned cell is a hole in the scrolling surface
   and the columns must pass *under* it. */
.otel-coverage__rowhead {
  position: sticky;
  left: 0;
  z-index: 2;
  background: var(--panel);
  font-family: var(--mono);
  font-size: 10.5px;
  font-weight: 400;
  color: var(--muted);
  text-align: right;
  white-space: nowrap;
  padding: 0 8px 0 4px;
}

.otel-coverage__cell {
  position: relative;
  /* A cell is a plaque, not a table cell: the ladder's smallest radius, and
     enough padding to hold the mark away from its neighbour. No background of
     its own: the zebra rule would stripe a matrix whose rows are already
     labelled, and every state is painted by its mark. */
  background: none;
  border-radius: var(--r-xs);
  padding: 2px;
  text-align: center;
  min-width: 56px;
}

/* The mark is what the cell *is*: one shape per state. */
.otel-coverage__mark {
  display: grid;
  place-items: center;
  height: 26px;
  border: 1px solid transparent;
  border-radius: var(--r-xs);
  /* The count inside must disappear on a cell too narrow for it: a number that
     does not fit is worse than no number. */
  container-type: inline-size;
  transition:
    background-color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}

/* `data`: the one loud mark on the board - the accent at the strength its count
   earns, so more series reads stronger, with the count inside in the field's
   darkest ink (6.4 : 1 at the ramp's floor, measured from the two tokens). */
.otel-coverage__mark--data {
  background: color-mix(in srgb, var(--accent) calc(var(--strength, 0.6) * 100%), transparent);
  border-color: color-mix(in srgb, var(--accent) 85%, transparent);
}

.otel-coverage__count {
  display: none;
  font: 600 10px / 1 var(--mono);
  font-variant-numeric: tabular-nums;
  color: var(--bg);
}

@container (min-width: 18px) {
  .otel-coverage__count {
    display: block;
  }
}

/* `no-data`: the cell exists and is quiet - a hairline box with the faintest
   grey wash, and no text at all. */
.otel-coverage__mark--no-data {
  background: color-mix(in srgb, var(--gray) 6%, transparent);
  border-color: color-mix(in srgb, var(--gray) 26%, transparent);
}

/* `not-attributable`: the field is not split by runtime, so the cell is hatched
   like a region that was never mapped - a fact to read, not an absence. It is
   the *majority* state in this catalog (six of seven fields), which is why it
   stays grey and quiet: the accent belongs to the column that does answer, and
   a loud hatch would make thirty-six stripes the loudest thing on the tube. */
.otel-coverage__mark--not-attributable {
  background-image: repeating-linear-gradient(
    135deg,
    color-mix(in srgb, var(--gray) 22%, transparent) 0 1px,
    transparent 1px 5px
  );
  border-color: color-mix(in srgb, var(--gray) 14%, transparent);
}

/* `unavailable`: one field's answer was refused while the others landed - the
   matrix's own fault line, in the negative ink and dashed. */
.otel-coverage__mark--unavailable {
  background: color-mix(in srgb, var(--neg) 8%, transparent);
  border: 1px dashed color-mix(in srgb, var(--neg) 55%, transparent);
}

/* The sentence the cell no longer prints. It stays in the document: a screen
   reader hears it as the cell's name, and `title` shows it to a pointer. */
.otel-coverage__sr {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
  border: 0;
}

/* The key: one line per state, each drawn with the very mark the matrix uses -
   a legend with symbols of its own would be a second encoding of the same
   states. */
.otel-coverage__legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
  margin: var(--space-3) 0 0;
  padding: 0;
  list-style: none;
  font-size: var(--type-micro-size);
  color: var(--muted);
}

.otel-coverage__legend-item {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
}

.otel-coverage__mark--legend {
  width: 22px;
  height: 14px;
  flex: 0 0 auto;
  container-type: normal;
}

@media (prefers-reduced-motion: reduce) {
  .otel-coverage__mark {
    transition: none;
  }
}

/* Forced colours drop every fill and the gradient the hatch is drawn with, so
   the four states would melt into four identical boxes. What the system leaves
   alone is the border's own shape - and the count, which only `data` has. */
@media (forced-colors: active) {
  .otel-coverage__mark--data {
    border-width: 3px;
  }

  .otel-coverage__mark--not-attributable {
    border-style: dashed;
  }

  .otel-coverage__mark--unavailable {
    border-width: 2px;
    border-style: dotted;
  }

  .otel-coverage__count {
    color: CanvasText;
  }
}
</style>
