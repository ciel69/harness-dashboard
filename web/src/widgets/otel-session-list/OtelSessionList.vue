<!--
  «Список сессий» (redesign-observability R12.5, closes W-28): the door the
  «Сессия» page never had.

  Before this widget the sessions stack could draw how many runs happened and
  by which runtime, and nothing on any page led to `#/session/<id>`: `rg '#/session'`
  found only `legacy-hash.ts`. The list is that door. One series per
  `session_id` (`sum by (session_id)`, `entities/otel`), one row each, and every
  row with an id is an ordinary `<a href="#/session/<id>">` - an ordinary link,
  not a `RouterLink`, because the page lives on hash history and the row must
  survive being rendered without a router at all (its own test mounts it bare).

  Five states, and they are not interchangeable:

    * `loading`       nothing has answered yet; the client has no timeout and
                      this widget does not invent one;
    * `ok`            a table of rows;
    * `empty`         the stack answered and has no session in this window -
                      the sentence names the window instead of printing a zero:
                      an empty `result`, or a list of sessions whose every
                      `increase()` in the window is zero (measured 2026-11-29:
                      67 sessions, 67 zeros);
    * `unavailable`   the stack could not answer (502/504, no network, an error
                      body) - never "no sessions", which would be a lie;
    * `noLabel`       the catalogue has no `session_id` on the session counter,
                      so no query can be built at all. No request is sent.

  A row whose `session_id` is an empty string is *not* a door: `#/session/` is
  not a route, and a link to nowhere reads as a broken row. Such rows collapse
  into one «без метки» line and stay text.

  The list is capped at `SESSION_LIST_LIMIT` rows, ordered by events (the sum of
  `increase` over the window) and then by id, so two runs of the same window
  print the same table. The cap is a design decision from O-1, not a promise
  about the data: the row count of a further window is what tells the reader
  more sessions exist.
-->

<template>
  <section
    class="panel otel-session-list"
    data-widget="otel-session-list"
    :data-session-state="shown"
  >
    <header class="panel-head">
      <h2 class="otel-session-list__title">{{ t("obs.sessions.listTitle") }}</h2>
    </header>

    <div v-if="shown === 'ok'" class="table-wrap">
      <table :aria-label="t('obs.sessions.listTitle')">
        <thead>
          <tr>
            <th scope="col">{{ t("obs.sessions.colId") }}</th>
            <th scope="col" class="num">{{ t("obs.sessions.colCount") }}</th>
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
            <td class="num">{{ int(row.count) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <EmptyState v-else-if="shown === 'loading'" kind="loading" for="otel-session-list">
      <template #body>{{ t("obs.sessions.loading") }}</template>
    </EmptyState>

    <EmptyState
      v-else-if="shown === 'noLabel'"
      kind="unavailable"
      for="otel-session-list"
      data-session-nolabel
    >
      <template #body>{{ t("obs.sessions.noLabel") }}</template>
    </EmptyState>

    <EmptyState v-else-if="shown === 'empty'" kind="empty" for="otel-session-list">
      <template #body>{{ t("obs.sessions.emptyWindow", { window: windowLabel }) }}</template>
    </EmptyState>

    <EmptyState v-else kind="unavailable" for="otel-session-list">
      <template #body>{{ t("obs.sessions.unavailable") }}</template>
    </EmptyState>
  </section>
</template>

<script lang="ts">
import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";

/** The most rows one window may print (O-1, `design.md` "«Список сессий»"). */
export const SESSION_LIST_LIMIT = 50;

/** One printed line of the list. */
export interface SessionRow {
  /** A stable key for `v-for`: the id, or `"unlabeled"` for the id-less line. */
  key: string;
  /** The raw id; the empty string for the line without a label. */
  id: string;
  /** What the cell prints: the id, or the «без метки» sentence. */
  label: string;
  /** Events summed over the window. */
  count: number;
  /** The door, or `null` when an empty id must not become one. */
  href: string | null;
}

export interface OtelSessionListProps {
  /** The window the page shares; a change re-asks. */
  range: Range | Ref<Range>;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
  /** The window's own name (`1 ч`, `6 ч`…), for the empty sentence. */
  windowLabel: string;
}

/**
 * Rows from a matrix answer: one per `session_id`, events summed over the
 * window, ordered by that sum and then by id, capped at the limit.
 *
 * A series that summed to zero over the window is **not** a row. `increase()`
 * answers a row of zeros for a session that moved nothing, and printing fifty
 * of those with `0` in the events column is the table spelling a measurement
 * that does not exist (measured 2026-11-29: 67 sessions, every one of them
 * zero). The window's sentence is the honest reading, and it is what an empty
 * list renders.
 *
 * Everything whose label is missing or empty collapses into one line that is
 * not a link: `#/session/` has no session behind it.
 */
export function sessionRowsOf(
  series: readonly { metric?: Record<string, string>; values?: Array<[number, string]> }[],
  unlabeledText: string,
): SessionRow[] {
  const totals = new Map<string, number>();
  for (const item of series) {
    const id = (item.metric?.session_id ?? "").trim();
    let sum = 0;
    let measured = false;
    for (const [, raw] of item.values ?? []) {
      const value = Number(raw);
      if (!Number.isFinite(value)) continue;
      measured = true;
      sum += value;
    }
    // A series without one finite point is not a row: printing 0 would claim a
    // session that moved nothing, which is not what "no points" means. A series
    // that summed to zero is the same claim with points in it.
    if (!measured || sum === 0) continue;
    totals.set(id, (totals.get(id) ?? 0) + sum);
  }

  return [...totals.entries()]
    .map(([id, count]) => ({
      key: id === "" ? "unlabeled" : id,
      id,
      label: id === "" ? unlabeledText : id,
      count,
      href: id === "" ? null : `#/session/${encodeURIComponent(id)}`,
    }))
    .sort((left, right) => {
      if (right.count !== left.count) return right.count - left.count;
      return left.id.localeCompare(right.id);
    })
    .slice(0, SESSION_LIST_LIMIT);
}
</script>

<script setup lang="ts">
import { computed, unref } from "vue";
import type { Ref } from "vue";
import { seriesMap, sessionListQuery } from "@/entities/otel";
import { otelQueryRange, type OtelQueryResult } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { int, useRangeQuery, type QueryState } from "@/shared/lib";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

const props = withDefaults(defineProps<OtelSessionListProps>(), {
  catalog: undefined,
});

const rangeRef: Ref<Range> = computed(() => unref(props.range));
const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

/** Whether the catalogue can answer the list at all (`session_id` measured). */
const hasLabel = computed<boolean>(() => sessionListQuery(activeCatalog.value, 0) !== null);

const query = useRangeQuery(
  async (r: Range): Promise<OtelQueryResult> => {
    const expr = sessionListQuery(activeCatalog.value, r.step);
    // The guard is the same predicate as `hasLabel`; it stays one here so a
    // drifted builder degrades to "no series", never to a `null` in the
    // transport.
    if (expr === null) return { status: "success", data: { resultType: "matrix", result: [] } };
    return otelQueryRange(expr, r);
  },
  { range: rangeRef, immediate: hasLabel.value },
);

/** The five states: `noLabel` overrules the four `useRangeQuery` can report. */
const state = computed<QueryState | "noLabel">(() =>
  hasLabel.value ? query.state.value : "noLabel",
);

const rows = computed<SessionRow[]>(() =>
  state.value === "ok" ? sessionRowsOf(query.data.value ?? [], t("obs.sessions.unlabeled")) : [],
);

/**
 * The state as drawn: an `ok` answer in which no session moved anything is the
 * empty sentence, not a table of zeros.
 */
const shown = computed<QueryState | "noLabel">(() =>
  state.value === "ok" && rows.value.length === 0 ? "empty" : state.value,
);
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
