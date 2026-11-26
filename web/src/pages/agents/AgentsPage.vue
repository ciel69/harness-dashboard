<!--
  The «Агенты» page (frontend-vue task 18, R9.7, R10.1-10.3, R11.1, R11.3):
  the sessions view, the way into Grafana, and the honest list of what this
  release dropped.

  The page this replaces drew three screens of its own from the transcript
  board - the KPI table by rubric, the agent-by-project matrix, the provider
  log classification. The stack carries the same numbers beside the spans
  that produced them, so the page is a way in, not a copy: the «Сессии» view
  (the merged widget, which owns its own panel, states and query), the one
  dashboard the stack provisions, and a banner that names each dropped thing
  and where it went - a silent removal would read as a bug, and the
  requirement says the loss must be explicit.

  Nothing here reads the board: the dropped blocks are gone, and the numbers
  that replaced them are asked of the OTel proxy and Grafana directly. A
  payload without the old blocks is therefore not an edge case but the only
  shape this page has ever known.
-->

<template>
  <div class="agents-page">
    <OtelSessions :range="range" />

    <section class="panel" data-block="grafana">
      <header class="panel-head">
        <h2>{{ t("agents.links.title") }}</h2>
      </header>
      <p v-if="grafanaBase === null" class="banner banner-warn">{{ t("agents.grafanaUnavailable") }}</p>
      <template v-else>
        <ul class="link-rows">
          <li>
            <div class="link-label">{{ t("agents.links.tokens") }}</div>
            <div class="hint">{{ t("agents.links.tokensNote") }}</div>
            <a class="mono" :href="tokensHref" target="_blank" rel="noopener">{{ tokensHref }}</a>
          </li>
        </ul>
        <p class="caption">{{ t("agents.links.note") }}</p>
      </template>
    </section>

    <section class="panel" data-block="retired">
      <header class="panel-head">
        <h2>{{ t("agents.retired.title") }}</h2>
      </header>
      <p class="caption">{{ t("agents.retired.caption") }}</p>
      <ul class="retired-list">
        <li>{{ t("agents.retired.kpi") }}</li>
        <li>{{ t("agents.retired.matrix") }}</li>
        <li>{{ t("agents.retired.logs") }}</li>
      </ul>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onScopeDispose, ref } from "vue";

import { tokensDashboardUrl, useGrafanaBase } from "@/entities/grafana-link";
import type { Range } from "@/shared/api";
import { usePolling } from "@/shared/lib";
import { registerMessages, t } from "@/shared/i18n";
import { OtelSessions } from "@/widgets/otel-sessions";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

// The window the sessions view asks about: the design's default period (6 h),
// ending at the clock, at the design's step. The widget would fall back to its
// own static default without one - and a window that never rolls freezes the
// view's right edge at the moment the page mounted, so a tab left open would
// watch numbers that stopped moving. The roll timer is the shared,
// visibility-aware one: a hidden tab rolls nothing (the widget's own poll
// pauses by the same rule), and coming back ticks at once, so the first thing
// a returning reader sees is a fresh window.
const WINDOW_SEC = 6 * 60 * 60;
const STEP_SEC = Math.max(15, Math.ceil(WINDOW_SEC / 240));
const ROLL_MS = 30_000;

function windowEndingAt(nowSec: number): Range {
  return { start: nowSec - WINDOW_SEC, end: nowSec, step: STEP_SEC };
}

const range = ref<Range>(windowEndingAt(Math.floor(Date.now() / 1000)));

const roll = usePolling(() => {
  range.value = windowEndingAt(Math.floor(Date.now() / 1000));
}, ROLL_MS);
roll.start();
onScopeDispose(() => roll.stop());

// The dashboard's address, asked of the server once (the entity shares the
// answer with every later caller). `null` is a sentence, not an error: the
// block says Grafana is unreachable, and the view above carries the page.
const grafanaBase = useGrafanaBase();

const tokensHref = computed(() =>
  grafanaBase.value === null ? undefined : tokensDashboardUrl(grafanaBase.value),
);
</script>

<style scoped>
/* One destination row: what it is, what it holds, where it goes. The link's
   text is the address itself - the reader should see which Grafana they are
   being sent to before they click. */
.link-rows {
  list-style: none;
  margin: 0;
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

/* The dropped screens, as a quiet list: each line names the thing and where it
   went. The marker is the same small geometric tick the app's chips and
   version badges use - present, but never louder than the sentence. */
.retired-list {
  list-style: none;
  margin: 10px 0 0;
  padding: 0;
  display: grid;
  gap: 6px;
  color: var(--muted);
  font-size: 12.5px;
}
.retired-list li {
  position: relative;
  padding-left: 14px;
}
.retired-list li::before {
  content: "";
  position: absolute;
  left: 0;
  top: 0.55em;
  width: 6px;
  height: 6px;
  border-radius: 2px;
  background: var(--dim);
  transform: rotate(45deg);
}
</style>
