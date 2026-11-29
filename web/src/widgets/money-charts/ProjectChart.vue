<!--
  The project page's chart (frontend-vue item 20): merged tasks per day for
  one repo, with the day's priced rubles in the tooltip - the port of the
  legacy `renderProjectChart`, drawn by BaseChart instead of hand-built SVG.

  The rows arrive as a prop: the page owns the repo the route names, the
  widget owns the drawing. Reactivity is the informer's (Requirement 3.2): a
  new rows reference is one `computed` pass and exactly one `setOption` on
  the same instance.

  The reading rules are the ported ones: a repo without dated rows shows the
  legacy empty sentence (`projects.chartEmpty`), never an axis of zeros; the
  tooltip's cost line prints the money only for a day the producer priced,
  and the dash otherwise.
-->
<template>
  <section class="panel money-project" :aria-label="ariaText" data-widget="money-project">
    <header class="panel-head">
      <h2>{{ titleText }}</h2>
      <span v-if="noteText" class="head-right muted mono" data-project-note>{{ noteText }}</span>
    </header>
    <BaseChart
      ref="chartRef"
      :option="chartOption"
      :state="chartState"
      :empty-text="emptyText"
      :unavailable-text="unavailableText"
      :size="size"
    />
    <p v-if="captionText" class="caption money-project__caption" data-project-caption>
      {{ captionText }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

import { t } from "@/shared/i18n";
import { DASH, int, money } from "@/shared/lib";
import { BaseChart, type ChartSize, type ChartState, type EChartsType } from "@/shared/ui/chart";

import { buildProjectChart } from "./model/project";

export interface ProjectChartProps {
  /** The repo's ledger rows, filtered by the page; the widget never reads the store. */
  rows: readonly unknown[];
  /** The repo, for the panel's accessible name. */
  repo: string;
  /** The project's merged-task count, for the caption. */
  merged: number | null;
  /** The project's task count, for the caption. */
  tasks: number | null;
  /**
   * The block behind the rows failed. The widget cannot tell "this repo has no
   * dated row" from "the rows never arrived" - both are an empty list - so the
   * page that holds the store says which of the two it is.
   */
  unavailable?: boolean;
  /** Fixed chart dimensions for jsdom tests; production follows the layout. */
  size?: ChartSize;
}

const props = withDefaults(defineProps<ProjectChartProps>(), { unavailable: false });

const seriesNames = computed(() => ({ merged: t("projects.chartHead") }));

/** The reader's motion preference: a dashboard chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const view = computed(() =>
  buildProjectChart({ rows: props.rows, names: seriesNames.value }, reducedMotion()),
);

/**
 * The tooltip: the day's merged/total rows and its priced cost, through the
 * shared formatters. The facts ride on the data item the model attached, so
 * the formatter never re-walks the rows.
 */
const tipFormatter = (params: unknown): string => {
  const entry = Array.isArray(params) ? params[0] : params;
  const record =
    typeof entry === "object" && entry !== null && !Array.isArray(entry)
      ? (entry as Record<string, unknown>)
      : null;
  if (record === null) return "";
  const data =
    typeof record.data === "object" && record.data !== null
      ? (record.data as { day?: string; total?: number; cost?: number | null; priced?: boolean; dash?: string })
      : null;
  const day = data?.day ?? String(record.name ?? "");
  const total = data?.total ?? 0;
  const mergedRow = t("money.colMerged");
  const costRow = t("eff.detailCost");
  const cost = data !== null && data !== undefined && data.priced && typeof data.cost === "number"
    ? money(data.cost)
    : DASH;
  return `${day}\n${mergedRow}: ${int(record.value)} / ${int(total)}\n${costRow}: ${cost}`;
};

const chartOption = computed(() => {
  const base = view.value.option;
  if (base === null) return null;
  return { ...base, tooltip: { ...(base.tooltip as object), formatter: tipFormatter } };
});

/**
 * Which of the chart's three states the panel is in. `unavailable` outranks the
 * option: a failed block can leave the previous rows on screen, and drawing
 * them would claim the figure is current. The page hands the flag down because
 * the widget never reads the store.
 */
const chartState = computed<ChartState>(() => {
  if (props.unavailable) return "unavailable";
  return chartOption.value === null ? "empty" : "ok";
});

const titleText = computed(() => t("projects.chartHead"));
const emptyText = computed(() => t("projects.chartEmpty"));
const unavailableText = computed(() => t("chart.unavailable"));
const ariaText = computed(() => t("projects.chartAria", { repo: props.repo }));

/** The legacy `#project-chart-note`: how many days the window shows. */
const noteText = computed(() =>
  props.unavailable || view.value.facts.days === 0
    ? null
    : t("projects.chartNote", { n: view.value.facts.days }),
);

const captionText = computed(() => {
  if (props.unavailable || chartOption.value === null) return "";
  return t("projects.chartCaption", { merged: int(props.merged), tasks: int(props.tasks) });
});

const chartRef = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  getInstance: (): EChartsType | null => chartRef.value?.getInstance() ?? null,
});
</script>

<style scoped>
.money-project__caption {
  /* The page's global `.caption` carries the color and the size; inside the
     panel the rhythm is the panel's own, so only the margin is restated. */
  margin: 0;
}
</style>
