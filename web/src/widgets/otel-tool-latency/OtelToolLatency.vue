<!--
  The "Tool latency" view (R8.2): p50/p95/p99 lines over the tool-duration
  histogram, plus the ten slowest tools as p95 columns when the catalog knows
  the label that splits tools. Without that label no per-tool query exists at
  all (`toolLatencyByToolQuery` answers null), and the view stays a lines-only
  chart rather than an empty one.

  One refresh asks four questions (three quantiles, one topk) and joins the
  answers into the option the chart holds; a non-success answer from any of the
  four is the stack failing, so the view says "metrics unavailable" - the same
  sentence a 502 gives, and never "no data".
-->
<template>
  <section class="panel otel-tool-latency" data-widget="otel-tool-latency">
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
import { useRangeQuery } from "@/shared/lib";
import { BaseChart, type ChartSize, type ChartState, type EChartsType } from "@/shared/ui/chart";

import { toToolLatencyOption, type ToolLatencyInput } from "./model/to-option";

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

const bucketInput = ref<ToolLatencyInput | null>(null);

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
      bucketInput.value = null;
      return ans;
    }
  }

  const [ans50, ans95, ans99, ansByTool] = answers;
  const p50 = ans50.data?.result ?? [];
  const p95 = ans95.data?.result ?? [];
  const p99 = ans99.data?.result ?? [];
  const byTool = qByTool !== null ? (ansByTool?.data?.result ?? []) : null;
  const toolLabel = map.series?.toolDuration?.toolLabel ?? null;

  bucketInput.value = { p50, p95, p99, byTool, toolLabel };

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

const chartOption = computed(() => {
  if (query.state.value !== "ok") return null;
  return toToolLatencyOption(
    bucketInput.value,
    reducedMotion(),
    t("obs.toolLatency.toolMissing"),
  );
});

const chartState = computed<ChartState>(() => {
  if (query.state.value === "ok" && chartOption.value === null) return "empty";
  return query.state.value;
});

const titleText = computed(() => t("obs.toolLatency.title"));
const emptyText = computed(() =>
  t("obs.toolLatency.empty", { window: props.windowLabel }),
);
const unavailableText = computed(() => t("obs.toolLatency.unavailable"));
const loadingText = computed(() => t("obs.toolLatency.loading"));

const chartRef = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  refresh: () => query.refresh(),
  getInstance: (): EChartsType | null => chartRef.value?.getInstance() ?? null,
});
</script>

<style scoped>
.otel-tool-latency {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
</style>
