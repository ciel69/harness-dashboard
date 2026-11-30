<!--
  «Карта проектов» (`agents-page` R5.1-R5.2): `summary.presence.matrix[]` as an
  agent x project grid.

  The block already counts: a cell carries `sessions` and the number the ten
  minute rule called `live`. This section pivots those cells and prints them -
  it does not add a column, join a pair or derive a count, because the matrix
  and the session list are one reading of one table (R5.3 is owned by the block,
  and this file only arranges it).

  A cell is read as «сессий · живых»: the count, and - only when `live > 0` -
  the live part marked with a dot **and** its own number, so the mark is not a
  colour alone. The caption above the grid says exactly what a cell holds. A
  repo the block names `(catalog)` is a column like any other; it is printed as
  it arrived (R5.1).

  Motion: none. The grid is redrawn from the same block the list is, and a
  figure that moves on every frame cannot be compared with the row above it.
-->
<template>
  <section
    class="panel agents-projects"
    data-widget="agents-projects"
    :data-projects-state="state"
  >
    <header class="panel-head">
      <h2>{{ t("agents.projects.title") }}</h2>
      <span v-if="state === 'loaded' && view.rows.length > 0" class="muted" data-projects-hint>
        {{ t("agents.projects.hint") }}
      </span>
    </header>

    <template v-if="state === 'loaded'">
      <div
        v-if="view.rows.length > 0"
        class="table-wrap agents-projects__viewport"
        data-projects-scroll
        tabindex="0"
        role="group"
        :aria-label="t('agents.projects.scrollLabel')"
      >
        <table class="agents-projects__table" :aria-label="t('agents.projects.title')">
          <thead>
            <tr>
              <th scope="col">{{ t("agents.projects.colAgent") }}</th>
              <th v-for="repo in view.repos" :key="repo" scope="col" class="num" :data-repo="repo">
                {{ repo === "" ? DASH : repo }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in view.rows" :key="index" :data-agent="row.agent ?? ''">
              <th scope="row" class="agents-projects__agent">{{ row.agent ?? DASH }}</th>
              <td
                v-for="(cell, at) in row.cells"
                :key="at"
                class="num"
                :class="{ dim: cell === null }"
                :data-live="cell !== null && (cell.live ?? 0) > 0 ? 'true' : 'false'"
              >
                <span v-if="cell !== null" class="agents-projects__sessions">{{ int(cell.sessions) }}</span>
                <span
                  v-if="cell !== null && (cell.live ?? 0) > 0"
                  class="agents-projects__live"
                  :title="t('agents.projects.liveTitle', { n: int(cell.live) })"
                  :aria-label="t('agents.projects.liveTitle', { n: int(cell.live) })"
                >
                  <span class="agents-projects__dot" aria-hidden="true" />
                  <span class="agents-projects__live-count">{{ int(cell.live) }}</span>
                </span>
                <span v-else-if="cell === null" class="agents-projects__none">{{ DASH }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-cell" data-projects-empty>{{ t("agents.projects.empty") }}</p>
      <p v-if="view.rows.length > 0" class="caption agents-projects__scroll-hint">
        {{ t("agents.projects.scrollHint") }}
      </p>
      <BlockError v-if="errorCode !== null" :code="errorCode">
        {{ t("agents.projects.blockError", { code: errorCode }) }}
      </BlockError>
    </template>

    <EmptyState v-else-if="state === 'loading'" kind="loading" for="agents.presence">
      <template #body>{{ t("agents.projects.loading") }}</template>
    </EmptyState>

    <template v-else>
      <EmptyState kind="unavailable" for="agents.presence">
        <template #body>{{ t("agents.projects.unavailable") }}</template>
      </EmptyState>
      <BlockError v-if="errorCode !== null" :code="errorCode">
        {{ t("agents.projects.blockError", { code: errorCode }) }}
      </BlockError>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { registerMessages, t } from "@/shared/i18n";
import { DASH, int } from "@/shared/lib";
import { BlockError, EmptyState, type BlockPhase } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { matrixViewOf } from "./model/matrix";

registerMessages("en", en);
registerMessages("ru", ru);

export interface AgentsProjectsProps {
  /** `summary.presence.matrix` as the block sent it (the presence block owns it). */
  matrix?: unknown;
  /** The presence block's phase: the matrix rides on that block. */
  state?: BlockPhase;
  /** The error frame's code, when the presence block answered with one. */
  errorCode?: string | null;
}

const props = withDefaults(defineProps<AgentsProjectsProps>(), {
  matrix: undefined,
  state: "loaded",
  errorCode: null,
});

const view = computed(() => matrixViewOf(props.matrix));
</script>

<style scoped>
/* The matrix is the other long block, so it gets the same treatment as the
 * productivity table (owner order 2026-11-30): its own ~60 vh box, a header row
 * that stays put and a first column that stays put, because both the agent and
 * the project have to be readable at any scroll position. */
.agents-projects__viewport {
  max-height: 60vh;
  overflow: auto;
}

/* A project name is a header cell that must not be squeezed to an ellipsis:
 * the grid scrolls inside its wrapper instead. The head is pinned to the
 * wrapper's own top edge (`0`, not `--top-bar-h`): the wrapper is the
 * scrollport, and the application bar's offset would park the head over the
 * first row (the defect `otel-session-list` documents). */
.agents-projects__table {
  min-width: 420px;
}

.agents-projects__table thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  white-space: normal;
}

.agents-projects__agent {
  /* The row's name is the one column that must not scroll away sideways. It is
   * sticky, so its fill has to be opaque - the panel's own fill, with the zebra
   * and hover washes layered on top of it below. */
  position: sticky;
  left: 0;
  z-index: 1;
  background-color: var(--panel);
  background-image: var(--panel-gradient);
  box-shadow: inset -1px 0 0 var(--line-soft);
  color: var(--text);
  font-weight: 600;
  text-transform: none;
  letter-spacing: 0;
  font-size: 12.5px;
  white-space: nowrap;
  /* A body `th` is centred by the browser while `thead th` is styled globally;
   * a row header stays left, on the first line, and carries the same washes as
   * its row's cells so the first column is not a hole in the zebra. */
  text-align: left;
  vertical-align: top;
}

/* The head's first cell is sticky on both axes, so it has to sit above the
 * other headers and above the body's pinned column. Its own bottom hairline is
 * the header's, so the rule keeps it and adds the column's right edge. */
.agents-projects__viewport thead th:first-child {
  left: 0;
  z-index: 3;
  box-shadow:
    inset -1px 0 0 var(--line-soft),
    0 1px 0 var(--line);
}

tbody tr:nth-child(even) .agents-projects__agent {
  background-image:
    linear-gradient(rgba(255, 255, 255, 0.017), rgba(255, 255, 255, 0.017)),
    var(--panel-gradient);
}

@media (hover: hover) and (pointer: fine) {
  tbody tr:hover .agents-projects__agent {
    background-image:
      linear-gradient(rgba(255, 255, 255, 0.035), rgba(255, 255, 255, 0.035)),
      var(--panel-gradient);
  }
}

.agents-projects__sessions {
  color: var(--text);
}

/* The live part of a cell: a dot and a count, so the mark is read without
 * relying on its colour. It sits after the total, separated by a gap. */
.agents-projects__live {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-left: var(--space-2);
  color: var(--pos);
}

.agents-projects__dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--pos);
}

.agents-projects__live-count {
  font-size: var(--type-micro-size);
}

.agents-projects__none {
  /* A missing pair is still text: `--dim`, not the hairline grey, so the dash
   * keeps a readable contrast on the panel. */
  color: var(--dim);
}

/* The matrix scrolls sideways on a narrow screen; the sentence says so, and it
 * is only printed where the wrapper can actually scroll. */
.agents-projects__scroll-hint {
  display: none;
  margin-top: var(--space-2);
}

@media (max-width: 1079px) {
  .agents-projects__scroll-hint {
    display: block;
  }
}
</style>
