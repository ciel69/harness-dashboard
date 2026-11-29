<!--
  The "Spend per day" panel (frontend-vue item 19): the four measured parts of
  a day stacked, the unmeasured days as outlines, the caption that states the
  window, and the providers' own bills under it - the one caption that stops
  the board from pretending the priced rows are the whole bill.

  Every read goes through the store's board; the option is a `computed` over
  the `summary.spend` slice, so a section patch through the store re-feeds the
  SAME instance exactly once (Requirement 3.2) and the page test observes that
  through the live chart. The chart shares the page's day cursor group.
-->
<template>
  <section class="panel spend-chart" data-widget="spend">
    <header class="panel-head">
      <h2>{{ titleText }}</h2>
      <span v-if="rangeText !== null" class="muted mono">{{ rangeText }}</span>
    </header>
    <BaseChart
      :option="chartOption"
      :empty-text="emptyText"
      :size="size"
      :group="DAY_CURSOR_GROUP"
    />
    <!-- The ramp's order, as one line with the four colours in front of it. A
         four-square legend above the plot could not say which way the ramp
         runs; this line names the provider behind each step, in order, and
         wraps at 390 instead of shrinking the plot. -->
    <p v-if="chartOption !== null" class="spend-chart__ramp" data-spend-ramp>
      <span class="spend-chart__ramp-cells" aria-hidden="true">
        <i v-for="(cell, index) in RAMP" :key="index" :style="{ background: cell }" />
      </span>
      <span class="spend-chart__ramp-text">{{ t("spend.rampOrder") }}</span>
    </p>
    <p class="caption spend-chart__caption" data-spend-caption>{{ captionText }}</p>
    <p
      v-if="providerLines.length > 0"
      class="caption spend-chart__caption"
      data-spend-provider
      :title="providerTitle"
    >
      <!-- One paragraph, one line per entry, the total last: the caption is a
           block-level child already, so the lines are its own breaks. -->
      <template v-for="(line, index) in providerLines" :key="index">
        <br v-if="index > 0" />{{ line }}
      </template>
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { providerBlockView, type ProviderSpend } from "@/entities/money";
import { t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import { DAY_CURSOR_GROUP, RAMP, spendDaysOf, toSpendOption, type SpendTexts } from "./model/spend";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface SpendChartProps {
  size?: ChartSize;
}

const props = defineProps<SpendChartProps>();

const store = useAppState();

/** The block that carries `summary.spend`; the widget waits for it. */
const SPEND_BLOCK = "overview.trend";

/** The `summary.spend` block as the payload carried it, or `undefined`. */
const spend = computed<unknown>(() => {
  // `store.has` is the page's presence test (requirement 5.9): a block that has
  // not arrived (neither the boot nor a frame) leaves the chart in its own
  // empty state instead of drawing a half-board.
  if (!store.has([SPEND_BLOCK])) return undefined;
  const summary = store.data?.["summary"];
  if (summary === null || typeof summary !== "object") return undefined;
  return (summary as Record<string, unknown>)["spend"];
});

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The chart's own sentences, re-resolved when the language changes. */
const texts = computed<SpendTexts>(() => ({
  rub: t("spend.legendRub"),
  usd: t("spend.legendUsd"),
  credits: t("spend.legendCredits"),
  subs: t("spend.legendSubs"),
  total: t("spend.totalRub"),
  notMeasured: t("spend.notMeasured"),
  basisProvider: t("spend.basisProvider"),
  unpriced: t("spend.unpriced"),
  unit: t("unit.rub"),
}));

const chartOption = computed(() => toSpendOption(spendDaysOf(spend.value), texts.value, reducedMotion()));

const titleText = computed(() => t("spend.title"));
const emptyText = computed(() => t("spend.noDays"));

/** "{from} - {to} · {days} day(s)", the window line above the chart. */
const rangeText = computed<string | null>(() => {
  if (spend.value === null || typeof spend.value !== "object") return null;
  const range = (spend.value as Record<string, unknown>)["range"];
  if (range === null || typeof range !== "object") return null;
  const view = range as Record<string, unknown>;
  const from = typeof view["from"] === "string" ? view["from"] : null;
  const to = typeof view["to"] === "string" ? view["to"] : null;
  const days = view["days"];
  if (from === null || to === null || days === undefined) return null;
  return t("spend.range", { from: from.slice(5), to: to.slice(5), days: Number(days) || 0 });
});

/** The caption's window counts, with the estimate note only when one exists. */
const captionText = computed(() => {
  if (spend.value === null || typeof spend.value !== "object") return t("spend.noDays");
  const range = (spend.value as Record<string, unknown>)["range"];
  if (range === null || typeof range !== "object") return t("spend.noDays");
  const view = range as Record<string, unknown>;
  const days = Number(view["days"]) || 0;
  const measured = Number(view["measuredDays"]) || 0;
  const estimated = Number(view["estimatedDays"]) || 0;
  const caption = t("spend.caption", { days, measured, estimated });
  return estimated > 0 ? `${caption} \u00b7 ${t("spend.captionEstimated")}` : caption;
});

/**
 * The providers' own bills: one line per account, the total under them, the
 * estimate under that. Rendered as this paragraph's own lines - the strings
 * are sentences the money slice composed, and interpolation is the page's
 * only markup.
 */
const providerView = computed(() => {
  const block = (spend.value ?? null) as ProviderSpend | null;
  const clock = store.data?.["generatedAt"] ?? new Date();
  return providerBlockView(block, clock);
});

const providerLines = computed(() => providerView.value.lines);
const providerTitle = computed(() => providerView.value.title);
</script>

<style scoped>
.spend-chart {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.spend-chart__caption {
  /* The page's global `.caption` carries color and size; inside the flex panel
     the gap owns the rhythm, so only the margin is restated. */
  margin: 0;
}

/* The ramp's order: four 8 px cells in the chart's own colours, then one line
   of words. Left-aligned and wrapping, so 390 px gets two lines rather than a
   narrower plot. */
.spend-chart__ramp {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  min-width: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.spend-chart__ramp-cells {
  display: inline-flex;
  flex: 0 0 auto;
  gap: 2px;
  transform: translateY(1px);
}

.spend-chart__ramp-cells i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
}

.spend-chart__ramp-text {
  min-width: 0;
  text-wrap: pretty;
}
</style>
