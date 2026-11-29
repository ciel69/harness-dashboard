<!--
  The Money page's "Spend per period" chart (frontend-vue item 20): stacked
  columns of work, gates and overhead per day or week, the "per merged task"
  line on its own right axis, and the provider caption under the chart.

  It is an informer over store slices (Requirement 3.2): the option is a
  `computed` over `summary.days`/`summary.weeks`, `summary.overhead.perDay`
  and `summary.cost`, so a board change re-feeds the SAME ECharts instance
  exactly once - the grain switch below does the same. The blocks behind those
  slices are `overview.trend` (the buckets and the provider list) and
  `overview.money` (the cost and the overhead days); `store.has` gates each
  read (Requirement 5.9), so a chart whose block has not arrived shows the
  empty sentence instead of a half-board.

  The reading rules are the ported ones, not new opinions: a payload without a
  priced bucket shows the empty sentence (`eff.noCost`, the legacy chart's own
  words), never an axis of zeros; the per-merge stat prints `money.perMergeStat`
  or stays absent when the payload has no figure; and the provider caption is
  `providerBlockView` (task 11) driven by the payload's own snapshot clock, so
  the page can never disagree with the board about what "today" means.

  The slice's sentences are the legacy table's (`eff.*`, `money.*`,
  `spend.*`, `chart.*`): this is a port, and the merged `entities/money`
  set the precedent of reading the ported dictionary in place.
-->
<template>
  <section class="panel money-cost" data-widget="money-cost">
    <header class="panel-head">
      <h2>{{ titleText }}</h2>
      <div class="head-right">
        <span v-if="perMergeText" class="muted mono" data-cost-permerge>{{ perMergeText }}</span>
        <div class="seg" role="group" :aria-label="grainAriaText">
          <button
            type="button"
            :class="{ on: grain === 'week' }"
            :aria-pressed="grain === 'week'"
            data-grain="week"
            @click="setGrain('week')"
          >
            {{ weeklyText }}
          </button>
          <button
            type="button"
            :class="{ on: grain === 'day' }"
            :aria-pressed="grain === 'day'"
            data-grain="day"
            @click="setGrain('day')"
          >
            {{ dailyText }}
          </button>
        </div>
      </div>
    </header>
    <BaseChart
      ref="chartRef"
      :option="chartOption"
      :state="chartState"
      :empty-text="emptyText"
      :unavailable-text="unavailableText"
      :size="size"
    />
    <BlockError v-if="chartFailure !== null" :code="chartFailure" data-cost-error>
      {{ t("chart.unavailable") }} {{ chartFailure }}
    </BlockError>
    <p v-if="captionText && chartState === 'ok'" class="caption money-cost__caption" data-cost-caption>{{ captionText }}</p>
    <p
      v-if="providerLines.length"
      class="caption money-cost__provider"
      :title="providerTitle"
      data-provider-block
    >
      <span v-for="(line, index) in providerLines" :key="index">{{ line }}<br v-if="index < providerLines.length - 1" /></span>
    </p>
    <BlockError v-if="providerFailure !== null" :code="providerFailure" data-provider-error />
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

import { useAppState, asNumber } from "@/entities/app-state";
import { providerBlockView, type ProviderBlock } from "@/entities/money";
import { t } from "@/shared/i18n";
import { int, money } from "@/shared/lib";
import { BlockError } from "@/shared/ui/empty";
import { BaseChart, type ChartSize, type ChartState, type EChartsType } from "@/shared/ui/chart";

import { buildCostChart, MIN_COST_SAMPLE } from "./model/cost";

export interface CostChartProps {
  /** Fixed chart dimensions for jsdom tests; production follows the layout. */
  size?: ChartSize;
}

const props = defineProps<CostChartProps>();

const board = useAppState();

/** The block that carries the buckets (`summary.days`/`weeks`/`spend`). */
const TREND_BLOCK = "overview.trend";
/** The block that carries `summary.cost` and `summary.overhead`. */
const MONEY_BLOCK = "overview.money";

/** The grain the legacy seg switched; not persisted, exactly as before. */
const grain = ref<"day" | "week">("day");

function setGrain(next: "day" | "week"): void {
  grain.value = next;
}

/** A payload block as a record, or `null` for every other shape. */
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** `summary`, or `null` before the first read. */
const summary = computed(() => asRecord(board.data?.["summary"]));

/**
 * `summary.cost` - the KPI block the stat and the caption read - only while
 * its block has arrived (`store.has`, requirement 5.9): a page whose
 * `overview.money` is still in flight prints its empty states, not a half
 * board.
 */
const cost = computed(() => (board.has([MONEY_BLOCK]) ? asRecord(summary.value?.["cost"]) : null));

/** Series names in the current language: `t()` inside, so a switch re-renders. */
const seriesNames = computed(() => ({
  work: t("eff.legendWork"),
  gate: t("eff.legendGate"),
  overhead: t("money.overheadLegend"),
  line: t("eff.legendLine"),
}));

/** The reader's motion preference: a dashboard chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * The built chart.
 *
 * The board root is the dependency on purpose, not the buckets block alone:
 * a section patch replaces the root (`store.data = merged`), while the
 * slices this chart reads can keep their identity - and a computed that
 * returned the same array would not re-run at all (Requirement 3.2 asks for
 * exactly one re-feed per board change, which starts from noticing it). With
 * the root as the dependency, every patch rebuilds the option once, and an
 * untouched board rebuilds nothing (Requirement 3.3).
 */
const view = computed(() => {
  const data = board.data;
  const summaryBlock = asRecord(data?.["summary"]);
  const buckets = board.has([TREND_BLOCK])
    ? board.asArray(summaryBlock?.[grain.value === "week" ? "weeks" : "days"])
    : [];
  const overheadPerDay = board.has([MONEY_BLOCK])
    ? board.asArray(asRecord(summaryBlock?.["overhead"])?.["perDay"])
    : [];
  return buildCostChart(
    {
      buckets,
      overheadPerDay,
      names: seriesNames.value,
    },
    reducedMotion(),
  );
});

/**
 * The tooltip: the bucket's key and one row per series, money through the
 * shared formatters, and the words for a part nobody measured - a `null`
 * segment printed as `0.00` would claim a measurement that was never made.
 *
 * The rows are HTML, not newline-separated text: ECharts writes a formatter's
 * string into the tooltip as markup, where `\n` collapses and every series ran
 * together on one line. The marker is a round dot in the series' own ink, so it
 * matches the legend's dot rather than the square ECharts draws by default.
 */
const tipFormatter = (params: unknown): string => {
  const list = Array.isArray(params) ? params : [params];
  const rows: string[] = [];
  for (const item of list) {
    const entry = asRecord(item);
    if (entry === null) continue;
    // A rounded segment arrives as `{ value, itemStyle }` (that is how ECharts
    // takes a per-segment radius): the number is one level in.
    const raw = entry.value;
    const value =
      typeof raw === "object" && raw !== null
        ? (raw as Record<string, unknown>)["value"]
        : raw;
    const row = value === null || value === undefined
      ? t("spend.notMeasured")
      : `${money(value)}`;
    const color = typeof entry.color === "string" ? entry.color : "transparent";
    const dot = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${color};margin-right:6px"></span>`;
    rows.push(
      `<div>${dot}<span style="opacity:.75">${String(entry.seriesName ?? "")}</span>: ${row}</div>`,
    );
  }
  const head = asRecord(list[0]);
  const headText =
    head !== null && typeof head.name === "string" && head.name !== "" ? head.name : "";
  return headText === ""
    ? rows.join("")
    : `<div style="font-weight:600;margin-bottom:4px">${headText}</div>${rows.join("")}`;
};

const chartOption = computed(() => {
  const base = view.value.option;
  if (base === null) return null;
  return { ...base, tooltip: { ...(base.tooltip as object), formatter: tipFormatter } };
});

const chartState = computed<ChartState>(() => {
  // A block that answered with an error frame has no chart to draw: the panel
  // says the source is down (R17.3) instead of plotting the last good board as
  // if it were current.
  if (chartFailure.value !== null) return "unavailable";
  return chartOption.value === null ? "empty" : "ok";
});

/** The error frames behind the chart: the trend block plots it, the money block prices it. */
const trendFailure = computed(() => board.blockError(TREND_BLOCK)?.code ?? null);
const moneyFailure = computed(() => board.blockError(MONEY_BLOCK)?.code ?? null);
const chartFailure = computed(() => trendFailure.value ?? moneyFailure.value);
/** The provider caption's own failure: it reads the same trend block. */
const providerFailure = computed(() => trendFailure.value);

/** The per-merge stat, the legacy `#money-permerge`; absent when unknown. */
const perMergeText = computed(() => {
  const value = asNumber(cost.value?.["perMergedRub"]);
  return value === null ? null : t("money.perMergeStat", { value: money(value) });
});

/** The caption: grain, price coverage, and the thin-sample warning. */
const captionText = computed(() => {
  if (chartOption.value === null) return "";
  const pricedTasks = asNumber(cost.value?.["pricedTasks"]);
  const rows = asNumber(cost.value?.["tasksWithCostField"]);
  const coverage = t("eff.coverageNote", { priced: int(pricedTasks), rows: int(rows) });
  const grainLabel = t(grain.value === "week" ? "chart.weekly" : "chart.daily");
  const base = view.value.facts.line
    ? t("eff.caption", { grain: grainLabel, coverage })
    : t("eff.captionBars", { grain: grainLabel, coverage });
  const thin =
    (pricedTasks ?? 0) < MIN_COST_SAMPLE || view.value.facts.pricedBuckets < 2
      ? ` \u00b7 ${t("eff.thin", {
          tasks: int(pricedTasks),
          buckets: view.value.facts.pricedBuckets,
        })}`
      : "";
  return base + thin;
});

/**
 * The provider caption (task 11's `providerBlockView`), driven by the
 * payload's own clock: the server decided "today", and the caption must not
 * disagree with the board it reads.
 */
const providerBlock = computed<ProviderBlock>(() => {
  const spend = board.has([TREND_BLOCK]) ? asRecord(summary.value?.["spend"]) : null;
  const stamp = board.data?.["generatedAt"];
  const clock = typeof stamp === "string" && stamp !== "" ? stamp : new Date();
  return providerBlockView(spend, clock);
});

const providerLines = computed(() => providerBlock.value.lines);
const providerTitle = computed(() => providerBlock.value.title);

const titleText = computed(() => t("money.chartTitle"));
const weeklyText = computed(() => t("chart.weekly"));
const dailyText = computed(() => t("chart.daily"));
const grainAriaText = computed(() => t("chart.grain"));
/** The empty sentence: no priced task is the reason, so it says so (R8.3). */
const emptyText = computed(() => t("money.costEmpty"));
const unavailableText = computed(() => t("chart.unavailable"));

const chartRef = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  getInstance: (): EChartsType | null => chartRef.value?.getInstance() ?? null,
});
</script>

<style scoped>
.money-cost__caption {
  /* The page's global `.caption` carries the color and the size; inside the
     flex panel the rhythm is the panel's own, so only the margin is restated. */
  margin: 0;
}

.money-cost__provider {
  margin: 6px 0 0;
  overflow-wrap: anywhere;
}
</style>
