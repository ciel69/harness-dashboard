<!--
  The «Сессия» page (frontend-vue task 18, R10.4, R11.1; redesign-observability
  R12.2, R12.3): the route the old drill-down bookmark opens, and the
  destination the session list in «Наблюдаемость» now points at.

  The transcript-era `#session/<id>` drew spans by hand from a store the
  release drops; the stack holds the same spans, so the page is a way in: the
  token dashboard with the session bound, and one Explore query over Tempo
  whose TraceQL is the session's own id. Both links are built by
  `entities/grafana-link` - this page owns the routing and the ladder of
  states, never the URL grammar.

  The ladder, top to bottom:

    * no id (the route addressed without one, or a bookmark that lost its
      segment) - a doorway, not a dead end: one sentence saying where sessions
      are picked, and a button that goes to the list. The syntax `#/session/<id>`
      is *not* printed here any more - it was an instruction to the URL bar, not
      to the reader (W-28);
    * an id but no address (`grafanaBase === null`) - the shared sentence
      «Grafana недоступна» (the same key the observability page prints, not a
      second wording of the same fact), never a made-up base, and the id stays
      on screen so the page still tells the reader what it was opened for;
    * both - the two cards, one shape with the observability page's doors. The
      address is the `href`; the TraceQL predicate is the trace card's `title`,
      where a reader can still see the id bound into it before clicking.
-->

<template>
  <section class="panel session-page" data-block="session">
    <header class="panel-head">
      <h2>{{ t("session.title") }}</h2>
    </header>

    <EmptyState v-if="sessionId === undefined" kind="empty" for="session">
      <template #body>{{ t("session.pick") }}</template>
      <template #action>
        <a class="btn" href="#/observability">{{ t("obs.tab") }}</a>
      </template>
    </EmptyState>

    <template v-else>
      <p class="caption">{{ t("session.bound", { id: sessionId }) }}</p>

      <p v-if="grafanaBase === null" class="banner banner-warn" data-grafana-down>
        {{ t("obs.grafana.down") }}
      </p>

      <ul v-else class="grafana-cards session-page__links">
        <li class="grafana-card grafana-card--link">
          <a :href="tokensHref" target="_blank" rel="noopener">
            <span class="grafana-card__title">{{ t("session.links.tokens") }}</span>
            <span class="grafana-card__note">{{ t("session.links.tokensNote") }}</span>
          </a>
        </li>
        <li class="grafana-card grafana-card--link">
          <a :href="traceHref" :title="traceQuery" target="_blank" rel="noopener">
            <span class="grafana-card__title">{{ t("session.links.trace") }}</span>
            <span class="grafana-card__note">{{ t("session.links.traceNote") }}</span>
          </a>
        </li>
      </ul>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useRoute } from "vue-router";

import { exploreUrl, tokensDashboardUrl, traceQlBySession, useGrafanaBase } from "@/entities/grafana-link";
import { registerMessages, t } from "@/shared/i18n";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

// The routed session id. The router decodes an encoded segment exactly as it
// decodes a task key, so an id a bookmark percent-encoded survives the trip;
// on the route's own address there is no id to read, and `undefined` is that
// state, not an error to handle.
const route = useRoute();

const sessionId = computed(() => {
  const value = route.params.id;
  return typeof value === "string" && value !== "" ? value : undefined;
});

// The dashboard's address, asked of the server once and shared by every
// caller; `null` hides both links and shows the sentence (the entity's own
// rule: a missing address is a sentence, never an invented one).
const grafanaBase = useGrafanaBase();

const tokensHref = computed(() =>
  grafanaBase.value === null || sessionId.value === undefined
    ? undefined
    : tokensDashboardUrl(grafanaBase.value, sessionId.value),
);

// The trace link's title is the query, not the URL: a TraceQL predicate is
// readable, and the reader can see the id bound into it before clicking -
// the encoded pane behind it is machinery, not information.
const traceQuery = computed(() =>
  sessionId.value === undefined ? undefined : traceQlBySession(sessionId.value),
);

const traceHref = computed(() =>
  grafanaBase.value === null || traceQuery.value === undefined
    ? undefined
    : exploreUrl(grafanaBase.value, { datasource: "tempo", expr: traceQuery.value }),
);
</script>

<style scoped>
/* Two doors under one sentence: the cards carry their own frame, so this file
   owns the gap between the bound-session line and them and nothing else. */
.session-page__links {
  margin-top: var(--space-3);
}
</style>
