<!--
  «Сессии» - how many sessions **started** in the page's window.

  This panel used to draw `sum by (dimension) (increase(<session counter>[90s]))`
  as a stacked chart, and on the live stack it drew nothing: measured
  2026-11-29, the counter is one series per session, created at `1` and never
  incremented, so `increase()` - which measures growth *between samples* -
  answered zero in every point of the window. The panel said «За окно 6 ч данных
  нет» while 56 sessions had started.

  Two things follow, and both are the owner's reading of the page («за 6 часов
  началось N сессий»):

    * the measurement counts the series that **were not there at the window's
      start** (`sessionsInWindowQuery`:
      `count(count_over_time(c[6h]) unless c offset 6h)`), asked once, at the
      window's own end - an instant answer, a number, no time axis. `increase`
      cannot answer it: this counter is created at `1` and never grows, and the
      producer drops the series when the session ends, so a difference of totals
      nets finished sessions against new ones (measured 2026-11-29: 48 against
      102). `unless` and not `-`: vector arithmetic drops a split group with no
      series at the start and goes negative on a lookback edge (measured: 15
      against 20, an empty vector against 70, and a printed `-1`);
    * the split is the one the measured catalog actually carries on this
      counter, `is_subagent` (main vs subagent sessions). The old switch
      offered `agent`, `model` and `runtime`: the first two are not labels of
      this counter at all, and `runtime` was answered off a *different* series
      (`traces_span_metrics_calls_total`, agent invocations), so the panel was
      titled «Сессии» and counted something else. A switch that can only be
      pressed on a foreign measurement is not honesty, it is noise - it is
      gone, and the split that exists is printed under the figure.

  Zero is a legitimate answer and is printed as `0`: «за окно не началось ни
  одной сессии» is a measurement. That is why the expression itself ends in a
  zero fill (`or vector(0)` for the total, a labelled `* 0` for the split): an
  aggregation over an empty set would otherwise hand the panel nothing to draw,
  and the panel would print the «стек не отдал счётчик» sentence over a window
  in which nothing merely started. `useRangeQuery`'s `zerosAreData` keeps that
  zero; `obs.sessions.empty` is left for an answer that carried no series at
  all, which now means the counter itself has nothing to say.

  Motion: none of its own. The number is data the reader came for, and there is
  no entrance to animate - a poll that re-renders a figure must not make it
  move (`design.md`, «Данные не анимируются»).
-->
<template>
  <section
    class="panel otel-sessions"
    data-widget="otel-sessions"
    :data-sessions-state="shown"
  >
    <header class="panel-head">
      <h2 class="otel-sessions__title">{{ t("obs.sessions.title") }}</h2>
    </header>

    <template v-if="shown === 'ok'">
      <p class="otel-sessions__figure num" data-sessions-total>{{ totalText }}</p>

      <ul v-if="split.length > 1" class="otel-sessions__split" data-sessions-split>
        <li v-for="row in split" :key="row.key" class="otel-sessions__split-row">
          <span class="otel-sessions__split-label">{{ labelOf(row.key) }}</span>
          <span class="otel-sessions__split-count num">{{ int(row.count) }}</span>
        </li>
      </ul>

      <p class="caption" data-sessions-caption>{{ caption }}</p>

      <!-- The shape under the figure: how many sessions are alive at every
           instant of the window (`count(counter)`, measured 51 → 84 over six
           hours). The figure counts what started; this line is the quantity
           that is alive, and the caption below it says so. -->
      <div class="otel-sessions__shape">
        <BaseChart
          :option="lineOption"
          :state="lineQuery.state.value"
          :empty-text="t('obs.sessions.lineEmpty', { window: windowLabel })"
          :unavailable-text="t('obs.sessions.unavailable')"
          :loading-text="t('obs.sessions.loading')"
          :size="size"
          data-sessions-line
        />
        <p class="caption" data-sessions-line-caption>{{ lineCaption }}</p>
      </div>
    </template>

    <EmptyState v-else-if="shown === 'loading'" kind="loading" for="otel-sessions">
      <template #body>{{ t("obs.sessions.loading") }}</template>
    </EmptyState>

    <EmptyState
      v-else-if="shown === 'noSeries'"
      kind="empty"
      for="otel-sessions"
      data-sessions-noseries
    >
      <template #body>{{ t("obs.sessions.noSeries") }}</template>
    </EmptyState>

    <EmptyState v-else-if="shown === 'empty'" kind="empty" for="otel-sessions">
      <template #body>{{ t("obs.sessions.empty", { window: windowLabel }) }}</template>
    </EmptyState>

    <EmptyState v-else kind="unavailable" for="otel-sessions">
      <template #body>{{ t("obs.sessions.unavailable") }}</template>
    </EmptyState>
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";
import type { Ref } from "vue";

export interface OtelSessionsProps {
  /** The page's window: its length is the span the number is counted over. */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч»), printed in the caption and the empty line. */
  windowLabel: string;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
  /** Fixed chart box for jsdom tests; the layout decides in production. */
  size?: ChartSize;
}
</script>

<script setup lang="ts">
import { computed, unref } from "vue";

import {
  SESSION_SPLIT_LABEL,
  liveSessionsQuery,
  seriesMap,
  sessionsInWindowQuery,
  type SeriesMap as Catalog,
} from "@/entities/otel";
import { otelQuery, otelQueryRange, type OtelQueryResult } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int, localClock, useRangeQuery, type QueryState } from "@/shared/lib";
import { BaseChart, toSingleLineOption, type ChartSize, type EChartsOption } from "@/shared/ui/chart";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { momentOf, sessionRowsOf, sumOf, type SessionRow } from "./model/totals";

registerMessages("en", en);
registerMessages("ru", ru);

/** The window the panel falls back to when the page hands none down. */
const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelSessionsProps>(), {
  range: undefined,
  catalog: undefined,
  size: undefined,
});

const rangeRef: Ref<Range> = computed(() => unref(props.range) ?? DEFAULT_RANGE);
const activeCatalog = computed<Catalog>(() => props.catalog ?? seriesMap);

/** Whether the catalogue carries a session counter to ask about at all. */
const hasCounter = computed<boolean>(
  () => sessionsInWindowQuery(activeCatalog.value, 1) !== null,
);

/** The label the split is printed under: `is_subagent`, when it is measured. */
const splitLabel = computed<string | null>(() =>
  activeCatalog.value.series?.sessionCount?.labels.includes(SESSION_SPLIT_LABEL)
    ? SESSION_SPLIT_LABEL
    : null,
);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    // The window's length is the span the number is counted over; the answer is
    // asked at the window's own end, not at the stack's `now`, so a poll 30 s
    // later cannot silently move the moment the caption names.
    const spanSec = Math.max(1, Math.round(r.end - r.start));
    const expr = sessionsInWindowQuery(activeCatalog.value, spanSec, splitLabel.value);
    if (expr === null) return { status: "success", data: { resultType: "vector", result: [] } };
    return otelQuery(expr, r.end);
  },
  // A zero here is a count, not an absence: the panel prints it as a number.
  { range: rangeRef, immediate: hasCounter.value, zerosAreData: true },
);

const split = computed<SessionRow[]>(() => {
  if (query.state.value !== "ok") return [];
  const label = splitLabel.value;
  return label === null ? [] : sessionRowsOf(query.data.value, label);
});

const totalText = computed<string>(() => {
  const total = sumOf(query.state.value === "ok" ? query.data.value : null);
  return total === null ? "0" : int(total);
});

/** The moment the number is about, in the reader's own zone («15:59»). */
const at = computed<string>(() => {
  const moment = momentOf(query.data.value);
  return moment === null ? "" : localClock(new Date(moment * 1000).toISOString());
});

const caption = computed<string>(() =>
  t("obs.sessions.caption", { window: props.windowLabel, at: at.value }),
);

/**
 * The shape: how many sessions Prometheus holds at each instant of the window.
 *
 * A second question, on its own composable, because it is a different shape of
 * answer - a matrix over the window, where the figure is one instant. A failure
 * of this one must not take the figure down, so the chart carries its own
 * state and the panel keeps its number.
 *
 * `zerosAreData` because a window in which nothing is alive is a measurement,
 * not an absence: a flat zero line is drawn as a flat zero line.
 */
const lineQuery = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    const expr = liveSessionsQuery(activeCatalog.value);
    if (expr === null) return { status: "success", data: { resultType: "matrix", result: [] } };
    return otelQueryRange(expr, r);
  },
  { range: rangeRef, immediate: hasCounter.value, zerosAreData: true },
);

/** The reader's motion preference: a polling board chart never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

const lineOption = computed<EChartsOption | null>(() => {
  if (lineQuery.state.value !== "ok") return null;
  return toSingleLineOption(lineQuery.data.value, {
    reducedMotion: reducedMotion(),
    name: t("obs.sessions.lineName"),
  });
});

const lineCaption = computed<string>(() =>
  t("obs.sessions.lineCaption", { window: props.windowLabel }),
);

/** A split value as the page spells it: the producer writes `true`/`false`. */
function labelOf(key: string): string {
  if (key === "true") return t("obs.sessions.split.subagent");
  if (key === "false") return t("obs.sessions.split.main");
  return key === "" ? t("obs.sessions.unlabeled") : key;
}

const shown = computed<QueryState | "noSeries">(() => {
  if (!hasCounter.value) return "noSeries";
  return query.state.value;
});

defineExpose({
  refresh: () => query.refresh(),
});
</script>

<style scoped>
.otel-sessions__title {
  margin: 0;
}

/* One figure per page, and this is not it: the page's own hero number lives on
   «Обзор» и «Деньги». At `--type-figure-lg` the count reads as the panel's
   subject without competing with a chart beside it, and the token is the same
   one `money-hero` uses for its second-level figures. */
.otel-sessions__figure {
  margin: 0;
  color: var(--ink);
  font-size: var(--type-figure-lg-size);
  font-weight: 600;
  line-height: var(--type-figure-lg-line);
  letter-spacing: 0.01em;
}

/* The split is a pair of lines under the figure, not a table: two rows, a label
   on the left and a number hard right, on the panel's own gap scale. A row
   wraps its label rather than pushing the count out of the panel at 390 px -
   `min-width: 0` on the label is what lets it shrink, and the count keeps its
   own width. */
.otel-sessions__split {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}

.otel-sessions__split-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
}

.otel-sessions__split-label {
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  min-width: 0;
}

.otel-sessions__split-count {
  flex: 0 0 auto;
  color: var(--text);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

/* The shape under the figure. `--chart-height` is what `BaseChart` reads for
   its box: 120 px, not the 260 a panel's only chart gets, because here the
   chart is the second reading - the number above it is the first. */
.otel-sessions__shape {
  --chart-height: 120px;
  margin-top: var(--space-3);
}

/* The two captions of one panel: the figure's and the line's. They are the same
   body and colour - the difference between them is the words, not the weight. */
.otel-sessions__shape .caption {
  margin-top: var(--space-1);
}
</style>
