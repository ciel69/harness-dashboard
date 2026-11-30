<!--
  The «Агенты» page (`agents-page` R1-R6): four sections, two blocks, no
  arithmetic of its own.

  The order is the design's and fixed:

    1. «Сейчас работают»    - `agents.presence` → `summary.presence.rows[]`;
    2. «Продуктивность»     - `agents.summary`  → `summary.agents.roles[]`;
    3. «Профили и модели»   - the same roles, the declared model beside the one
                              last used, the profile paths and skills;
    4. «Карта проектов»     - `agents.presence` → `summary.presence.matrix[]`.

  Two blocks, two subscriptions: the page declares them in `index.ts`, the shell
  subscribes them on `/api/live`, and here every read is gated by
  `board.has([id])` - the presence-gating rule of the board (Requirement 5.9 of
  `live-dashboard`). A block that has not arrived leaves its section in the
  loading state; a block that failed leaves it in `unavailable` with the code
  beside it, and the other block's sections keep drawing - `summary.presence`
  answering while `summary.agents` does not is a state the page must render,
  not a reason to blank the screen.

  "Has not answered" and "answered with a failure" are two different silences,
  and the quiet state below is only the first: a failure frame is an answer, so
  both blocks failing must draw their sections in the failed state rather than
  leave the page waiting on a socket that has already spoken.

  Nothing is fetched and no timer is started here: the socket is the only
  source, `meta.shell` is the shell's own subscription, and `blocks` in
  `index.ts` is the whole declaration of what this route wants.

  The page owns the section composition only; each section owns its sentences,
  its empty state and its number handling (`widgets/agents-presence`,
  `widgets/agents-productivity`, `widgets/agents-projects`).

  Motion: the shell's one page entrance (`.view[data-enter]`, 200 ms ease-out).
  The page adds none - the panels below are data a reader came for, and a list
  that fades in on every `agents.presence` frame would fight the reading of the
  one row that changed.
-->
<template>
  <div v-if="pending" class="empty-state" data-agents-pending>
    <p>{{ t("agents.page.pending") }}</p>
  </div>

  <div v-else class="agents-page" data-agents-page>
    <AgentsPresence
      :presence="presenceRaw"
      :state="presenceStatus.phase"
      :error-code="presenceStatus.error?.code ?? null"
    />
    <AgentsProductivity
      :agents="agentsRaw"
      :state="agentsStatus.phase"
      :error-code="agentsStatus.error?.code ?? null"
    />
    <AgentsProjects
      :matrix="matrixRaw"
      :state="presenceStatus.phase"
      :error-code="presenceStatus.error?.code ?? null"
    />
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import { registerMessages, t } from "@/shared/i18n";
import { blockState, type BlockStatus } from "@/shared/ui/empty";
import { AgentsPresence } from "@/widgets/agents-presence";
import { AgentsProductivity } from "@/widgets/agents-productivity";
import { AgentsProjects } from "@/widgets/agents-projects";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";

registerMessages("en", en);
registerMessages("ru", ru);

/**
 * The two blocks this page reads. They are spelled here as well as in
 * `index.ts` because the route module imports this component: importing the
 * route back would close a cycle, and the shell reads `route.blocks` from the
 * route, never from the page.
 */
const SUMMARY_BLOCK = "agents.summary";
const PRESENCE_BLOCK = "agents.presence";
const PAGE_BLOCKS = [SUMMARY_BLOCK, PRESENCE_BLOCK] as const;

const board = useAppState();

/** A record, or `null` for every other shape. */
function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The board, or `null` before the first block. */
const payload = computed<StatePayload | null>(() => board.data ?? null);

/** `summary`, or `null` for a board without one. */
const summary = computed(() => recordOf(payload.value?.["summary"]));

/** Whether a block has arrived - boot or live (Requirement 5.9). */
function arrived(id: string): boolean {
  return board.has([id]);
}

/** Whether a block has answered with a failure and still holds nothing. */
function failed(id: string): boolean {
  return !arrived(id) && board.blockError(id) !== null;
}

/**
 * `summary.presence`, but only while its own block has arrived: a sibling's
 * frame must not make this path readable, and an empty block must read as
 * empty (its section says «журнал пуст»), not as "the block is still coming".
 */
const presenceRaw = computed(() => (arrived(PRESENCE_BLOCK) ? summary.value?.["presence"] : undefined));

/** `summary.agents` under the same rule. */
const agentsRaw = computed(() => (arrived(SUMMARY_BLOCK) ? summary.value?.["agents"] : undefined));

/** `summary.presence.matrix`: the presence block carries it. */
const matrixRaw = computed(() => recordOf(presenceRaw.value)?.["matrix"]);

/** The two block phases the widgets are drawn in. */
const presenceStatus = computed<BlockStatus>(() =>
  blockState(arrived(PRESENCE_BLOCK), board.blockError(PRESENCE_BLOCK)),
);
const agentsStatus = computed<BlockStatus>(() =>
  blockState(arrived(SUMMARY_BLOCK), board.blockError(SUMMARY_BLOCK)),
);

/**
 * The quiet state before the first answer: no block has arrived and none has
 * failed. A failure ends it - each section then says which block failed and
 * with which code (`blockState`), which is exactly what "arrived and failed"
 * looks like on this page.
 */
const pending = computed(() => PAGE_BLOCKS.every((id) => !arrived(id) && !failed(id)));
</script>

<style scoped>
/* The panels already carry the board's own rhythm (`--space-4` between them);
 * the page only needs to keep a long section from overflowing the content
 * column on a narrow screen. */
.agents-page {
  min-width: 0;
}
</style>
