<!--
  «Ретраи» - how many retries happened in the page's window.

  The panel used to draw `sum(increase(<retry counter>[90s]))` as a line, and on
  the live stack it drew a flat nothing: measured 2026-11-29, the counter is
  sparse (four series, `absent-until-event`) and `increase` over one 90 s step
  answers zero whenever the step holds no retry - 241 zero points over six hours,
  which reads as a broken chart. When the window really holds no retry the
  answer is not "no data", it is **zero**, and the owner asked for exactly that
  sentence: «за окно событий не было» is a fact the counter can state, a blank
  panel is not.

  So the measurement is `sum(increase(counter[<window>]))` (`retriesInWindowQuery`),
  asked once, at the window's own end: the growth of the retry counter across
  the whole window. The counter does increment (four series held 8 retries at
  measurement time), so `increase` is the honest reading here - the defect was
  the *step*, not the function: `increase(…[90s])` answered 241 zeros over six
  hours because a 90-second step rarely holds a retry.

  Three readings, and the difference between them is the point:

    * a number, `0` included - the stack counted and the count is what it is;
    * `empty` - the answer carried no series at all: the stack has no retry
      counter to speak of (the catalogue calls it `absent-until-event`);
    * `unavailable` - the stack did not answer. Never the same sentence as the
      two above.

  Motion: none. A poll re-renders the same figure, and a figure that grows on
  every refresh is a page that moves while it is read.
-->
<template>
  <section class="panel otel-retries" data-widget="otel-retries" :data-retries-state="state">
    <header class="panel-head">
      <h2 class="otel-retries__title">{{ t("obs.retries.title") }}</h2>
    </header>

    <template v-if="state === 'ok'">
      <p class="otel-retries__figure num" data-retries-total>{{ totalText }}</p>
      <p class="caption" data-retries-caption>{{ caption }}</p>
    </template>

    <EmptyState v-else-if="state === 'loading'" kind="loading" for="otel-retries">
      <template #body>{{ t("obs.retries.loading") }}</template>
    </EmptyState>

    <EmptyState v-else-if="state === 'empty'" kind="empty" for="otel-retries">
      <template #body>{{ t("obs.retries.empty", { window: windowLabel }) }}</template>
    </EmptyState>

    <EmptyState v-else kind="unavailable" for="otel-retries">
      <template #body>{{ t("obs.retries.unavailable") }}</template>
    </EmptyState>
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";
import type { Ref } from "vue";

export interface OtelRetriesProps {
  /** The page's window: its length is the span the number is counted over. */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч»), printed in the caption and the empty line. */
  windowLabel: string;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
}
</script>

<script setup lang="ts">
import { computed, unref } from "vue";

import { retriesInWindowQuery, seriesMap } from "@/entities/otel";
import { otelQuery, type OtelQueryResult, type PromSeries } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int, localClock, useRangeQuery, type QueryState } from "@/shared/lib";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

/** The window the panel falls back to when the page hands none down. */
const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelRetriesProps>(), {
  range: undefined,
  catalog: undefined,
});

const rangeRef: Ref<Range> = computed(() => unref(props.range) ?? DEFAULT_RANGE);
const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

/** Whether the catalogue carries a retry counter to ask about at all. */
const hasCounter = computed<boolean>(() => retriesInWindowQuery(activeCatalog.value, 1) !== null);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    // The window's length is the span the number is counted over; the answer is
    // asked at the window's own end, so the caption names the moment it is about.
    const spanSec = Math.max(1, Math.round(r.end - r.start));
    const expr = retriesInWindowQuery(activeCatalog.value, spanSec);
    if (expr === null) return { status: "success", data: { resultType: "vector", result: [] } };
    return otelQuery(expr, r.end);
  },
  // `0` retries in a window is a count, not an absence.
  { range: rangeRef, immediate: hasCounter.value, zerosAreData: true },
);

/** The answer's single value: the sum of every series the query returned. */
function totalOf(series: readonly PromSeries[] | null): number | null {
  let total = 0;
  let measured = false;
  for (const item of series ?? []) {
    const raw = item.value?.[1];
    if (raw === undefined) continue;
    const value = Number(raw);
    if (!Number.isFinite(value)) continue;
    measured = true;
    total += value;
  }
  return measured ? total : null;
}

const totalText = computed<string>(() => {
  const total = totalOf(query.data.value);
  return total === null ? "0" : int(total);
});

/** The moment the number is about, in the reader's own zone («15:59»). */
const at = computed<string>(() => {
  const moment = query.data.value?.[0]?.value?.[0];
  return typeof moment === "number" && Number.isFinite(moment)
    ? localClock(new Date(moment * 1000).toISOString())
    : "";
});

const caption = computed<string>(() =>
  t("obs.retries.caption", { window: props.windowLabel, at: at.value }),
);

/** The composable's state, with the "no counter in the catalog" case folded in. */
const state = computed<QueryState>(() =>
  hasCounter.value ? query.state.value : "empty",
);

defineExpose({
  refresh: () => query.refresh(),
});
</script>

<style scoped>
.otel-retries__title {
  margin: 0;
}

/* The panel's subject is one number. At `--type-figure-lg` it carries the panel
   without becoming the page's hero: the hero figure belongs to «Обзор» and
   «Деньги», and this board has no second of that size. */
.otel-retries__figure {
  margin: 0;
  color: var(--ink);
  font-size: var(--type-figure-lg-size);
  font-weight: 600;
  line-height: var(--type-figure-lg-line);
  letter-spacing: 0.01em;
}
</style>
