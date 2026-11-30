<!--
  «Задержка инструментов» (R8.2, redesign of 2026-11-29): **two surfaces, one
  question each.**

  Before this split the panel answered "how did latency move over the window"
  and "which tool is slowest" on one canvas: p50/p95/p99 lines over ten per-tool
  p95 columns. At the window's 240 buckets ten columns are a fraction of a pixel
  wide, so the panel was a wall of teal in which neither the trend nor the slow
  tool could be read (owner, 2026-11-29: «очень тяжело читается и
  воспринимается»). The two questions now get two blocks:

    * **the trend** - three lines and nothing else (`model/to-option.ts`). p95 is
      the panel's subject and takes the one lime; p50 is the median and takes the
      neutral `gray` the ink system keeps for a reference; p99 is the tail and
      takes `warn`. No area fill, no per-tool series, no pager: the legend is
      three entries and it is complete;
    * **the ranking** - «Самые медленные инструменты», horizontal bars for the
      eight slowest tools by p95 over the window, sorted descending
      (`model/to-ranking.ts`). Full names, wrapped, never truncated; one accent
      for every bar, because a ranking is an order and not a categorical scale;
      the value sits at the end of the row in `--muted`. A bar list is the right
      instrument here: a length can be compared at a glance, a 1.5 px column
      cannot.

  The two blocks sit side by side once the panel is wide enough and stack below
  that width - the same panel at 390 px reads top to bottom. Each carries one
  plain sentence saying what it answers, in the product's voice, and neither is
  a tooltip. The trend's sentence grows its window's median once an answer is
  `ok`, read by the same last-finite-point rule the ranking uses
  (`model/window-value.ts`); before that it is the plain sentence alone.

  **States.** One refresh asks four questions (three quantiles, one `topk`) and
  joins the answers; a non-success answer from any of them is the stack failing,
  so the panel says "metrics unavailable" - never "no data". Because the panel is
  one request, a failed or empty window shows **one** shared empty state, not two
  copies of the same sentence: the ranking block is only drawn under an `ok`
  answer. Under `ok` the ranking can still be empty on its own - the catalogue
  may know no tool label at all (no query is asked then, and the block says so
  instead of ranking nothing), or the window may hold no tool reading.
-->
<template>
  <section class="panel otel-tool-latency" data-widget="otel-tool-latency">
    <header class="panel-head">
      <h2 class="otel-tool-latency__title">{{ titleText }}</h2>
    </header>

    <div class="otel-tool-latency__block otel-tool-latency__trend" data-tool-trend>
      <BaseChart
        ref="chartRef"
        :option="chartOption"
        :state="chartState"
        :empty-text="emptyText"
        :unavailable-text="unavailableText"
        :loading-text="loadingText"
        :size="size"
      />
      <p class="caption otel-tool-latency__caption" data-tool-trend-caption>
        {{ trendCaption }}
      </p>
    </div>

    <div v-if="showRank" class="otel-tool-latency__block otel-tool-latency__rank" data-tool-rank>
      <h3 class="otel-tool-latency__rank-title" data-tool-rank-title>{{ rankTitle }}</h3>

      <ol
        v-if="rankRows.length > 0"
        class="tool-rank"
        role="list"
        :aria-label="rankTitle"
        data-tool-rank-list
      >
        <li v-for="(row, index) in rankRows" :key="row.key" class="tool-rank__row">
          <!-- The full name, wrapped: a tool is looked up by its name, and a
               truncated one cannot be looked up at all. It owns the whole row
               width, so even the longest MCP name stays one line. -->
          <span class="tool-rank__name">{{ row.label }}</span>
          <!-- The bar is the shape of the answer; screen readers get the name
               and the number, and the track is decoration. -->
          <span class="tool-rank__track" aria-hidden="true">
            <span
              class="tool-rank__bar"
              :style="{ width: `${row.share}%`, animationDelay: `${index * 24}ms` }"
            />
          </span>
          <!-- The value sits at the end of the bar, in the muted ink so the bar
               stays the answer - and in one column down the block, so the
               numbers can be compared without the eye hunting for a tip. -->
          <span class="tool-rank__value num">{{ row.valueLabel }}</span>
        </li>
      </ol>

      <EmptyState v-else :kind="rankKind" for="otel-tool-latency-rank">
        <template #body>{{ rankNotice }}</template>
      </EmptyState>

      <p class="caption otel-tool-latency__caption" data-tool-rank-caption>
        {{ rankCaption }}
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, isRef, ref, toRef, type Ref } from "vue";

import {
  seriesMap,
  toolLatencyByToolQuery,
  toolLatencyQuery,
  type SeriesMap,
} from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult, type PromSeries, type Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { int, useRangeQuery } from "@/shared/lib";
import { BaseChart, type ChartSize, type ChartState, type EChartsType } from "@/shared/ui/chart";
import { EmptyState, type EmptyKind } from "@/shared/ui/empty";

import { toToolLatencyOption } from "./model/to-option";
import { toToolRanking } from "./model/to-ranking";
import { windowValueOf } from "./model/window-value";

export interface OtelToolLatencyProps {
  /** The active range window (`useRangeQuery` contract). */
  range: Ref<Range> | Range;
  /** The window's own name («6 ч», `6h`), for the empty sentence. */
  windowLabel: string;
  /** Optional catalog override for tests; defaults to the measured `seriesMap`. */
  catalog?: SeriesMap;
  /** Fixed chart dimensions for jsdom tests. */
  size?: ChartSize;
}

const props = defineProps<OtelToolLatencyProps>();

const rangeRef: Ref<Range> = isRef(props.range)
  ? props.range
  : (toRef(props, "range") as unknown as Ref<Range>);

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

/** The label the catalogue splits tools by, or `null` when it knows none. */
const toolLabel = computed<string | null>(
  () => activeCatalog.value.series?.toolDuration?.toolLabel ?? null,
);

/** One answer, held whole: the three quantiles and the per-tool split. */
interface LatencyAnswer {
  p50: PromSeries[];
  p95: PromSeries[];
  p99: PromSeries[];
  byTool: PromSeries[] | null;
}

const answer = ref<LatencyAnswer | null>(null);

async function runLatencyQueries(r: Range): Promise<OtelQueryResult> {
  const map = activeCatalog.value;
  const rangeSec = Math.max(r.step, r.end - r.start);
  const q50 = toolLatencyQuery(map, 0.5);
  const q95 = toolLatencyQuery(map, 0.95);
  const q99 = toolLatencyQuery(map, 0.99);
  const qByTool = toolLatencyByToolQuery(map, rangeSec);

  const requests: Promise<OtelQueryResult>[] = [
    otelQueryRange(q50, r),
    otelQueryRange(q95, r),
    otelQueryRange(q99, r),
  ];
  if (qByTool !== null) {
    requests.push(otelQueryRange(qByTool, r));
  }

  const answers = await Promise.all(requests);
  for (const ans of answers) {
    if (ans.status !== "success") {
      answer.value = null;
      return ans;
    }
  }

  const [ans50, ans95, ans99, ansByTool] = answers;
  const p50 = ans50.data?.result ?? [];
  const p95 = ans95.data?.result ?? [];
  const p99 = ans99.data?.result ?? [];
  const byTool = qByTool !== null ? (ansByTool?.data?.result ?? []) : null;

  answer.value = { p50, p95, p99, byTool };

  const combined: PromSeries[] = [...p50, ...p95, ...p99, ...(byTool ?? [])];
  return {
    status: "success",
    data: {
      resultType: "matrix",
      result: combined,
    },
  };
}

const query = useRangeQuery(runLatencyQueries, { range: rangeRef });

/** The reader's motion preference: a polling board chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** The unit the numbers are measured in: the axis ticks and the ranking rows. */
const unitLabel = computed(() => t("obs.toolLatency.unit"));

const chartOption = computed(() => {
  const held = answer.value;
  if (query.state.value !== "ok" || held === null) return null;
  return toToolLatencyOption(held, reducedMotion(), unitLabel.value);
});

const chartState = computed<ChartState>(() => {
  if (query.state.value === "ok" && chartOption.value === null) return "empty";
  return query.state.value;
});

/**
 * The ranking is drawn only under an `ok` answer: a failed or empty window is
 * one statement about one request, and two copies of the same sentence side by
 * side is how a panel starts to look broken. A refresh keeps `ok` (the previous
 * answer stays on screen), so the block does not blink every thirty seconds.
 */
const showRank = computed<boolean>(() => query.state.value === "ok");

const rankRows = computed(() => {
  const held = answer.value;
  if (held === null) return [];
  return toToolRanking(
    held.byTool,
    toolLabel.value,
    t("obs.toolLatency.toolMissing"),
  ).map((row) => ({
    ...row,
    valueLabel: t("obs.toolLatency.rankValue", {
      value: int(row.value),
      unit: unitLabel.value,
    }),
  }));
});

/** No tool label in the catalogue is its own answer, never "no data". */
const rankKind = computed<EmptyKind>(() => (toolLabel.value === null ? "unavailable" : "empty"));

const titleText = computed(() => t("obs.toolLatency.title"));

/**
 * The median the caption prints, read from the answer that is already held.
 *
 * It is the **last finite point** of the p50 series, by the one reading rule
 * the ranking uses too (`model/window-value.ts`): Prometheus legitimately
 * answers `"NaN"` as the trailing sample of a quantile with no data, and the
 * window ends at its last real reading, not at its last element. `null` is a
 * real answer (the window holds no finite p50 point), and the caption says so
 * in words rather than printing a zero.
 */
const medianValue = computed<number | null>(() => {
  const held = answer.value;
  if (held === null) return null;
  return windowValueOf(held.p50[held.p50.length - 1]);
});

/**
 * The trend sentence for the answer's state, one catalogue key per state.
 *
 * `ok` is the only state that speaks about the median: the answer has landed,
 * so the caption either prints it or says it is unavailable. Before that -
 * `loading`, and a failed or empty window, which says so over the chart -
 * the caption is the base sentence alone: "median unavailable" over a panel
 * that has not answered yet is a no-data phrase for a state that never made
 * that claim. The numeric and the no-median sentences are each whole in the
 * catalogue (no runtime composition), so editing one cannot split it from the
 * other.
 */
const trendCaption = computed(() => {
  if (query.state.value !== "ok") return t("obs.toolLatency.trendCaption");
  const median = medianValue.value;
  if (median === null) return t("obs.toolLatency.captionNoMedian");
  return t("obs.toolLatency.trendCaptionMedian", {
    value: int(median),
    unit: unitLabel.value,
  });
});

const rankTitle = computed(() => t("obs.toolLatency.rankTitle"));
const rankCaption = computed(() => t("obs.toolLatency.rankCaption"));
const emptyText = computed(() => t("obs.toolLatency.empty", { window: props.windowLabel }));
const unavailableText = computed(() => t("obs.toolLatency.unavailable"));
const loadingText = computed(() => t("obs.toolLatency.loading"));
const rankNotice = computed(() =>
  toolLabel.value === null ? t("obs.toolLatency.noLabel") : emptyText.value,
);

const chartRef = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  refresh: () => query.refresh(),
  getInstance: (): EChartsType | null => chartRef.value?.getInstance() ?? null,
});
</script>

<style scoped>
/* The panel is a two-surface grid: the trend, the ranking, and the head across
   both. Below 768 px there is no room for a bar chart beside a line chart, so
   the grid is one column and the ranking drops under the trend - "beside or
   below" is the width's decision, never the reader's. */
.otel-tool-latency {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-3) var(--space-4);
  align-items: start;
}

.otel-tool-latency__title {
  margin: 0;
}

/* The head is one row of the grid; its own margin would double the gap. */
.otel-tool-latency > .panel-head {
  grid-column: 1 / -1;
  margin-bottom: 0;
}

/* Before the first answer the ranking is not drawn at all: the trend alone
   owns the panel rather than sitting in half of it. */
.otel-tool-latency__trend:last-child {
  grid-column: 1 / -1;
}

@media (min-width: 768px) {
  .otel-tool-latency {
    grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  }
}

.otel-tool-latency__block {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

/* The trend gets a taller canvas than the board's default 260: at this panel's
   width it sits beside eight ranked rows, and 260 px of plot next to a block the
   height of the ranking leaves a hole under the caption (measured at 1440,
   2026-11-29). The extra height is vertical resolution the three lines use -
   p50 and p95 are an order of magnitude apart and a shallower plot flattens the
   median into the axis. */
.otel-tool-latency__trend {
  --chart-height: 300px;
}

.otel-tool-latency__caption {
  /* The global `.caption` carries the colour, size and its own top margin; the
     block's gap owns the rhythm here. */
  margin: 0;
}

.otel-tool-latency__rank-title {
  margin: 0;
}

/* Inside a chart panel the shared notice is one row, not a section that says
   "nothing here" with 96 px of air around it (the same rule `BaseChart` applies
   to the notice it shows instead of a chart). */
.otel-tool-latency__rank :deep(.empty-state) {
  min-height: 0;
  padding: var(--space-3) 0;
  align-items: flex-start;
  text-align: left;
}

/* ---------- the ranking ---------- */

.tool-rank {
  display: flex;
  flex-direction: column;
  /* Tighter inside a row than between rows: a row is one reading, and the gap
     is what says where it ends (design.md, "Отступы"). */
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}

/* One row is two lines: the name across the top, then the bar with its number
   at the end of it. The name gets the whole width because it is the thing being
   looked up - a bar beside a squeezed name pushes long MCP names into three-line
   columns (measured at 1440, 2026-11-29) - and the bar gets the whole width
   because a length needs room to be read as a length. */
.tool-rank__row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  grid-template-areas:
    "name  name"
    "bar   value";
  align-items: center;
  column-gap: var(--space-2);
  row-gap: var(--space-1);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

.tool-rank__name {
  grid-area: name;
  color: var(--text);
  /* A tool name is often one long unbroken token
     (`mcp__playwright__browser_take_screenshot`): it wraps instead of pushing
     the row past the panel's edge at 390 px. */
  overflow-wrap: anywhere;
}

.tool-rank__track {
  grid-area: bar;
  display: block;
  height: 6px;
  min-width: 0;
  border-radius: 0 var(--r-xs) var(--r-xs) 0;
}

/* One accent for every bar: a ranking is an order, not a categorical scale, and
   eight hues would turn the block into a legend nobody asked for. The bar is
   rounded at its value end only, like every other bar on this board. */
.tool-rank__bar {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 0 var(--r-xs) var(--r-xs) 0;
  animation: tool-rank-in 240ms var(--ease-out) both;
}

.tool-rank__value {
  grid-area: value;
  color: var(--muted);
  font-size: var(--type-micro-size);
  /* The row's second line is the bar's; the number must not make it taller than
     the bar it belongs to. */
  line-height: 1;
  white-space: nowrap;
}

/* The bars grow once, on arrival: an occasional surface (a panel that mounts or
   changes its window), 240 ms, ease-out, driven by `clip-path` so the rounded
   end is never stretched by a transform. A refresh re-measures the same rows and
   animates nothing - the data a reader is looking at must not move. */
@keyframes tool-rank-in {
  from {
    clip-path: inset(0 100% 0 0);
  }
  to {
    clip-path: inset(0 0 0 0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .tool-rank__bar {
    animation: none;
  }
}
</style>
