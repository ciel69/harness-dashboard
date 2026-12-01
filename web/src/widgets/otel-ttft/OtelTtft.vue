<!--
  Widget «TTFT» (R8.4, R7.1, R7.3):
  When the catalog entry for `ttft` is `absent-by-design` (or `ttftQuery`
  returns `null`), it shows one short sentence - «Провайдер не отдаёт TTFT» -
  and performs NO request at all (never substituting TTFT with step duration).
  The catalog's `note` is a measurement record for whoever edits
  `ops/otel/predicates.json`: it names repository paths and predicate fields,
  so it stays in the data and never reaches the panel (`docs/frontend.md`,
  R12.1). When the entry is `present`, it queries p50 / p95 / p99 via
  `ttftQuery` and renders through `BaseChart`.
  When the entry is absent but `ops/otel/ttft-measured.json` carries rows, it
  prints those rows instead - each with its provenance word in the line and the
  mechanism in its `title` - plus one sentence naming the catalog runtimes that
  have no row, and a caption carrying the probe instant and the sample size.
  Measured rows never outrank an announced series (D-4), and no total across
  runtimes is printed (D-3).
-->
<template>
  <section class="panel otel-ttft" data-widget="otel-ttft">
    <header class="panel-head">
      <h2 class="otel-ttft__title">{{ t("obs.ttft.title") }}</h2>
    </header>
    <div v-if="showMeasured" class="otel-ttft__measured" data-ttft-measured>
      <ul class="otel-ttft__rows" data-ttft-rows>
        <li
          v-for="row in measured"
          :key="row.runtime"
          class="otel-ttft__row"
          data-ttft-row
          :data-ttft-runtime="row.runtime"
          :data-ttft-provenance="row.provenance"
          :title="t('obs.ttft.mechanism', { mechanism: row.mechanism })"
        >
          {{
            t("obs.ttft.row", {
              runtime: row.runtime,
              kind: t(`obs.ttft.kind.${row.provenance}`),
              p50: row.p50,
              p90: row.p90,
              n: row.n,
            })
          }}
        </li>
      </ul>
      <p class="otel-ttft__not-measured" data-ttft-not-measured>
        {{ t("obs.ttft.notMeasured", { runtimes: notMeasured.join(", ") }) }}
      </p>
      <p class="otel-ttft__caption" data-ttft-caption>
        {{
          t("obs.ttft.caption", {
            at: localDateTime(ttftMeasured.measuredAt),
            // The caption's sample size is a count: formatted at the call site,
            // so 1 557 kept messages read grouped rather than as `1557`.
            n: formatCount(ttftMeasured.sample.kept),
          })
        }}
      </p>
    </div>
    <BaseChart
      v-else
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
import { int, localClock, type QueryState } from "@/shared/lib";
import type { ChartSize, EChartsOption } from "@/shared/ui/chart";
import { chartMotion, INK, TOOLTIP_CSS } from "@/shared/ui/chart";
import type { Ref } from "vue";

export interface OtelTtftProps {
  /** Time window for the range query (`Ref<Range>` or plain `Range`). */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч», `6h`), for the empty sentence. */
  windowLabel: string;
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
 * The quantile inks, by role: p95 is the number the panel is about and takes
 * the one lime; p50 is the calm frame around it (the comparison ink at 75 %);
 * p99 is the tail, where pain lives.
 */
const QUANTILE_INK: Record<string, string> = {
  p50: INK.series2,
  p95: INK.accent,
  p99: INK.warn,
};

/**
 * Turns quantile `PromSeries[]` into an ECharts multi-line option.
 * Returns `null` when there are no finite points, so `BaseChart` renders
 * `EmptyState` rather than an empty axis or zeros (R7.1, R7.2).
 *
 * Three quantiles are one measurement read at three thresholds, and they are
 * all this canvas holds - so the middle one (p95) takes the one lime, the calm
 * frame (p50) takes the comparison ink and the tail (p99) takes `warn`. Curves
 * are smoothed monotone in x: the fit cannot invent a spike a sample did not
 * hold. Every value comes from `shared/ui/chart/ink.ts`, never from a literal.
 */
export function toTtftOption(
  seriesList: PromSeries[] | null,
  reducedMotion = false,
): EChartsOption | null {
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
  // The reader's own clock ("15:26"), not the UTC prefix of the ISO string.
  const categories = sortedTs.map((ts) => localClock(new Date(ts * 1000).toISOString()));

  const series = [...seriesByName.entries()].map(([name, points]) => {
    const ink = QUANTILE_INK[name] ?? INK.gray;
    return {
      name,
      type: "line" as const,
      connectNulls: false,
      showSymbol: false,
      symbol: "circle",
      smooth: 0.35,
      smoothMonotone: "x" as const,
      itemStyle: { color: ink },
      lineStyle: {
        color: ink,
        width: name === "p95" ? 2 : 1.5,
        cap: "round" as const,
        join: "round" as const,
      },
      data: sortedTs.map((ts) => {
        const val = points.get(ts);
        return val === undefined ? null : val;
      }),
    };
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
    legend: {
      data: series.map((s) => s.name),
      icon: "circle",
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      top: 0,
      left: 0,
      textStyle: { color: INK.axisLabel, fontSize: 11 },
    },
    // `right` holds half of the last axis label, which ECharts centres on the
    // plot's right edge: at 16 px the caption ran into the panel's border
    // (measured at 1440 on «Стоимость»). The label is a clock time now
    // («15:26», ~30 px), so the room it needs is 24 px, not 52.
    grid: { left: 48, right: 24, top: 44, bottom: 28 },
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
      // Latency in milliseconds, grouped by the shared formatter: the rows
      // above print the same unit, so the axis and the figure agree.
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => int(value) },
    },
    series,
  };
}
</script>

<script setup lang="ts">
import { computed, ref, unref } from "vue";

import { seriesMap, ttftMeasured, ttftQuery, ttftRows } from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int as formatCount, localDateTime, useRangeQuery } from "@/shared/lib";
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

/** Rows from the measured artifact, shape-checked and ordered by the entity. */
const measured = computed(() =>
  // The figures are formatted where the row is built, the way the axis above
  // does it: counters and whole milliseconds through `int` (R2.1, R2.6), so a
  // p50 of 1557 prints `1 557` and not `1557`. `int` is bound here under its
  // own name because the axis builder in the file's other `<script>` block
  // already imports it, and one module cannot declare one name twice.
  ttftRows(ttftMeasured).map((row) => ({
    runtime: row.runtime,
    provenance: row.provenance,
    mechanism: row.mechanism,
    p50: formatCount(row.p50),
    p90: formatCount(row.p90),
    n: formatCount(row.n),
  })),
);

/**
 * The catalog outranks the artifact (D-4): measured rows are the fallback for a
 * runtime whose producer is silent, never a second answer to the same question.
 * An empty artifact leaves today's `absent` sentence in place (R4.5).
 */
const showMeasured = computed<boolean>(() => isAbsent.value && measured.value.length > 0);

/**
 * R5.2: the catalog runtimes with no artifact row, in catalog order. Adapter
 * capability is deliberately not read here - it answers "how do I get the
 * number", not "is it in this build".
 */
const notMeasured = computed<string[]>(() =>
  (activeCatalog.value.runtimes ?? []).filter(
    (runtime) => !measured.value.some((row) => row.runtime === runtime),
  ),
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

/**
 * The one sentence the panel says. `absent` is short on purpose: the catalog's
 * `note` carries repository paths and predicate names, which are a record for
 * the next person who edits the collector, not interface text (R12.1).
 */
const emptyText = computed<string>(() => {
  if (isAbsent.value) return t("obs.ttft.absent");
  return t("obs.ttft.noData", { window: props.windowLabel });
});

const option = computed<EChartsOption | null>(() => {
  if (isAbsent.value || query.state.value !== "ok") return null;
  return toTtftOption(query.data.value, reducedMotion());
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
    if (isAbsent.value) return Promise.resolve();
    return query.refresh();
  },
});
</script>

<style scoped>
.otel-ttft__title {
  margin: 0;
}

/* The measured branch: one line per runtime, no total (D-3). */
.otel-ttft__rows {
  margin: 0;
  padding: 0;
  list-style: none;
}

.otel-ttft__row {
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--line-soft);
  font-family: var(--mono);
  font-size: var(--type-micro-size);
  font-variant-numeric: tabular-nums;
  color: var(--text);
}

.otel-ttft__row:last-child {
  border-bottom: 0;
}

.otel-ttft__not-measured {
  margin: var(--space-2) 0 0;
  font-size: var(--type-micro-size);
  color: var(--muted);
}

/* The caption names the probe instant and denies the window; it is the least
   urgent fact on the panel, so it sits last and quietest. */
.otel-ttft__caption {
  margin: var(--space-3) 0 0;
  font-size: var(--type-micro-size);
  color: var(--dim);
}
</style>
