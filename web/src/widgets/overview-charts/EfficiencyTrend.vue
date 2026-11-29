<!--
  The efficiency panel (redesign-overview "Секция 4"): the curve of the window,
  the window's median as a dashed reference, and a chip that says which way the
  window is going - three answers on one canvas, because a lime line alone does
  not say "up" or "down".

  **Where the numbers come from.** `summary.efficiency` (the server's
  rubric-split trend) is preferred and nothing produces it yet, so today the
  panel reads the daily series the payload carries (`summary.days[].eff`, five
  measured days of fourteen on the golden board). The switch lives in
  `model/efficiency-trend.ts`'s `trendViewOf`, so the day it starts arriving the
  panel moves over without a second edit here.

  **What is read from which block.** Each figure goes through the block whose
  `carries` names it (`overview.trend` for the days, spend and the trend,
  `overview.kpi` for the rework share, `overview.money` for the per-merge bill),
  so a block that never arrived dashes its own cells and never blanks a
  sibling's.

  **The chip states its window.** "растёт · 4,4 п./день за 5 дн." - the measure,
  the slope and how many days carried a value, so the reader knows the arrow is
  a fit over five points and not a claim about the fortnight.
-->

<template>
  <section class="panel efficiency" data-widget="efficiency">
    <header class="panel-head efficiency__head">
      <h2 class="efficiency__title">{{ t("eff.title") }}</h2>
      <div class="efficiency__ink">
        <span v-if="direction !== null" class="eff-dir" :data-dir="direction.dir">
          <span class="eff-dir__arrow" aria-hidden="true">{{ direction.arrow }}</span>
          <span class="eff-dir__text">{{ direction.text }}</span>
        </span>
        <span class="efficiency__ver" data-eff-median>
          <span v-if="version !== null" class="ver" :title="versionTip">{{ version }}</span>
        </span>
      </div>
    </header>
    <BaseChart :option="chartOption" :empty-text="emptyText" :size="size" />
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
  directionOf,
  efficiencyStatsOf,
  toTrendOption,
  trendFactsOf,
  trendViewOf,
  windowPointsOf,
  type TrendTexts,
} from "./model/efficiency-trend";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface EfficiencyTrendProps {
  size?: ChartSize;
}

const props = defineProps<EfficiencyTrendProps>();

const store = useAppState();

/** The block that carries the day axis, the spend days and the trend block. */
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
 * (requirement 5.9). The panel draws three blocks' figures: the trend and its
 * day series (`overview.trend`), the rework share (`overview.kpi`) and the
 * per-merge bill (`overview.money`).
 */
function carriedBy(blockId: string, path: string): unknown {
  return store.has([blockId]) ? summaryOf()?.[path] : undefined;
}

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** What the panel draws: the rubric reading when it exists, the days otherwise. */
const view = computed(() =>
  trendViewOf(
    carriedBy(TREND_BLOCK, "efficiency"),
    carriedBy(TREND_BLOCK, "spend"),
    carriedBy(TREND_BLOCK, "days"),
  ),
);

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

/** The day facts the tooltip prints. */
const facts = computed(() => trendFactsOf(carriedBy(TREND_BLOCK, "days")));

/** The rubric version of the current segment - only the rubric source has one. */
const version = computed(() => {
  const current = view.value;
  if (current === null || current.source !== "rubric") return null;
  return current.series[current.series.length - 1]?.version ?? null;
});
const versionTip = computed(() => t("effm.verTip", { version: version.value ?? "" }));

const texts = computed<TrendTexts>(() => ({
  breakLabel: t("eff.breakLabel"),
  verTip: (value: string) => t("effm.verTip", { version: value }),
  medianLine: (value: string) => t("eff.medianLine", { value }),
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
  view.value === null ? null : toTrendOption(view.value, facts.value, texts.value, reducedMotion()),
);

/**
 * The direction chip, or nothing.
 *
 * Three pieces of evidence, one sentence: the fitted slope over the drawn days
 * of the window (never the last day's jump), the band that reads as flat, and
 * the count of days the fit rests on. Fewer than three days is not a trend, so
 * the chip does not exist - an empty space is more honest than an arrow drawn
 * from two points.
 */
const direction = computed<{ dir: "up" | "down" | "flat"; arrow: string; text: string } | null>(() => {
  const current = view.value;
  if (current === null) return null;
  const found = directionOf(windowPointsOf(current));
  if (found === null) return null;
  const key = `eff.dir.${found.dir}` as "eff.dir.up" | "eff.dir.down" | "eff.dir.flat";
  return {
    dir: found.dir,
    arrow: found.dir === "up" ? "\u25b2" : found.dir === "down" ? "\u25bc" : "\u2014",
    text: t(key, { value: num(Math.abs(found.slope), 1), days: int(found.days) }),
  };
});

/**
 * Two different absences, two different sentences: a payload with no series at
 * all says so, a series too thin to read says the legacy "fewer than two days"
 * line. Both are the `empty` state - never an axis with a lone point on it.
 */
const emptyText = computed(() => (view.value === null ? t("ovw.trend.empty") : t("eff.notEnough")));

/** "tasks 4.00 ₽ (ledger) · credits ... · conductor ..." for the per-merge stat. */
const perMergeTitle = computed(() => {
  const budget = specBudget.value;
  const source = (label: string | null): string => label ?? DASH;
  const parts = t("overview.specBudgetParts", {
    tasks: money(budget.tasksRub),
    tasksSource: source(budget.tasksSource),
    credits: money(budget.creditsRub),
    creditsSource: source(budget.creditsSource),
    conductor: money(budget.conductorRub),
    conductorSource: source(budget.conductorSource),
  });
  return budget.perMergeRub === null ? `${t("overview.perMergeSpecUnknown")}\n${parts}` : parts;
});

/** The five stat boxes under the chart, the legacy rows with their notes. */
const statBoxes = computed<Array<{ label: string; value: string; note: string; title?: string }>>(() => {
  const current = stats.value;
  const deltaSign = current.delta === null || current.delta >= 0 ? "+" : "\u2212";
  return [
    {
      label: t("eff.statMedian"),
      value: current.median === null ? DASH : `${num(current.median, 0)}%`,
      note: t("eff.statMedianNote", { n: current.medianDays }),
    },
    {
      label: t("eff.statLast"),
      value: current.last === null ? DASH : `${num(current.last.eff, 1)}%`,
      note:
        current.delta === null
          ? DASH
          : t("eff.statLastNote", { sign: deltaSign, value: num(Math.abs(current.delta), 1) }),
    },
    {
      label: t("overview.fixShare"),
      value: current.fixShareValue === null ? DASH : `${num(current.fixShareValue, 0)}%`,
      note: t("eff.statReworkNote", { limit: num(current.fixShareLimit, 0) }),
    },
    {
      label: t("eff.statCostPerMerge"),
      value: specBudget.value.perMergeRub === null ? DASH : `\u2248 ${money(specBudget.value.perMergeRub)}`,
      note: t("overview.perMergeSpecSub", { n: int(specBudget.value.merged) }),
      title: perMergeTitle.value,
    },
    {
      label: t("eff.statPriced"),
      value: current.coveragePct === null ? DASH : `${num(current.coveragePct, 0)}%`,
      note: t("eff.coverageNote", { priced: int(current.pricedTasks), rows: int(current.tasksWithCostField) }),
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

.efficiency__head {
  align-items: baseline;
}

/* The panel's title is the small uppercase label the rest of the page uses, so
 * the eye lands on the chip and the figure rather than on the word
 * "Эффективность" (hierarchy by de-emphasising). */
.efficiency__title {
  margin: 0;
}

.efficiency__ink {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  min-width: 0;
}

/* The direction chip: a word, an arrow and the slope. Colour repeats the word
 * and never replaces it - the arrow is there for a reader who cannot see it. */
.eff-dir {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  color: var(--gray);
  font-size: var(--type-small-size);
  line-height: 1.2;
  white-space: nowrap;
}

.eff-dir[data-dir="up"] { color: var(--pos); }
.eff-dir[data-dir="down"] { color: var(--neg); }

.eff-dir__arrow { font-size: 10px; }

.eff-dir__text {
  font-variant-numeric: tabular-nums;
  /* The word is read as body text, so it stays at the ink colour's contrast:
   * the tone is on the arrow and on a faint wash, not on 12 px prose. */
  color: var(--ink);
}

.efficiency__ver { min-height: 16px; }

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

/* A stat is a recessed box, not a third panel: the hairline is its only
 * outline and it casts no shadow (design.md, правило 1). */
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
  color: var(--ink);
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
