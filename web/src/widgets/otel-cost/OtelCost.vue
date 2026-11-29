<!--
  The "Cost" view (R8.1): producer-reported spend as stacked columns, one series
  per `currency` and no summed total - USD and RUB added together would be an
  invoice, and this is producer data, not one (R7.4). A missing point stays a
  gap (R7.2), never a zero, and an empty or unreachable stack gets its own
  sentence rather than a zero axis.

  **An all-zero window is that same sentence.** `increase()` over six hours in
  which nothing was spent answers a full matrix of zeros, not an empty result;
  the chart used to draw flat columns over bare axes, which reads as a broken
  panel (measured 2026-11-29). `useRangeQuery` now calls that answer `empty`,
  and the sentence below names the window instead of printing a zero.

  The state is `useRangeQuery`'s four answers, mapped onto `BaseChart` one for
  one; an `ok` answer with no drawable point falls through to `empty`. The
  slice's sentences live in `i18n/{en,ru}.json` and are registered by the app's
  single loader (`app/i18n-register.ts`, task 12) - the widget only reads them
  through `t()`.
-->
<template>
  <section class="panel otel-cost" data-widget="otel-cost">
    <header class="panel-head">
      <h2>{{ titleText }}</h2>
    </header>
    <BaseChart
      ref="chartRef"
      :option="chartOption"
      :state="chartState"
      :empty-text="emptyText"
      :unavailable-text="unavailableText"
      :loading-text="loadingText"
      :size="size"
    />
    <p class="caption otel-cost__caption" data-cost-caption>{{ captionText }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, isRef, ref, toRef, type Ref } from "vue";

import { costQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import { otelQueryRange, type Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { useRangeQuery } from "@/shared/lib";
import { BaseChart, type ChartSize, type ChartState, type EChartsType } from "@/shared/ui/chart";

import { toCostOption } from "./model/to-option";

export interface OtelCostProps {
  /** The active range window (`useRangeQuery` contract). */
  range: Ref<Range> | Range;
  /**
   * The window's own name («6 ч», `6h`), for the sentence an empty chart
   * prints. The page owns the window and its control, so it owns the spelling
   * too - the same contract `otel-session-list` reads.
   */
  windowLabel: string;
  /** Optional catalog override for tests; defaults to the measured `seriesMap`. */
  catalog?: SeriesMap;
  /** Fixed chart dimensions for jsdom tests. */
  size?: ChartSize;
}

const props = defineProps<OtelCostProps>();

const rangeRef: Ref<Range> = isRef(props.range)
  ? props.range
  : (toRef(props, "range") as unknown as Ref<Range>);

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

const query = useRangeQuery(
  (r) => otelQueryRange(costQuery(activeCatalog.value, r.step), r),
  { range: rangeRef },
);

/** The reader's motion preference: a polling board chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const chartOption = computed(() =>
  toCostOption(query.data.value, reducedMotion(), t("obs.cost.currencyMissing")),
);

const chartState = computed<ChartState>(() => {
  if (query.state.value === "ok" && chartOption.value === null) return "empty";
  return query.state.value;
});

const titleText = computed(() => t("obs.cost.title"));
const captionText = computed(() => t("obs.cost.caption"));
const emptyText = computed(() => t("obs.cost.empty", { window: props.windowLabel }));
const unavailableText = computed(() => t("obs.cost.unavailable"));
const loadingText = computed(() => t("obs.cost.loading"));

const chartRef = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  refresh: () => query.refresh(),
  getInstance: (): EChartsType | null => chartRef.value?.getInstance() ?? null,
});
</script>

<style scoped>
.otel-cost {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.otel-cost__caption {
  /* The page's global `.caption` carries the color and the size; inside the
     flex panel the gap owns the rhythm, so only the margin is restated. */
  margin: 0;
}
</style>
