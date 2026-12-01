<!--
  «Список сессий» (redesign-observability R12.5, closes W-28): the door the
  «Сессия» page never had.

  Before this widget the sessions stack could draw how many runs happened and
  by which runtime, and nothing on any page led to `#/session/<id>`: `rg '#/session'`
  found only `legacy-hash.ts`. The list is that door. One series per
  `session_id`, one row each, and every row with an id is an ordinary
  `<a href="#/session/<id>">` - an ordinary link, not a `RouterLink`, because the
  page lives on hash history and the row must survive being rendered without a
  router at all (its own test mounts it bare).

  **A row is a session that started in the window.** The query is the counter
  itself (`sessionListQuery`), not `increase` over it: measured 2026-11-29, the
  session counter is created at `1` per session and never increments, so
  `increase` summed to zero for all 112 series and this panel said "no sessions"
  over 56 that had started. A session's start is the first sample of its series
  inside the window (see `model/rows.ts` for why that is exact enough to print).

  Five states, and they are not interchangeable:

    * `loading`       nothing has answered yet; the client has no timeout and
                      this widget does not invent one;
    * `ok`            a table of rows;
    * `empty`         the stack answered and no session started in this window -
                      the sentence names the window instead of printing a zero;
    * `unavailable`   the stack could not answer (502/504, no network, an error
                      body) - never "no sessions", which would be a lie;
    * `noLabel`       the catalogue has no `session_id` on the session counter,
                      so no query can be built at all. No request is sent.

  The list is capped at `SESSION_LIST_LIMIT` rows, newest first, so a busy
  window prints the sessions a reader is most likely to want and the caption
  says how many of the window's sessions are shown («строк: 12 из 49»).
-->

<template>
  <section
    class="panel otel-session-list"
    data-widget="otel-session-list"
    :data-session-state="state"
  >
    <header class="panel-head">
      <h2 class="otel-session-list__title">{{ t("obs.sessions.listTitle") }}</h2>
    </header>

    <div v-if="state === 'ok'" class="table-wrap">
      <table :aria-label="t('obs.sessions.listTitle')">
        <thead>
          <tr>
            <th scope="col">{{ t("obs.sessions.colId") }}</th>
            <th scope="col" class="num">{{ t("obs.sessions.colStarted") }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.key">
            <td class="otel-session-list__id">
              <a
                v-if="row.href !== null"
                class="session-row mono"
                :href="row.href"
                data-session-row
                :title="row.id"
                >{{ row.label }}</a
              >
              <span v-else class="mono" data-session-unlabeled>{{ row.label }}</span>
            </td>
            <td class="num">{{ startedOf(row) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <EmptyState v-else-if="state === 'loading'" kind="loading" for="otel-session-list">
      <template #body>{{ t("obs.sessions.loading") }}</template>
    </EmptyState>

    <EmptyState
      v-else-if="state === 'noLabel'"
      kind="unavailable"
      for="otel-session-list"
      data-session-nolabel
    >
      <template #body>{{ t("obs.sessions.noLabel") }}</template>
    </EmptyState>

    <EmptyState v-else-if="state === 'empty'" kind="empty" for="otel-session-list">
      <template #body>{{ t("obs.sessions.emptyWindow", { window: windowLabel }) }}</template>
    </EmptyState>

    <EmptyState v-else kind="unavailable" for="otel-session-list">
      <template #body>{{ t("obs.sessions.unavailable") }}</template>
    </EmptyState>

    <p v-if="state === 'ok'" class="caption" data-sessions-list-caption>
      {{ t("obs.sessions.listCaption", { window: windowLabel, rows: int(rows.length), total: int(total) }) }}
    </p>
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";
import type { Ref } from "vue";

/** The most rows one window may print (O-1, `design.md` "«Список сессий»"). */
export const SESSION_LIST_LIMIT = 12;

export interface OtelSessionListProps {
  /** The window the page shares; a change re-asks. */
  range: Range | Ref<Range>;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
  /** The window's own name (`1 ч`, `6 ч`…), for the empty sentence. */
  windowLabel: string;
}
</script>

<script setup lang="ts">
import { computed, unref } from "vue";

import { seriesMap, sessionListQuery } from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int, localClock, useRangeQuery, type QueryState } from "@/shared/lib";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { sessionRowsOf, startedCountOf, type SessionRow } from "./model/rows";

registerMessages("en", en);
registerMessages("ru", ru);

const props = withDefaults(defineProps<OtelSessionListProps>(), {
  catalog: undefined,
});

const rangeRef: Ref<Range> = computed(() => unref(props.range));
const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

/** Whether the catalogue can answer the list at all (`session_id` measured). */
const hasLabel = computed<boolean>(() => sessionListQuery(activeCatalog.value) !== null);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    const expr = sessionListQuery(activeCatalog.value);
    // The guard is the same predicate as `hasLabel`; it stays one here so a
    // drifted builder degrades to "no series", never to a `null` in the
    // transport.
    if (expr === null) return { status: "success", data: { resultType: "matrix", result: [] } };
    return otelQueryRange(expr, r);
  },
  { range: rangeRef, immediate: hasLabel.value },
);

/** What the composable reports, with `noLabel` overruling its four states. */
const reported = computed<QueryState | "noLabel">(() =>
  hasLabel.value ? query.state.value : "noLabel",
);

const rows = computed<SessionRow[]>(() => {
  if (reported.value !== "ok") return [];
  return sessionRowsOf(
    query.data.value ?? [],
    rangeRef.value.start,
    t("obs.sessions.unlabeled"),
    SESSION_LIST_LIMIT,
  );
});

/** How many sessions started in the window, before the table's cap. */
const total = computed<number>(() =>
  reported.value === "ok"
    ? startedCountOf(query.data.value ?? [], rangeRef.value.start)
    : 0,
);

/**
 * The state as drawn: an `ok` answer in which no session started inside the
 * window is the empty sentence, not a table with a header and no rows. The
 * counter exists for every session that ever ran, so an `ok` answer always
 * carries series - the empty case is "all of them began before this window".
 */
const state = computed<QueryState | "noLabel">(() =>
  reported.value === "ok" && rows.value.length === 0 ? "empty" : reported.value,
);

/** A session's start, in the reader's own zone («15:26»). */
function startedOf(row: SessionRow): string {
  return localClock(new Date(row.startedAt * 1000).toISOString());
}
</script>

<style scoped>
.otel-session-list__title {
  margin: 0;
}

/* An id is a long, unbroken token: it wraps instead of pushing the table past
   the panel's right edge at 390 px. */
.otel-session-list__id {
  word-break: break-all;
}

/* The global `thead th` sticks to the 64 px application bar, which is right for
   a long table that scrolls the page past its own head. This list is a handful
   of rows inside a panel: there the header detaches from its first row and
   parks over it (measured at 1440: the head sat 64 px below the table's top,
   covering the first session). A list this short has nothing to pin, so the
   head stays where it is written. */
.otel-session-list :deep(thead th) {
  position: static;
}

.session-row {
  color: var(--text);
  text-decoration-color: var(--line-2);
  border-radius: var(--r-xs);
}

@media (hover: hover) and (pointer: fine) {
  .session-row:hover {
    color: var(--accent);
  }
}
</style>
