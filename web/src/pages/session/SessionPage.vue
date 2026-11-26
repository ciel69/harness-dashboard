<!--
  The «Сессия» page (frontend-vue task 18, R10.4, R11.1): the route the old
  drill-down bookmark opens, carrying the two links that screen became.

  The transcript-era `#session/<id>` drew spans by hand from a store the
  release drops; the stack holds the same spans, so the page is a way in: the
  token dashboard with the session bound, and one Explore query over Tempo
  whose TraceQL is the session's own id. Both links are built by
  `entities/grafana-link` - this page owns the routing and the ladder of
  states, never the URL grammar.

  The ladder, top to bottom:

    * no id (the tab's own address) - nothing is bound, and the page says so
      instead of drawing links that would open an unfiltered dashboard;
    * an id but no address (`grafanaBase === null`) - the sentence «Grafana
      недоступна», never a made-up base, and the id stays on screen so the
      page still tells the reader what it was opened for;
    * both - the two links.
-->

<template>
  <section class="panel session-page" data-block="session">
    <header class="panel-head">
      <h2>{{ t("session.title") }}</h2>
    </header>

    <p v-if="sessionId === undefined" class="hint">{{ t("session.none") }}</p>

    <template v-else>
      <p class="caption">{{ t("session.bound", { id: sessionId }) }}</p>

      <p v-if="grafanaBase === null" class="banner banner-warn">{{ t("session.grafanaUnavailable") }}</p>

      <ul v-else class="link-rows">
        <li>
          <div class="link-label">{{ t("session.links.tokens") }}</div>
          <div class="hint">{{ t("session.links.tokensNote") }}</div>
          <a class="mono" :href="tokensHref" target="_blank" rel="noopener">{{ tokensHref }}</a>
        </li>
        <li>
          <div class="link-label">{{ t("session.links.trace") }}</div>
          <div class="hint">{{ t("session.links.traceNote") }}</div>
          <a class="mono" :href="traceHref" target="_blank" rel="noopener">{{ traceQuery }}</a>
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

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

// The routed session id. The router decodes an encoded segment exactly as it
// decodes a task key, so an id a bookmark percent-encoded survives the trip;
// on the tab's own address there is no id to read, and `undefined` is that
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

// The trace link's text is the query, not the URL: a TraceQL predicate is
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
/* The same destination row the Agents page carries; the link's text is the
   meaningful part of where it goes - the dashboard's address for the tokens
   link, the query itself for the trace link. */
.link-rows {
  list-style: none;
  margin: 12px 0 0;
  padding: 0;
  display: grid;
  gap: 12px;
}

.link-label {
  color: var(--text);
  font-weight: 600;
}

.link-rows a {
  display: inline-block;
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--blue);
  text-decoration: none;
  border-bottom: 1px solid rgba(77, 179, 255, 0.35);
  transition: border-color var(--dur-fast) var(--ease-out);
  word-break: break-all;
}
@media (hover: hover) and (pointer: fine) {
  .link-rows a:hover {
    border-bottom-color: var(--accent);
  }
}
.link-rows a:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
</style>
