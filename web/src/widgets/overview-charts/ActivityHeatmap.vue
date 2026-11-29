<!--
  The activity calendar panel (frontend-vue item 19): a year of days as cells,
  heated by the chosen metric - spend or actions - through the legacy five
  quantile greens. ECharts' calendar draws the grid; the slice's model keeps
  the boundaries, the merge of the spend parts for the tooltip, and the two
  honest absences (no block, no days).

  The metric a visitor picked is a stored preference, carried across reloads
  under the legacy `harness.heat` key: a new spelling would silently reset
  everyone to spend. The toggle re-feeds the SAME chart instance once, the
  same as a data change does.
-->
<template>
  <section class="panel heatmap-panel" data-widget="activity" :style="{ '--chart-height': `${chartHeight}px` }">
    <header class="panel-head">
      <h2>{{ titleText }}</h2>
      <div class="seg" role="group" :aria-label="t('heat.toggleMetric')">
        <button
          type="button"
          data-metric="spend"
          :class="{ on: metric === 'spend' }"
          :aria-pressed="metric === 'spend'"
          @click="chooseMetric('spend')"
        >
          {{ t("heat.metricSpendLabel") }}
        </button>
        <button
          type="button"
          data-metric="actions"
          :class="{ on: metric === 'actions' }"
          :aria-pressed="metric === 'actions'"
          @click="chooseMetric('actions')"
        >
          {{ t("heat.metricActionsLabel") }}
        </button>
      </div>
    </header>
    <div ref="chartHost" class="heatmap-chart">
      <BaseChart
        :option="chartOption"
        :empty-text="emptyText"
        :size="size"
        :group="DAY_CURSOR_GROUP"
      />
      <!-- The legend is pinned under the grid by the geometry the calendar was
           built with, not parked at the bottom of a 220 px box: a legend that
           floats 100 px below its cells explains nothing. It sits on the panel,
           below the last row, so no word can land on a cell. -->
      <p
        v-if="chartOption !== null"
        class="heat-legend"
        :style="{ top: `${legendTop}px`, left: `${geometry.left}px` }"
        data-heat-legend
      >
        <span class="heat-legend-label">{{ t("heat.legendLess") }}</span>
        <span class="heat-legend-cells" aria-hidden="true">
          <i v-for="(step, index) in HEAT_STEPS" :key="index" class="heat-swatch" :style="{ background: step }" />
        </span>
        <span class="heat-legend-label">{{ t("heat.legendMore") }}</span>
        <span class="heat-legend-metric">· {{ metricText }}</span>
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { lang, t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import {
  activityTitleOf,
  calendarChartHeight,
  calendarGeometryOf,
  calendarLegendTop,
  DEFAULT_GEOMETRY,
  HEAT_STEPS,
  toActivityOption,
  type ActivityGeometry,
  type ActivityMetric,
  type ActivityTexts,
} from "./model/activity";
import { DAY_CURSOR_GROUP } from "./model/spend";

/** The storage key the legacy view wrote the preference under - not renamed. */
const HEAT_KEY = "harness.heat";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface ActivityHeatmapProps {
  size?: ChartSize;
}

const props = defineProps<ActivityHeatmapProps>();

const store = useAppState();

/** The stored metric if it is one of the two, else the legacy default. */
function storedMetric(): ActivityMetric {
  try {
    const value = window.localStorage.getItem(HEAT_KEY);
    return value === "actions" ? "actions" : "spend";
  } catch {
    return "spend";
  }
}

const metric = ref<ActivityMetric>(storedMetric());

/** Persists the choice the way the legacy view did; a refusal is not an error. */
function chooseMetric(next: ActivityMetric): void {
  if (next === metric.value) return;
  metric.value = next;
  try {
    window.localStorage.setItem(HEAT_KEY, next);
  } catch {
    /* private mode: the choice lives for this session only */
  }
}

/** The blocks that carry the calendar's own numbers (requirement 5.9). */
const ACTIVITY_BLOCK = "overview.activity";
const TREND_BLOCK = "overview.trend";

/** The `summary` block as a record, or null. */
function summaryOf(): Record<string, unknown> | null {
  const summary = store.data?.["summary"];
  return summary !== null && typeof summary === "object" ? (summary as Record<string, unknown>) : null;
}

const activity = computed<unknown>(() =>
  store.has([ACTIVITY_BLOCK]) ? summaryOf()?.["activity"] : undefined,
);
const spend = computed<unknown>(() => (store.has([TREND_BLOCK]) ? summaryOf()?.["spend"] : undefined));

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const texts = computed<ActivityTexts>(() => ({
  total: t("spend.totalRub"),
  notMeasured: t("spend.notMeasured"),
  rub: t("spend.rub"),
  usd: t("spend.usdRub"),
  credits: t("spend.creditsRub"),
  subs: t("spend.subscriptionsRub"),
  unit: t("unit.rub"),
  dispatches: t("heat.dispatches"),
  merged: t("heat.merged"),
  sessions: t("heat.sessions"),
  requests: t("heat.requests"),
  gates: t("heat.gates"),
  creditsLabel: t("heat.credits"),
  topRepos: t("heat.topRepos"),
  weekdayMon: t("heat.mon"),
  weekdayWed: t("heat.wed"),
  weekdayFri: t("heat.fri"),
}));

/**
 * The calendar's geometry, measured here and computed in the model.
 *
 * A year is fifty-three week columns, so the cell is whatever the row can give,
 * capped at 16 px: at the full-width band that is 16 px with a 3 px gap, at 390
 * it is 4 px with a 1 px gap. `calendarGeometryOf` owns that arithmetic (and its
 * tests); this file only measures the box and applies the result.
 */
const chartHost = ref<HTMLElement | null>(null);
const geometry = ref<ActivityGeometry>(DEFAULT_GEOMETRY);

function fitCalendar(): void {
  const host = chartHost.value;
  if (host === null) return;
  const width = host.clientWidth;
  if (width <= 0) return;
  geometry.value = calendarGeometryOf(width);
}

let labelObserver: ResizeObserver | null = null;

onMounted(() => {
  fitCalendar();
  if (typeof ResizeObserver !== "function" || chartHost.value === null) return;
  labelObserver = new ResizeObserver(fitCalendar);
  labelObserver.observe(chartHost.value);
});

onBeforeUnmount(() => {
  labelObserver?.disconnect();
  labelObserver = null;
});

const chartOption = computed(() =>
  toActivityOption(
    activity.value,
    spend.value,
    metric.value,
    texts.value,
    lang.value,
    reducedMotion(),
    geometry.value,
  ),
);

/** The legend's top, and the box's height: both come from the same geometry. */
const legendTop = computed(() => calendarLegendTop(geometry.value));
const chartHeight = computed(() => calendarChartHeight(geometry.value));

/** The panel's own headline: the year's counts, or the plain title without data. */
const titleText = computed(() => {
  const title = activityTitleOf(activity.value);
  if (title === null) return t("heat.title");
  return t("heat.yearTitle", { days: title.days, actions: title.actions });
});

const emptyText = computed(() => t("heat.noData"));
const metricText = computed(() => (metric.value === "spend" ? t("heat.metricSpend") : t("heat.metricActions")));
</script>

<style scoped>
.heatmap-panel .panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 12px;
}

/* The toggle's state change is feedback, not choreography: one short color
   move, and none for a visitor who asked for fewer animations. */
.heatmap-panel .seg button {
  transition:
    background-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}

@media (prefers-reduced-motion: reduce) {
  .heatmap-panel .seg button {
    transition: none;
  }
}

/* The chart host is the box the calendar was measured in, and the legend's
   position is defined against it. */
.heatmap-chart {
  position: relative;
}

/* The legend sits under the grid at the geometry's own offset, aligned with the
   grid's left edge (clearing the weekday column), on the panel rather than on a
   cell. Wrapping keeps it inside the panel at 390. */
.heat-legend {
  position: absolute;
  right: 4px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  margin: 0;
  font-size: 11px;
  line-height: 1.4;
  color: var(--muted);
}

.heat-legend-label {
  margin-right: 2px;
}

.heat-legend-cells {
  display: inline-flex;
  gap: 2px;
}

.heat-legend-metric {
  margin-left: 8px;
  color: var(--dim);
}

/* The legend's own five steps come from the model (`HEAT_STEPS`), so the swatch
 * and the cell can never disagree about the ramp. */
.heat-swatch {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  border: 1px solid var(--line);
}
</style>
