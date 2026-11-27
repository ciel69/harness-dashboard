<!--
  The "merged vs fix rounds" panel (frontend-vue item 19): the ledger's own
  buckets, one pair of columns per bucket, opened on the weekly grain by
  default and switchable to days. The grain lives in memory only, exactly as
  the legacy toggle did - it was never a stored preference, and inventing a
  key for it now would change what a reload means.

  The trim and the caption's window note are the legacy rules: empty
  neighbours are cut, one kept per side, and the caption states how many
  buckets of how many are shown.
-->
<template>
  <section class="panel merged-fix" data-widget="merged-fix">
    <header class="panel-head">
      <h2>{{ t("chart.tasksTitle") }}</h2>
      <div class="seg" role="group" :aria-label="t('chart.grain')">
        <button
          type="button"
          data-grain="week"
          :class="{ on: grain === 'week' }"
          :aria-pressed="grain === 'week'"
          @click="grain = 'week'"
        >
          {{ t("chart.weekly") }}
        </button>
        <button
          type="button"
          data-grain="day"
          :class="{ on: grain === 'day' }"
          :aria-pressed="grain === 'day'"
          @click="grain = 'day'"
        >
          {{ t("chart.daily") }}
        </button>
      </div>
    </header>
    <BaseChart :option="chartOption" :empty-text="emptyText" :size="size" />
    <p class="caption merged-fix__caption" data-merged-caption>{{ captionText }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import {
  bucketsOf,
  toMergedFixOption,
  trimBuckets,
  type FixGrain,
  type MergedFixTexts,
} from "./model/merged-fix";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface MergedFixChartProps {
  size?: ChartSize;
}

const props = defineProps<MergedFixChartProps>();

const store = useAppState();

/** The legacy default: the weekly view opens first. */
const grain = ref<FixGrain>("week");

/** The block that carries the ledger's day/week buckets (requirement 5.9). */
const TREND_BLOCK = "overview.trend";

/** The `summary` block as a record, or null. */
function summaryOf(): Record<string, unknown> | null {
  if (!store.has([TREND_BLOCK])) return null;
  const summary = store.data?.["summary"];
  return summary !== null && typeof summary === "object" ? (summary as Record<string, unknown>) : null;
}

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** The grain's own word for the caption and the aria. */
const grainLabel = computed(() => (grain.value === "week" ? t("chart.weekly") : t("chart.daily")));

const windowed = computed(() => trimBuckets(bucketsOf(summaryOf(), grain.value)));

const texts = computed<MergedFixTexts>(() => ({
  mergedLegend: t("chart.legendMerged"),
  fixLegend: t("chart.legendFix"),
}));

const chartOption = computed(() => toMergedFixOption(windowed.value.shown, texts.value, reducedMotion()));

const emptyText = computed(() => t("chart.noDated"));

/** The caption the legacy chart wrote: grain, window, span, and the two sums. */
const captionText = computed(() => {
  const shown = windowed.value.shown;
  const windowNote = windowed.value.trimmed
    ? t("chart.trimmed", { shown: shown.length, total: bucketsOf(summaryOf(), grain.value).length })
    : t("chart.buckets", { n: shown.length });
  const dated = shown.filter((bucket) => (bucket.total ?? 0) > 0);
  const span = dated.length > 0
    ? `${dated[0].start} \u2192 ${dated[dated.length - 1].end || dated[dated.length - 1].start}`
    : t("chart.noDated");
  const merged = shown.reduce((sum, bucket) => sum + (bucket.merged ?? 0), 0);
  const fix = shown.reduce((sum, bucket) => sum + (bucket.fix ?? 0), 0);
  return t("chart.caption", {
    grain: grainLabel.value,
    window: windowNote,
    span,
    merged,
    fix,
  });
});
</script>

<style scoped>
.merged-fix {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.merged-fix .seg button {
  transition:
    background-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}

@media (prefers-reduced-motion: reduce) {
  .merged-fix .seg button {
    transition: none;
  }
}

.merged-fix__caption {
  margin: 0;
}
</style>
