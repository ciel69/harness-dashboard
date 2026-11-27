<!--
  The efficiency panel (frontend-vue item 19): the trend the server split by
  rubric version - one line per segment, the median, and the v1 -> v2 seam
  only when the payload names a break - with the rubric version as a badge at
  the median value above the chart and in every point's tooltip (Requirement
  9.2, the one behaviour this port keeps from the removed effmatrix view).

  A payload without `summary.efficiency` is the empty chart with its own
  sentence, never an exception, while the stat row under the chart stays
  alive: the stats read the day-level series, not the block. Each figure is
  read through the block whose `carries` names it (`overview.trend` for the
  days and spend, `overview.kpi` for the rework share, `overview.money` for
  the per-merge bill), so a block that never arrived dashes its own cells and
  never blanks a sibling's.
-->
<template>
  <section class="panel efficiency" data-widget="efficiency">
    <header class="panel-head">
      <h2>{{ t("eff.title") }}</h2>
      <span class="muted mono" data-eff-median>
        {{ medianText }}
        <span v-if="reading !== null" class="ver" :title="versionTip">{{ reading.version }}</span>
      </span>
    </header>
    <BaseChart
      :option="chartOption"
      :empty-text="emptyText"
      :size="size"
      :group="DAY_CURSOR_GROUP"
    />
    <p class="caption efficiency__caption" :title="t('eff.scaleWeights')">{{ t("eff.scale") }}</p>
    <div class="eff-stats">
      <div v-for="stat in statBoxes" :key="stat.label" class="eff-stat">
        <div class="k">{{ stat.label }}</div>
        <div class="v" :title="stat.title">{{ stat.value }}</div>
        <div class="n">{{ stat.note }}</div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { specBudgetView } from "@/entities/money";
import { DASH, int, money, num } from "@/shared/lib";
import { t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import {
  efficiencyDaysOf,
  efficiencyReadingOf,
  efficiencyStatsOf,
  toTrendOption,
  trendFactsOf,
  type TrendTexts,
} from "./model/efficiency-trend";
import { DAY_CURSOR_GROUP } from "./model/spend";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface EfficiencyTrendProps {
  size?: ChartSize;
}

const props = defineProps<EfficiencyTrendProps>();

const store = useAppState();

/** The block that carries the day axis and the spend days. */
const TREND_BLOCK = "overview.trend";
/** The block that carries `summary.fixShare` (the rework-share stat). */
const KPI_BLOCK = "overview.kpi";
/** The block that carries `summary.cost` (the per-merge bill and coverage). */
const MONEY_BLOCK = "overview.money";
/** The block that carries `summary.specBudget` (the full price behind the per-merge stat). */
const BUDGET_BLOCK = "budget.summary";

/** The `summary` block as a record, or null. */
function summaryOf(): Record<string, unknown> | null {
  const summary = store.data?.["summary"];
  return summary !== null && typeof summary === "object" ? (summary as Record<string, unknown>) : null;
}

/**
 * A `summary` path only when the block whose `carries` names it has arrived
 * (requirement 5.9). The panel draws three blocks' figures: the day axis and
 * spend days (`overview.trend`), the rework share (`overview.kpi`) and the
 * per-merge bill (`overview.money`). Each read goes through its own block, so a
 * missing trend block leaves the spend-derived cells at the dash while the two
 * money cells still answer from the blocks that did arrive - and a missing
 * money block never borrows the trend's number.
 */
function carriedBy(blockId: string, path: string): unknown {
  return store.has([blockId]) ? summaryOf()?.[path] : undefined;
}

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const reading = computed(() => efficiencyReadingOf(summaryOf()?.["efficiency"]));
const stats = computed(() =>
  efficiencyStatsOf({
    spend: carriedBy(TREND_BLOCK, "spend"),
    days: carriedBy(TREND_BLOCK, "days"),
    fixShare: carriedBy(KPI_BLOCK, "fixShare"),
    cost: carriedBy(MONEY_BLOCK, "cost"),
  }),
);

/** The full price of the specs over the merges; the old task-bill figure is not read. */
const specBudget = computed(() => specBudgetView(carriedBy(BUDGET_BLOCK, "specBudget")));

/** The day axis the trend shares with the spend chart, and the day facts. */
const axis = computed(() => efficiencyDaysOf(carriedBy(TREND_BLOCK, "spend"), carriedBy(TREND_BLOCK, "days")));
const facts = computed(() => trendFactsOf(carriedBy(TREND_BLOCK, "days")));

const texts = computed<TrendTexts>(() => ({
  breakLabel: t("eff.breakLabel"),
  verTip: (version: string) => t("effm.verTip", { version }),
  detailMerged: t("eff.detailMerged"),
  detailRework: t("eff.detailRework"),
  detailUnder30: t("eff.detailUnder30"),
  detailCont: t("eff.detailCont"),
  detailViol: t("eff.detailViol"),
  detailCost: t("eff.detailCost"),
  detailTokens: t("eff.detailTokens"),
  factorTimeValue: (n: string) => t("eff.factorTimeValue", { n }),
  points: t("eff.points"),
  vsMedian: t("eff.vsMedian"),
}));

const chartOption = computed(() =>
  reading.value === null
    ? null
    : toTrendOption(
        reading.value,
        axis.value.map((day) => day.start),
        facts.value,
        texts.value,
        reducedMotion(),
      ),
);

/** The median above the chart, with the rubric badge at its side. */
const medianText = computed(() => t("eff.medianShort", { value: num(stats.value.median, 0) }));
const versionTip = computed(() => t("effm.verTip", { version: reading.value?.version ?? "" }));

/**
 * Two different absences, two different sentences: the payload without the
 * block says so, the block whose days are too thin to read says the legacy
 * "fewer than two days" line. Both are the `empty` state - never an axis with
 * a lone point floating on it.
 */
const emptyText = computed(() => (reading.value === null ? t("ovw.trend.empty") : t("eff.notEnough")));

/** "tasks 4.00 ₽ (ledger) · credits ... · conductor ..." for the per-merge stat. */
const perMergeTitle = computed(() => {
  const view = specBudget.value;
  const source = (label: string | null): string => label ?? DASH;
  const parts = t("overview.specBudgetParts", {
    tasks: money(view.tasksRub),
    tasksSource: source(view.tasksSource),
    credits: money(view.creditsRub),
    creditsSource: source(view.creditsSource),
    conductor: money(view.conductorRub),
    conductorSource: source(view.conductorSource),
  });
  return view.perMergeRub === null ? `${t("overview.perMergeSpecUnknown")}\n${parts}` : parts;
});

/** The five stat boxes under the chart, the legacy rows with their notes. */
const statBoxes = computed<Array<{ label: string; value: string; note: string; title?: string }>>(() => {
  const view = stats.value;
  const deltaSign = view.delta === null || view.delta >= 0 ? "+" : "\u2212";
  return [
    {
      label: t("eff.statMedian"),
      value: view.median === null ? DASH : `${num(view.median, 0)}%`,
      note: t("eff.statMedianNote", { n: view.medianDays }),
    },
    {
      label: t("eff.statLast"),
      value: view.last === null ? DASH : `${num(view.last.eff, 1)}%`,
      note:
        view.delta === null
          ? DASH
          : t("eff.statLastNote", { sign: deltaSign, value: num(Math.abs(view.delta), 1) }),
    },
    {
      label: t("overview.fixShare"),
      value: view.fixShareValue === null ? DASH : `${num(view.fixShareValue, 0)}%`,
      note: t("eff.statReworkNote", { limit: num(view.fixShareLimit, 0) }),
    },
    {
      label: t("eff.statCostPerMerge"),
      value: specBudget.value.perMergeRub === null ? DASH : `\u2248 ${money(specBudget.value.perMergeRub)}`,
      note: t("overview.perMergeSpecSub", { n: int(specBudget.value.merged) }),
      title: perMergeTitle.value,
    },
    {
      label: t("eff.statPriced"),
      value: view.coveragePct === null ? DASH : `${num(view.coveragePct, 0)}%`,
      note: t("eff.coverageNote", { priced: int(view.pricedTasks), rows: int(view.tasksWithCostField) }),
    },
  ];
});
</script>

<style scoped>
.efficiency {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.efficiency__caption {
  margin: 0;
  /* The weights live on the caption's own title, as the legacy panel did. */
  cursor: help;
}

.eff-stats {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
  margin-top: 6px;
}

.eff-stat {
  background: var(--panel-2);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 8px 10px;
  min-width: 0;
}

.eff-stat .k {
  color: var(--muted);
  font-size: 10.5px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.eff-stat .v {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: 19px;
  margin-top: 2px;
  letter-spacing: -0.01em;
}

.eff-stat .n {
  color: var(--muted);
  font-size: 10.5px;
  margin-top: 2px;
  overflow-wrap: anywhere;
}

@media (max-width: 1100px) {
  .eff-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .eff-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
