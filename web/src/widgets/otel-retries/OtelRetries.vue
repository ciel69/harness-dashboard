<!--
  Widget «Ретраи» (R8.3, R7.1, R7.3):
  Builds `increase` over the catalog's `retryCount` series via `retriesQuery`.
  When Prometheus returns nothing to draw - no points at all (the counter is
  `absent-until-event`), or a matrix of zeros because no retry happened in the
  window - the view names the window it asked about («За окно 6 ч данных нет»,
  en: «No data for 6h») and never prints a zero line: an absent series does not
  prove an absent retry, and a flat zero reads as a broken chart (measured
  2026-11-29: 241 zero points over six hours).
-->
<template>
  <section class="panel otel-retries" data-widget="otel-retries">
    <header class="panel-head">
      <h2 class="otel-retries__title">{{ t("obs.retries.title") }}</h2>
    </header>
    <BaseChart
      ref="chart"
      :option="option"
      :state="query.state.value"
      :empty-text="emptyText"
      :unavailable-text="t('obs.retries.unavailable')"
      :loading-text="t('obs.retries.loading')"
      :group="group"
      :size="size"
    />
  </section>
</template>

<script lang="ts">
import type { PromSeries, Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { localClock } from "@/shared/lib";
import type { ChartSize, EChartsOption } from "@/shared/ui/chart";
import { chartMotion, INK, TOOLTIP_CSS } from "@/shared/ui/chart";
import type { SeriesMap } from "@/entities/otel";
import type { Ref } from "vue";

export interface OtelRetriesProps {
  /** Time window for the range query (`Ref<Range>` or plain `Range`). */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч», `6h`), for the empty sentence. */
  windowLabel: string;
  /** Catalog override for deterministic testing. */
  catalog?: SeriesMap;
  /** ECharts connection group. */
  group?: string;
  /** Fixed chart box for jsdom tests. */
  size?: ChartSize;
}

/**
 * Turns a non-empty `PromSeries[]` matrix into an ECharts line option.
 * Returns `null` when there are no finite points, so `BaseChart` renders
 * `EmptyState` rather than an empty axis or a fabricated zero line (R7.1, R7.2).
 *
 * One series is the chart's whole subject, so it takes the one lime the canvas
 * is allowed; the chrome is the panel's own scale (`shared/ui/chart/ink.ts`).
 * Smoothing is monotone in x: the curve cannot rise above the larger of two
 * neighbouring samples, so a retry spike is a sampled spike or nothing.
 *
 * `reducedMotion` turns the entry growth off; the caller reads the media query.
 */
export function toRetriesOption(
  seriesList: PromSeries[] | null,
  reducedMotion = false,
): EChartsOption | null {
  if (seriesList === null || seriesList.length === 0) return null;

  const timestamps = new Set<number>();
  const byTs = new Map<number, number>();

  for (const s of seriesList) {
    for (const [ts, raw] of s.values ?? []) {
      const num = Number(raw);
      if (!Number.isFinite(num)) continue;
      timestamps.add(ts);
      byTs.set(ts, (byTs.get(ts) ?? 0) + num);
    }
  }

  if (timestamps.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  // The reader's own clock ("15:26"), not the UTC prefix of the ISO string.
  const categories = sortedTs.map((ts) => localClock(new Date(ts * 1000).toISOString()));
  const values: (number | null)[] = sortedTs.map((ts) => {
    const val = byTs.get(ts);
    return val === undefined ? null : val;
  });

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "axis",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
    },
    // `right` holds half of the last axis label, which ECharts centres on the
    // plot's right edge: at 16 px the caption ran into the panel's border
    // (measured at 1440 on «Стоимость»; this axis has the same rule). The label
    // is a clock time now («15:26», ~30 px), so 24 px is the room it needs.
    grid: { left: 44, right: 24, top: 20, bottom: 28 },
    xAxis: {
      type: "category",
      data: categories,
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisTick: { show: false },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5 },
    },
    series: [
      {
        name: t("obs.retries.series"),
        type: "line",
        connectNulls: false,
        showSymbol: false,
        symbol: "circle",
        smooth: 0.35,
        smoothMonotone: "x",
        itemStyle: { color: INK.accent },
        lineStyle: { color: INK.accent, width: 2, cap: "round", join: "round" },
        data: values,
      },
    ],
  };
}
</script>

<script setup lang="ts">
import { computed, ref, unref } from "vue";

import { retriesQuery, seriesMap } from "@/entities/otel";
import { otelQueryRange } from "@/shared/api";
import { registerMessages } from "@/shared/i18n";
import { useRangeQuery } from "@/shared/lib";
import { BaseChart, type EChartsType } from "@/shared/ui/chart";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelRetriesProps>(), {
  range: undefined,
  catalog: undefined,
  group: undefined,
  size: undefined,
});

// The window the query reads: the caller's `Ref<Range>` when given, a plain
// `Range` prop when given, the six-hour default otherwise - one computed over
// `unref`, so a parent that swaps either form re-runs the query through the
// same ref (`useRangeQuery` watches it).
const rangeRef: Ref<Range> = computed(() => unref(props.range) ?? DEFAULT_RANGE);

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

const query = useRangeQuery(
  (r: Range) => otelQueryRange(retriesQuery(activeCatalog.value, r.step), r),
  { range: rangeRef },
);

const emptyText = computed<string>(() =>
  t("obs.retries.noData", { window: props.windowLabel }),
);

const option = computed<EChartsOption | null>(() => {
  if (query.state.value !== "ok") return null;
  return toRetriesOption(query.data.value, reducedMotion());
});

/** The reader's motion preference: a polling board chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const chart = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  getInstance(): EChartsType | null {
    return chart.value?.getInstance() ?? null;
  },
  refresh(): Promise<void> {
    return query.refresh();
  },
});
</script>

<style scoped>
.otel-retries__title {
  margin: 0;
}
</style>
