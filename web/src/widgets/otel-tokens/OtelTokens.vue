<!--
  «Токены по типам» - the token dashboard, in the page, as a table.

  This panel replaces the card that opened Grafana's `otel-tokens` dashboard.
  The card was not a missing series: `claude_code_token_usage_tokens_total` has
  been in Prometheus all along (`ops/otel/series-map.json`, measured 2026-11-29),
  and the dashboard it opened is `sum by (type)` of exactly that counter. What
  the card added over a query was a link - and, on the page this replaces, a
  dashboard whose `session_id` variable was empty, so it opened on nothing.

  **A table, not a chart, and the numbers are why.** On this stack the five
  types span three orders of magnitude (measured 2026-11-29: 7.05·10⁸ cache
  reads against 9.55·10⁵ output tokens). A bar per type, or a stack of shares,
  would draw one visible bar and four invisible slivers - a chart that cannot
  show its own data. Five rows with the exact count and the share carry the same
  statement and keep all five readable.

  **No window, on purpose.** The series is a running counter: a window of it
  would be a rate, and `increase()`/`rate()` on this counter are fiction (the
  producer re-registers it often enough that Prometheus sees a reset almost
  every scrape - measured: `rate` answered 5.4 million cache tokens a second
  against a 7·10⁸ total). The panel prints the counter, the caption says so, and
  the page's window control is left to the panels it applies to. The composable
  still polls every 30 s, which is what a running total needs.
-->
<template>
  <section class="panel otel-tokens" data-widget="otel-tokens" :data-tokens-state="shown">
    <header class="panel-head">
      <h2 class="otel-tokens__title">{{ t("obs.tokens.title") }}</h2>
    </header>

    <div v-if="shown === 'ok'" class="table-wrap">
      <table :aria-label="t('obs.tokens.title')">
        <thead>
          <tr>
            <th scope="col">{{ t("obs.tokens.colType") }}</th>
            <th scope="col" class="num">{{ t("obs.tokens.colTokens") }}</th>
            <th scope="col" class="num">{{ t("obs.tokens.colShare") }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.key">
            <td class="mono">{{ row.label }}</td>
            <td class="num">{{ int(row.tokens) }}</td>
            <td class="num dim" data-token-share>{{ shareOf(row) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <EmptyState v-else-if="shown === 'loading'" kind="loading" for="otel-tokens">
      <template #body>{{ t("obs.tokens.loading") }}</template>
    </EmptyState>

    <EmptyState v-else-if="shown === 'empty'" kind="empty" for="otel-tokens">
      <template #body>{{ t("obs.tokens.empty") }}</template>
    </EmptyState>

    <EmptyState v-else kind="unavailable" for="otel-tokens">
      <template #body>{{ t("obs.tokens.unavailable") }}</template>
    </EmptyState>

    <p v-if="shown === 'ok'" class="caption" data-tokens-caption>{{ t("obs.tokens.caption") }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, unref } from "vue";
import type { Ref } from "vue";

import { seriesMap, tokensByTypeQuery, type SeriesMap } from "@/entities/otel";
import { otelQuery, type OtelQueryResult, type Range } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int, num, useRangeQuery, type QueryState } from "@/shared/lib";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { tokenRowsOf, type TokenRow } from "./model/rows";

export interface OtelTokensProps {
  /** The page's window. The counter ignores it; a period click re-asks. */
  range?: Range | Ref<Range>;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
}

registerMessages("en", en);
registerMessages("ru", ru);

/** The window the panel falls back to when the page hands none down. */
const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelTokensProps>(), {
  range: undefined,
  catalog: undefined,
});

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);
const rangeRef: Ref<Range> = computed(() => unref(props.range) ?? DEFAULT_RANGE);

const query = useRangeQuery(
  async (): Promise<OtelQueryResult> => otelQuery(tokensByTypeQuery(activeCatalog.value)),
  { range: rangeRef },
);

const rows = computed<TokenRow[]>(() => tokenRowsOf(query.data.value, t("obs.tokens.noType")));

/** `ok` with no row is the empty sentence: five zeros are not a table. */
const shown = computed<QueryState>(() =>
  query.state.value === "ok" && rows.value.length === 0 ? "empty" : query.state.value,
);

/** The share, or a dash when the stack counted no token at all. */
function shareOf(row: TokenRow): string {
  if (row.share === null) return "—";
  return `${num(row.share * 100, 1)}\u00a0%`;
}

defineExpose({
  refresh: () => query.refresh(),
});
</script>

<style scoped>
.otel-tokens__title {
  margin: 0;
}

/* A five-row table beside a console that answers with eight: the row would
   stretch this card to the neighbour's height and leave a hole under the
   caption. The card ends where its content ends, and the field shows below it -
   which is what the elevation scale is made of. */
.otel-tokens {
  align-self: start;
}

.otel-tokens caption,
.otel-tokens__caption {
  margin: 0;
}

/* The same rule as every short table in a panel: the global head sticky to the
   64 px bar is for long lists the page scrolls past, not for five rows. */
.otel-tokens :deep(thead th) {
  position: static;
}
</style>
