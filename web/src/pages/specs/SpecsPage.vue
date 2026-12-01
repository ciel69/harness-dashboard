<!--
  «Спеки» - the page of what is being built right now (owner order, 01.12.2026).

  One subject, one surface: the active specs of every project, each with a bar of
  its own tasks. The ledger («Задачи») is a table and stays one; it carries a
  single link here and none of this content, so neither page has to be read
  through the other.

  The page owns the frame - title, count and the way back to the ledger - and the
  board itself is `widgets/specs-in-flight`, which answers "which project, which
  spec, how far, who, what is stuck" one project at a time. A project with
  nothing in flight draws no heading; a page with nothing in flight says so in
  one sentence instead of an empty frame.

  Three states, in the order they arrive: the block is still coming (the page
  says which block and draws no zero), the block failed (its code, beside the
  same sentence), and the block arrived (the board, or the one-line empty state).
-->
<template>
  <section class="panel specs-panel" data-specs-page>
    <div class="panel-head">
      <h2>{{ t("specs.title") }}</h2>
      <div class="head-right">
        <span class="muted num specs-count" data-specs-count :title="countTitle">{{ count }}</span>
        <RouterLink class="btn specs-back" to="/tasks">{{ t("specs.toTasks") }}</RouterLink>
      </div>
    </div>

    <!-- The block arrived: the board, with one sentence where it would be empty.
         The board is still mounted when nothing is in flight, so the day's
         closures (history) stay behind their own toggle. -->
    <template v-if="hasBoard">
      <p v-if="board.empty" class="specs-empty" data-specs-empty>{{ t("specs.empty") }}</p>
      <SpecsInFlight />
    </template>

    <!-- Before the block arrives there is no board at all: a section that says
         which block it is waiting for, and the failure code when there is one. -->
    <template v-else>
      <EmptyState
        :kind="blockPhase === 'failed' ? 'unavailable' : 'loading'"
        for="specs.in-flight"
        data-specs-loading
      >
        <template #title>{{ t("specs.blockMissing") }}</template>
      </EmptyState>
      <BlockError v-if="blockErrorCode !== null" :code="blockErrorCode">{{
        t("specs.blockError", { code: blockErrorCode })
      }}</BlockError>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { DASH } from "@/shared/lib";
import { BlockError, EmptyState, blockState } from "@/shared/ui/empty";
import { SpecsInFlight, boardOf, specsInFlightOf } from "@/widgets/specs-in-flight";

/* The block this page draws from, named once: the store is asked about it, the
   empty state is keyed to it, and the route declares exactly this id. */
const SPECS_BLOCK = "specs.in-flight";

const store = useAppState();

/** A board exists: the count is a measurement from here on, never before. */
const hasBoard = computed(() => store.has([SPECS_BLOCK]));

/** The board through the widget's own model: one parse, one set of sentences. */
const board = computed(() => boardOf(specsInFlightOf(store.data)));

/* The block's three states, from the two store readings: waiting, failed with a
   code, or loaded. */
const blockStatus = computed(() => blockState(hasBoard.value, store.blockError(SPECS_BLOCK)));
const blockPhase = computed(() => blockStatus.value.phase);
const blockErrorCode = computed(() => blockStatus.value.error?.code ?? null);

/* A count over an unknown block is not a zero (requirement 17.1): the dash is
   what "nothing measured yet" prints. */
const count = computed(() => (hasBoard.value ? board.value.count : DASH));

/** The figure's tooltip: what it counts, once it counts anything. */
const countTitle = computed(() => (hasBoard.value ? t("specs.countTitle") : ""));
</script>

<style scoped>
/* The page is one panel: the board's rows are its own body, so the panel's
   16 px padding is the only frame they need. */
.specs-panel {
  min-width: 0;
}

/* The head keeps the page's title on the left and the figures on the right, one
   line, at any width the page renders. */
.head-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}

.specs-count {
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  white-space: nowrap;
}

/* The one way back to the ledger: a quiet button, never a second tab strip. */
.specs-back {
  height: 26px;
  font-size: var(--type-micro-size);
  text-decoration: none;
}

/* Nothing in flight is a sentence where the rows would be, not an empty frame:
   a frame with nothing in it reads as "loading". */
.specs-empty {
  margin: 0 0 var(--space-3);
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

/* A phone: the head's row keeps its line, and the count gives way first. */
@media (max-width: 639px) {
  .specs-count {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }
}
</style>
