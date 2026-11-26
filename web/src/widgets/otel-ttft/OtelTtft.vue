<!--
  Widget «TTFT» (R8.4, R7.1, R7.3):
  When the catalog entry for `ttft` is `absent-by-design` (or `ttftQuery`
  returns `null`), it shows «продьюсер не отдаёт TTFT» together with the
  catalog's `note` and performs NO request at all (never substituting TTFT with
  step duration). When the entry is `present`, it queries p50 / p95 / p99 via
  `ttftQuery` and renders through `BaseChart`.
-->
<template>
  <section class="panel otel-ttft" data-widget="otel-ttft">
    <header class="panel-head">
      <h2 class="otel-ttft__title">{{ t("obs.ttft.title") }}</h2>
    </header>
    <BaseChart
      ref="chart"
      :option="option"
      :state="chartState"
      :empty-text="emptyText"
      :unavailable-text="t('obs.ttft.unavailable')"
      :loading-text="t('obs.ttft.loading')"
      :group="group"
      :size="size"
    />
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { PromSeries, Range } from "@/shared/api";
import { shortTime, type QueryState } from "@/shared/lib";
import type { ChartSize, EChartsOption } from "@/shared/ui/chart";
import type { Ref } from "vue";

export interface OtelTtftProps {
  /** Time window for the range query (`Ref<Range>` or plain `Range`). */
  range?: Range | Ref<Range>;
  /** Catalog override for deterministic testing (e.g. synthetic `present` entry). */
  catalog?: SeriesMap;
  /** ECharts connection group. */
  group?: string;
  /** Fixed chart box for jsdom tests. */
  size?: ChartSize;
}

export const TTFT_QUANTILES = [
  { q: 0.5, label: "p50" },
  { q: 0.95, label: "p95" },
  { q: 0.99, label: "p99" },
] as const;

/**
 * Turns quantile `PromSeries[]` into an ECharts multi-line option.
 * Returns `null` when there are no finite points, so `BaseChart` renders
 * `EmptyState` rather than an empty axis or zeros (R7.1, R7.2).
 */
export function toTtftOption(seriesList: PromSeries[] | null): EChartsOption | null {
  if (seriesList === null || seriesList.length === 0) return null;

  const timestamps = new Set<number>();
  const seriesByName = new Map<string, Map<number, number>>();

  for (let i = 0; i < seriesList.length; i += 1) {
    const s = seriesList[i];
    const name = s.metric?.quantile ?? TTFT_QUANTILES[i]?.label ?? `q${i + 1}`;
    let map = seriesByName.get(name);
    if (map === undefined) {
      map = new Map<number, number>();
      seriesByName.set(name, map);
    }
    for (const [ts, raw] of s.values ?? []) {
      const num = Number(raw);
      if (!Number.isFinite(num)) continue;
      timestamps.add(ts);
      map.set(ts, num);
    }
  }

  if (timestamps.size === 0) return null;

  const sortedTs = [...timestamps].sort((a, b) => a - b);
  const categories = sortedTs.map((ts) => shortTime(ts * 1000));

  const series = [...seriesByName.entries()].map(([name, points]) => ({
    name,
    type: "line" as const,
    connectNulls: false,
    data: sortedTs.map((ts) => {
      const val = points.get(ts);
      return val === undefined ? null : val;
    }),
  }));

  return {
    tooltip: { trigger: "axis" },
    legend: { data: series.map((s) => s.name) },
    grid: { left: 48, right: 16, top: 28, bottom: 28 },
    xAxis: { type: "category", data: categories },
    yAxis: { type: "value" },
    series,
  };
}
</script>

<script setup lang="ts">
import { computed, ref, unref } from "vue";

import { seriesMap, ttftQuery } from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { useRangeQuery } from "@/shared/lib";
import { BaseChart, type EChartsType } from "@/shared/ui/chart";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelTtftProps>(), {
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
const ttftEntry = computed(() => activeCatalog.value.series?.ttft);
const isAbsent = computed<boolean>(
  () =>
    ttftEntry.value === undefined ||
    ttftEntry.value.state === "absent-by-design" ||
    ttftQuery(activeCatalog.value, 0.5) === null,
);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    if (isAbsent.value) {
      return { status: "success", data: { resultType: "matrix", result: [] } };
    }
    const results = await Promise.all(
      TTFT_QUANTILES.map(async ({ q, label }) => {
        const expr = ttftQuery(activeCatalog.value, q);
        if (expr === null) return [];
        const ans = await otelQueryRange(expr, r);
        if (ans.status !== "success") {
          throw new Error(ans.error ?? "ttft query failed");
        }
        return (ans.data?.result ?? []).map((item) => ({
          ...item,
          metric: { ...item.metric, quantile: label },
        }));
      }),
    );
    return {
      status: "success",
      data: {
        resultType: "matrix",
        result: results.flat(),
      },
    };
  },
  { range: rangeRef, immediate: !isAbsent.value },
);

const chartState = computed<QueryState>(() => (isAbsent.value ? "empty" : query.state.value));

const emptyText = computed<string>(() => {
  if (isAbsent.value) {
    const note = ttftEntry.value?.note?.trim();
    return note ? `${t("obs.ttft.absent")} — ${note}` : t("obs.ttft.absent");
  }
  return t("obs.ttft.noData");
});

const option = computed<EChartsOption | null>(() => {
  if (isAbsent.value || query.state.value !== "ok") return null;
  return toTtftOption(query.data.value);
});

const chart = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  getInstance(): EChartsType | null {
    return chart.value?.getInstance() ?? null;
  },
  refresh(): Promise<void> {
    if (isAbsent.value) return Promise.resolve();
    return query.refresh();
  },
});
</script>

<style scoped>
.otel-ttft__title {
  margin: 0;
}
</style>
