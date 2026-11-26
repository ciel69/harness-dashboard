<!--
  «Покрытие» (otel-coverage): the runtime × field heatmap (R7.5, R8.6).

  Two surfaces, one truth. The ECharts heatmap (through `BaseChart`, the only
  road to an instance) paints the cells that carry data - and only those: an
  empty or not-attributable cell has no point, so nothing ever renders as a
  zero. The reading table under it states every cell's sentence in the widget's
  own words: «данные (N)», «нет данных», «не определяется по рантайму» or, when
  the refresh died, «метрики недоступны». The canvas cannot carry those
  sentences - a heatmap draws text only on points that exist - and a blank
  cell would leave the three states indistinguishable, which is exactly what
  R7.5 forbids.

  Data: one instant `otelQuery` per field the catalog can split by runtime
  (`coverageQueries`; a field without a runtime label is never asked - its
  verdict comes from the catalog alone). The page shares one `range`; a change
  re-asks at once. Polling: 30 s, paused on a hidden tab (`usePolling`).
-->
<template>
  <section class="otel-coverage">
    <div class="otel-coverage__head">
      <h3 class="otel-coverage__title">{{ t("obs.coverage.title") }}</h3>
      <p class="otel-coverage__subtitle">{{ t("obs.coverage.subtitle") }}</p>
    </div>

    <BaseChart
      class="otel-coverage__chart"
      :option="option"
      :state="chartState"
      :empty-text="t('obs.coverage.noData')"
      :unavailable-text="t('obs.coverage.unavailable')"
      :loading-text="t('obs.coverage.loading')"
    />

    <table v-if="rows.length > 0" class="otel-coverage__grid" :aria-label="t('obs.coverage.title')">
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
            :class="`otel-coverage__cell--${cell.styleKind}`"
            :data-field="cell.field"
            :data-runtime="cell.runtime"
            :style="cellStyle(cell.styleKind)"
          >
            {{ cell.text }}
          </td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import type { Ref } from "vue";

import { coverageQueries, seriesMap } from "@/entities/otel";
import type { CoverageCellState, SeriesKey } from "@/entities/otel";
import { otelQuery } from "@/shared/api";
import type { Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { usePolling } from "@/shared/lib";
import { BaseChart } from "@/shared/ui/chart";
import type { ChartState, EChartsOption } from "@/shared/ui/chart";

import { CELL_STYLE_PALETTE, buildCoverageGrid, chartStateOf, fieldsOf, toOption } from "./model/to-option";
import type { CoverageAnswers, CoverageGridCell } from "./model/to-option";

/** The refresh period the design pins for the six OTel views (R8.6: 30 s). */
const DEFAULT_INTERVAL_MS = 30000;

interface OtelCoverageProps {
  /** The window the page shares across the six views; a change re-asks. */
  range: Ref<Range>;
  /** The refresh period, 30 s by default, paused on a hidden tab. */
  intervalMs?: number;
}

const props = defineProps<OtelCoverageProps>();

/** The fetch cycle; the chart state is derived from it and the grid, not stored. */
type FetchState = "loading" | "ready" | "unavailable";
const fetchState = ref<FetchState>("loading");

/** One answer per field, keyed by `SeriesKey`; `null` until the first refresh. */
const answers = ref<CoverageAnswers | null>(null);

/** The columns, in catalog order - the table header and the option's x axis. */
const fields = fieldsOf(seriesMap);

/** The cells with their sentences; empty while the first refresh is in flight. */
const grid = computed<CoverageGridCell[]>(() => {
  if (fetchState.value === "loading") return [];
  return buildCoverageGrid(seriesMap, answers.value ?? {}, {
    unavailable: fetchState.value === "unavailable",
  });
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

/** The heatmap option; `null` while nothing has been answered yet. */
const option = computed<EChartsOption | null>(() => {
  if (fetchState.value === "loading") return null;
  return toOption(seriesMap, answers.value ?? {}, {
    unavailable: fetchState.value === "unavailable",
  });
});

/** Loading and unavailable come from the cycle; `ok`/`empty` from the grid. */
const chartState = computed<ChartState>(() => {
  if (fetchState.value === "loading") return "loading";
  if (fetchState.value === "unavailable") return "unavailable";
  return chartStateOf(grid.value);
});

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
    fetchState.value = "ready";
  } catch {
    // `otelQuery` throws one error: the stack cannot answer (502/504, no
    // network). Every cell then reads «метрики недоступны» - never «нет
    // данных», which would claim a quiet but reachable stack (R7.3).
    fetchState.value = "unavailable";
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

/** The chip's colors, straight from the canvas palette: one source of truth. */
function cellStyle(kind: CoverageCellState): Record<string, string> {
  const palette = CELL_STYLE_PALETTE[kind];
  return {
    background: palette.fill,
    color: palette.text,
    border: `1px solid ${palette.border}`,
  };
}
</script>

<style scoped>
/* Palette values are the app tokens (styles.css :root; the token files land
   with the app-shell task): --muted #93a4b8, --dim #7d8fa3, --radius-sm 6px.
   Cell colors come from CELL_STYLE_PALETTE in the script, so the reading
   table and the canvas cannot drift apart.
   Motion: exactly one transition - a 150 ms color ease (the tokens'
   --dur-fast/--ease-out) when a cell's state changes on a refresh. Pure
   color, nothing moves, so reduced motion is unaffected; there is no entrance
   animation on a polling board. */
.otel-coverage__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin-bottom: 10px;
}

.otel-coverage__title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: #93a4b8; /* --muted */
}

.otel-coverage__subtitle {
  margin: 0;
  font-size: 12px;
  color: #7d8fa3; /* --dim */
}

.otel-coverage__chart {
  margin-bottom: 12px;
}

/* The chart needs a box: ECharts reads the host's size on mount, and the
   ResizeObserver follows the layout afterwards. */
.otel-coverage__chart :deep(.chart__host) {
  height: 250px;
}

.otel-coverage__grid {
  width: 100%;
  border-collapse: separate;
  border-spacing: 3px;
  /* Even columns, like the heatmap's: one field reads the same width on both
     surfaces, and long sentences wrap instead of stretching the matrix. */
  table-layout: fixed;
}

.otel-coverage__corner {
  width: 92px;
}

.otel-coverage__colhead {
  font-size: 11px;
  font-weight: 500;
  color: #93a4b8; /* --muted */
  text-align: center;
  padding: 2px 4px 6px;
  overflow-wrap: break-word;
}

.otel-coverage__rowhead {
  font-family: ui-monospace, "SF Mono", "Cascadia Mono", Menlo, Consolas, monospace;
  font-size: 10.5px;
  font-weight: 400;
  color: #93a4b8; /* --muted */
  text-align: right;
  padding-right: 8px;
  white-space: nowrap;
}

.otel-coverage__cell {
  border-radius: 6px; /* --radius-sm */
  font-size: 11px;
  line-height: 1.25;
  text-align: center;
  padding: 6px 4px;
  overflow-wrap: break-word;
  transition:
    background-color 150ms cubic-bezier(0.23, 1, 0.32, 1),
    border-color 150ms cubic-bezier(0.23, 1, 0.32, 1),
    color 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
</style>
