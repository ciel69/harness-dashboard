<!--
  «Сейчас работают» (`agents-page` R2.1-R2.3, D-2): one line per journal session.

  The section draws `summary.presence.rows[]` and nothing else. It sorts nothing
  (the block's order is age, then agent, then id - R2.7), counts nothing, and
  never decides activity itself: `active` arrives from the block, where the one
  ten-minute rule lives (D-2). `liveness` is the journal's separate fact and is
  printed beside the label, never instead of it.

  Each line is the design's dotted reading: **agent · role · runtime · model ·
  project · spec/task**, with the age carried by the state words themselves. An
  active session prints «работает · 3 мин»; an idle one prints «простаивает
  11 мин», because a session older than the threshold must stay visible with its
  age - a vanished row reads as "the agent is gone" (R2.3). The age always goes
  through `num`, so `ageMinutes: null` prints the formatter's dash in the
  minutes' place («простаивает — мин»): the sentence keeps saying what the block
  said about activity, and only the number it does not have becomes a dash. A
  sentence that swapped the dash for a claim ("idle") would report a fact about
  the agent that nobody measured.

  Motion: none. This panel is a live list that re-renders on every `agents.
  presence` frame; animating a row that changes once a minute would make reading
  the board harder, which is why `design.md`'s "данные не анимируются" also
  covers the fade a naive list would add.
-->
<template>
  <section
    class="panel agents-presence"
    data-widget="agents-presence"
    :data-presence-state="state"
  >
    <header class="panel-head">
      <h2>{{ t("agents.presence.title") }}</h2>
      <span v-if="state === 'loaded' && threshold !== null" class="muted" data-presence-threshold>
        {{ t("agents.presence.threshold", { n: int(threshold) }) }}
      </span>
    </header>

    <template v-if="state === 'loaded'">
      <ul v-if="rows.length > 0" class="agents-presence__list" data-presence-rows>
        <li
          v-for="(row, index) in rows"
          :key="index"
          class="agents-presence__row"
          :data-active="row.active"
          :data-subagent="row.subagent"
        >
          <p class="agents-presence__head">
            <span class="agents-presence__state">{{ stateTextOf(row) }}</span>
            <span class="agents-presence__agent" data-presence-agent>{{ row.agent ?? DASH }}</span>
            <span v-if="row.subagent" class="agents-presence__flag" data-presence-subagent>
              {{ t("agents.presence.subagent", { parent: row.parentSessionId ?? DASH }) }}
            </span>
          </p>
          <p class="agents-presence__meta">
            <template v-for="(segment, at) in metaSegmentsOf(row)" :key="segment.key">
              <span
                v-if="at > 0"
                class="agents-presence__sep"
                aria-hidden="true"
                >·</span
              ><span
                class="agents-presence__segment"
                :class="{ 'agents-presence__repo': segment.key === 'repo' }"
                >{{ segment.text }}</span
              >
            </template>
          </p>
          <p v-if="row.liveness !== null" class="agents-presence__liveness dim" data-presence-liveness>
            {{ t("agents.presence.liveness", { value: row.liveness }) }}
          </p>
        </li>
      </ul>
      <p v-else class="empty-cell" data-presence-empty>{{ t("agents.presence.empty") }}</p>
    </template>

    <EmptyState v-else-if="state === 'loading'" kind="loading" for="agents.presence">
      <template #body>{{ t("agents.presence.loading") }}</template>
    </EmptyState>

    <template v-else>
      <EmptyState kind="unavailable" for="agents.presence">
        <template #body>{{ t("agents.presence.unavailable") }}</template>
      </EmptyState>
      <BlockError v-if="errorCode !== null" :code="errorCode">
        {{ t("agents.presence.blockError", { code: errorCode }) }}
      </BlockError>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { registerMessages, t } from "@/shared/i18n";
import { DASH, int, num } from "@/shared/lib";
import { BlockError, EmptyState, type BlockPhase } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { presenceViewOf, workLabelOf, type PresenceRowView } from "./model/presence";

registerMessages("en", en);
registerMessages("ru", ru);

export interface AgentsPresenceProps {
  /** `summary.presence` as the block sent it; absent until the block arrives. */
  presence?: unknown;
  /** The block's phase, from `blockState(store.has, store.blockError)`. */
  state?: BlockPhase;
  /** The error frame's code, when the block answered with one. */
  errorCode?: string | null;
}

const props = withDefaults(defineProps<AgentsPresenceProps>(), {
  presence: undefined,
  state: "loaded",
  errorCode: null,
});

const view = computed(() => presenceViewOf(props.presence));
const rows = computed<PresenceRowView[]>(() => view.value.rows);
const threshold = computed<number | null>(() => view.value.thresholdMinutes);

/**
 * The state words: the only place a threshold reaches the page.
 *
 * Both branches print the age through `num`, whose dash is what an unknown age
 * gets - no branch may replace the number with a sentence, because that
 * sentence would claim something the block never measured (R2.1, R6.2).
 */
function stateTextOf(row: PresenceRowView): string {
  const age = num(row.ageMinutes, 0);
  return row.active
    ? t("agents.presence.working", { n: age })
    : t("agents.presence.idle", { n: age });
}

/** The dotted meta line, one segment per fact, in the design's order. */
function metaSegmentsOf(row: PresenceRowView): Array<{ key: string; text: string }> {
  return [
    { key: "role", text: row.role ?? DASH },
    { key: "runtime", text: row.runtime ?? DASH },
    { key: "models", text: row.models.length > 0 ? row.models.join(", ") : DASH },
    { key: "repo", text: row.repo === "" ? DASH : row.repo },
    { key: "work", text: workLabelOf(row) ?? DASH },
  ];
}
</script>

<style scoped>
.agents-presence__list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.agents-presence__row {
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--line-soft);
}

.agents-presence__row:first-child {
  padding-top: 0;
}

.agents-presence__row:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.agents-presence__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  margin: 0 0 var(--space-1);
}

/* The state word carries the meaning; the colour only repeats it. "Working" is
 * the agreement green of the status scale, and it is never the only channel. */
.agents-presence__state {
  font-size: var(--type-micro-size);
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--dim);
  font-variant-numeric: tabular-nums;
}

.agents-presence__row[data-active="true"] .agents-presence__state {
  color: var(--pos);
}

.agents-presence__agent {
  font-weight: 600;
  color: var(--text);
}

.agents-presence__flag {
  padding: 0 var(--space-2);
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  color: var(--muted);
  font-size: var(--type-micro-size);
  font-family: var(--mono);
  overflow-wrap: anywhere;
}

.agents-presence__meta {
  margin: 0;
  color: var(--dim);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

.agents-presence__sep {
  margin: 0 var(--space-1);
  color: var(--line-2);
}

/* The project is the grouping a reader scans for, so it is the one segment
 * that is not dim; `(catalog)` reads as a project name, as the block sends it. */
.agents-presence__repo {
  color: var(--muted);
}

.agents-presence__liveness {
  margin: var(--space-1) 0 0;
  font-size: var(--type-micro-size);
  font-family: var(--mono);
}
</style>
