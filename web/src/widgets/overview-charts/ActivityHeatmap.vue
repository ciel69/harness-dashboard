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
  <section class="panel heatmap-panel" data-widget="activity">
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
    </div>
    <p v-if="chartOption !== null" class="heat-legend" data-heat-legend>
      <span class="heat-legend-label">{{ t("heat.legendLess") }}</span>
      <span class="heat-legend-cells" aria-hidden="true">
        <i class="heat-swatch heat-swatch--1" /><i class="heat-swatch heat-swatch--2" /><i
          class="heat-swatch heat-swatch--3"
        /><i class="heat-swatch heat-swatch--4" /><i class="heat-swatch heat-swatch--5" />
      </span>
      <span class="heat-legend-label">{{ t("heat.legendMore") }}</span>
      <span class="heat-legend-metric">· {{ metricText }}</span>
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { lang, t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import {
  activityTitleOf,
  DEFAULT_MONTH_LABEL_PX,
  toActivityOption,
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
 * The month row's font size, from the panel's own width.
 *
 * A month name is ~3.4 px per point of font size wide, and neighbouring months
 * sit about `usableWidth / 13` apart. The row therefore fits when the font is
 * sized to that spacing instead of to a fixed 10 px - which is what a phone
 * panel gets and a full-width one does not need. The floor keeps the row
 * legible; below it the labels would be dots.
 */
const chartHost = ref<HTMLElement | null>(null);
const monthLabelSize = ref(DEFAULT_MONTH_LABEL_PX);

/** The weekday column plus the right gutter the option itself reserves. */
const CALENDAR_CHROME_PX = 34 + 8;
/** px of text width one point of the month font occupies, measured. */
const MONTH_PX_PER_POINT = 3.9;
/** Twelve month anchors a year, so one name per `usable / 12` px. */
const MONTHS_PER_YEAR = 12;

function fitMonthLabels(): void {
  const host = chartHost.value;
  if (host === null) return;
  const usable = host.clientWidth - CALENDAR_CHROME_PX;
  if (usable <= 0) return;
  const spacing = usable / MONTHS_PER_YEAR;
  const fitted = Math.floor(spacing / MONTH_PX_PER_POINT);
  // 6 px is the smallest size at which "нояб." is still a word rather than a
  // smudge; the row keeps every month name at every width we ship.
  monthLabelSize.value = Math.max(6, Math.min(DEFAULT_MONTH_LABEL_PX, fitted));
}

let labelObserver: ResizeObserver | null = null;

onMounted(() => {
  fitMonthLabels();
  if (typeof ResizeObserver !== "function" || chartHost.value === null) return;
  labelObserver = new ResizeObserver(fitMonthLabels);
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
    monthLabelSize.value,
  ),
);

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

.heat-legend {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 8px 0 0;
  font-size: 11px;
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

/* The legend's own five steps of the one hue the cells heat through. */
.heat-swatch {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  border: 1px solid var(--line);
}

.heat-swatch--1 {
  background: rgba(95, 211, 141, 0.2);
}
.heat-swatch--2 {
  background: rgba(95, 211, 141, 0.4);
}
.heat-swatch--3 {
  background: rgba(95, 211, 141, 0.6);
}
.heat-swatch--4 {
  background: rgba(95, 211, 141, 0.8);
}
.heat-swatch--5 {
  background: rgba(95, 211, 141, 1);
}
</style>
