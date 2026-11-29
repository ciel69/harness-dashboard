<!--
  Widget «Сессии» (R8.5, R7.1, R7.3):
  Dimension switch `agent | model | runtime`, stacked by label value.
  The `runtime` dimension queries `spanCalls` via `sessionsQuery`; any
  dimension without a measured label in the catalog is `disabled` with the
  reason shown. Renders via `BaseChart` only.

  One decision this file owns: what the chart may draw while a switched
  dimension is being fetched. The answer is "the previous grouping, untouched".
  `option` reads the `rendered` snapshot, written only when an answer lands,
  so a dimension click does not regroup the old series by the new label - the
  switch hands the live instance exactly one new option when the new data
  arrives, never two.
-->
<template>
  <section class="panel otel-sessions" data-widget="otel-sessions">
    <header class="panel-head">
      <h2 class="otel-sessions__title">{{ t("obs.sessions.title") }}</h2>
      <div class="head-right">
        <div class="seg" role="group" :aria-label="t('obs.sessions.title')">
          <button
            v-for="item in dimensions"
            :key="item.dim"
            type="button"
            :data-dim="item.dim"
            :class="{ on: activeDim === item.dim }"
            :aria-pressed="activeDim === item.dim ? 'true' : 'false'"
            :disabled="!item.enabled"
            :title="item.reason ?? undefined"
            @click="selectDimension(item.dim)"
          >
            {{ item.label }}
          </button>
        </div>
      </div>
    </header>
    <p v-if="disabledReasons.length > 0" class="hint otel-sessions__reasons" data-disabled-reasons>
      {{ disabledReasons.join(" · ") }}
    </p>
    <BaseChart
      ref="chart"
      :option="option"
      :state="chartState"
      :empty-text="emptyText"
      :unavailable-text="t('obs.sessions.unavailable')"
      :loading-text="t('obs.sessions.loading')"
      :group="group"
      :size="size"
    />
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";
import type { ChartSize } from "@/shared/ui/chart";
import type { Ref } from "vue";
import type { SessionDimension } from "./model/to-option";

export interface OtelSessionsProps {
  /** Time window for the range query (`Ref<Range>` or plain `Range`). */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч», `6h`), for the empty sentence. */
  windowLabel: string;
  /** Initial dimension selection; defaults to the first enabled dimension. */
  initialDimension?: SessionDimension;
  /** Catalog override for deterministic testing. */
  catalog?: SeriesMap;
  /** ECharts connection group. */
  group?: string;
  /** Fixed chart box for jsdom tests. */
  size?: ChartSize;
}
</script>

<script setup lang="ts">
import { computed, ref, unref, watch } from "vue";

import { seriesMap, sessionsQuery } from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult, type PromSeries } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { useRangeQuery, type QueryState } from "@/shared/lib";
import { BaseChart, type EChartsOption, type EChartsType } from "@/shared/ui/chart";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import {
  SESSION_DIMENSIONS,
  dimensionLabel,
  isDimensionEnabled,
  toSessionsOption,
} from "./model/to-option";

registerMessages("en", en);
registerMessages("ru", ru);

const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelSessionsProps>(), {
  range: undefined,
  initialDimension: undefined,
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

function pickDefaultDimension(map: SeriesMap, preferred?: SessionDimension): SessionDimension {
  if (preferred !== undefined && isDimensionEnabled(map, preferred)) {
    return preferred;
  }
  for (const dim of SESSION_DIMENSIONS) {
    if (isDimensionEnabled(map, dim)) return dim;
  }
  return preferred ?? "runtime";
}

const activeDim = ref<SessionDimension>(
  pickDefaultDimension(activeCatalog.value, props.initialDimension),
);

const dimensions = computed(() =>
  SESSION_DIMENSIONS.map((dim) => {
    const enabled = isDimensionEnabled(activeCatalog.value, dim);
    const label = t(`obs.sessions.dim.${dim}`);
    const reason = enabled ? null : t("obs.sessions.dimDisabled", { dim: label });
    return { dim, label, enabled, reason };
  }),
);

const disabledReasons = computed<string[]>(() =>
  dimensions.value.map((d) => d.reason).filter((r): r is string => r !== null),
);

/** The label the active dimension splits by, or `null` when it cannot be asked. */
const currentLabelKey = computed<string | null>(() =>
  dimensionLabel(activeCatalog.value, activeDim.value),
);

/**
 * What the chart is allowed to draw: the label a landed answer was grouped by
 * and the series it carried. Written only when an answer lands (inside `run`),
 * never on a dimension click.
 *
 * This is what keeps a switch to exactly one `setOption` on the same instance:
 * `option` reads this ref and nothing that changes on the click, so the live
 * chart holds the previous grouping until the new answer arrives - it never
 * regroups the old series by the new label, which would be a wrong chart for
 * the length of a request.
 */
const rendered = ref<{ labelKey: string; data: PromSeries[] } | null>(null);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    // The dimension is read at run start, so an answer is always paired with
    // the label it was actually fetched for - even if the user clicks again
    // while this request is in flight.
    const dim = activeDim.value;
    const labelKey = dimensionLabel(activeCatalog.value, dim);
    if (labelKey === null) {
      return { status: "success", data: { resultType: "matrix", result: [] } };
    }
    const expr = sessionsQuery(activeCatalog.value, dim, r.step);
    // The builder's own `string | null` contract is honoured at its boundary:
    // it answers null exactly when the label above was null (both read the
    // same catalog field), so the two guards reject the same dimension. This
    // stays a guard rather than an assertion because a drifted builder must
    // degrade to "no data", never reach the transport as `null`.
    if (expr === null) {
      return { status: "success", data: { resultType: "matrix", result: [] } };
    }
    const answer = await otelQueryRange(expr, r);
    if (answer.status === "success") {
      rendered.value = { labelKey, data: answer.data?.result ?? [] };
    }
    return answer;
  },
  { range: rangeRef, immediate: currentLabelKey.value !== null },
);

// A switch is a new question about the same window. `useRangeQuery` drops a
// refresh while another is in flight (its documented rule: two overlapping
// answers would let the older one overwrite the newer), so a click that lands
// inside a poll waits for the next tick; until then the chart keeps showing
// the previous dimension's grouping, correctly drawn, rather than a misgrouped
// guess at the new one.
watch(activeDim, () => {
  if (currentLabelKey.value !== null) {
    void query.refresh();
  }
});

function selectDimension(dim: SessionDimension): void {
  if (!isDimensionEnabled(activeCatalog.value, dim) || activeDim.value === dim) return;
  activeDim.value = dim;
}

const chartState = computed<QueryState>(() =>
  currentLabelKey.value === null ? "empty" : query.state.value,
);

const emptyText = computed<string>(() => {
  if (currentLabelKey.value === null) {
    const dimLabel = t(`obs.sessions.dim.${activeDim.value}`);
    return t("obs.sessions.dimDisabled", { dim: dimLabel });
  }
  return t("obs.sessions.noData", { window: props.windowLabel });
});

/** The reader's motion preference: a polling board chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const option = computed<EChartsOption | null>(() => {
  const shot = rendered.value;
  if (shot === null || query.state.value !== "ok") return null;
  return toSessionsOption(shot.data, shot.labelKey, reducedMotion());
});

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
.otel-sessions__title {
  margin: 0;
}

.otel-sessions__reasons {
  margin: 0 0 8px;
}

.seg button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
