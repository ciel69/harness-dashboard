<!--
  «Сейчас работают» (`agents-page` R2.1-R2.3, D-2): one line per journal session,
  read as a table.

  The section draws `summary.presence.rows[]` and nothing else. It sorts nothing
  (the block's order is age, then agent, then id - R2.7), counts nothing, and
  never decides activity itself: `active` arrives from the block, where the one
  ten-minute rule lives (D-2). `liveness` is the journal's separate fact and is
  printed beside the label, never instead of it.

  The row is two lines: the table line (**состояние · агент · проект · возраст**)
  and a dim detail line (role, runtime, models, spec/task, journal liveness). The
  four column labels are the vocabulary the owner asked for - before them the
  fields had to be guessed from a wall of dotted sentences. The age is a column
  of its own rather than the tail of the state phrase: a number a reader compares
  down the list has to sit at one x-position, and the state word is what belongs
  to "состояние".

  An active session reads «работает», an idle one «простаивает», both with the
  age beside them, because a session older than the threshold must stay visible
  with its age - a vanished row reads as "the agent is gone" (R2.3). The age goes
  through `num`, so `ageMinutes: null` prints the formatter's dash («— мин») and
  never a zero or a sentence about a fact nobody measured. An unknown agent, role,
  runtime or model keeps the dash too (Requirement 7.1's rule).

  **Scroll and window (owner order 2026-11-30).** The section is its own scroll
  port: `max-height` ~60 vh, `overflow: auto`, and the panel head - title, the
  threshold sentence and the column line - is sticky inside it, so a reader
  always knows what the list is while scrolling. Past `VIRTUAL_THRESHOLD` rows
  only the visible window plus `OVERSCAN` rows are in the DOM; a shorter list is
  drawn whole. The block caps the list itself (the journal returns every session,
  the view drops the tail), so a cap that reported itself prints one note with its
  numbers through `int`.

  Motion: none. This panel re-renders on every `agents.presence` frame; animating
  a row that changes once a minute would make reading the board harder, which is
  why `design.md`'s "данные не анимируются" also covers the fade a naive list
  would add.
-->
<template>
  <section
    class="panel agents-presence"
    data-widget="agents-presence"
    :data-presence-state="state"
  >
    <div
      ref="scroller"
      class="agents-presence__scroll"
      :class="{ 'is-virtual': virtual }"
      data-presence-scroll
      :tabindex="virtual ? 0 : undefined"
      :role="virtual ? 'group' : undefined"
      :aria-label="virtual ? t('agents.presence.scrollLabel') : undefined"
      @scroll.passive="onScroll"
    >
      <div class="agents-presence__inner">
        <!--
          The head is sticky, not a caption: the title, the threshold and the
          column vocabulary stay on screen while the rows pass under them.
        -->
        <header
          ref="head"
          class="panel-head agents-presence__head agents-presence__head--sticky"
          data-presence-head
        >
          <div class="agents-presence__title">
            <h2>{{ t("agents.presence.title") }}</h2>
            <span
              v-if="state === 'loaded' && threshold !== null"
              class="muted"
              data-presence-threshold
            >
              {{ t("agents.presence.threshold", { n: int(threshold) }) }}
            </span>
          </div>
          <p v-if="state === 'loaded' && truncated" class="agents-presence__note" data-presence-truncated>
            {{ truncatedText }}
          </p>
          <div v-if="state === 'loaded' && rows.length > 0" class="agents-presence__columns" aria-hidden="true">
            <span>{{ t("agents.presence.colState") }}</span>
            <span>{{ t("agents.presence.colAgent") }}</span>
            <span>{{ t("agents.presence.colProject") }}</span>
            <span class="agents-presence__columns-age">{{ t("agents.presence.colAge") }}</span>
          </div>
        </header>

        <template v-if="state === 'loaded'">
          <ul v-if="rows.length > 0" class="agents-presence__list" data-presence-rows>
            <li
              v-if="virtual && start > 0"
              class="agents-presence__spacer"
              aria-hidden="true"
              :style="{ height: `${start * ROW_HEIGHT}px` }"
            />
            <li
              v-for="{ row, index } in windowRows"
              :key="index"
              class="agents-presence__row"
              :data-active="row.active"
              :data-subagent="row.subagent"
              :aria-setsize="rows.length"
              :aria-posinset="index + 1"
            >
              <span class="agents-presence__state" data-presence-state-cell>{{ stateWordOf(row) }}</span>
              <span class="agents-presence__agent" data-presence-agent>{{ row.agent ?? DASH }}</span>
              <span class="agents-presence__repo" data-presence-repo>{{
                row.repo === "" ? DASH : row.repo
              }}</span>
              <span class="agents-presence__age" data-presence-age>{{ ageTextOf(row) }}</span>
              <p class="agents-presence__meta">
                <template v-for="(segment, at) in metaOf(row)" :key="segment.key">
                  <span v-if="at > 0" class="agents-presence__sep" aria-hidden="true">·</span>
                  <span v-if="segment.key === 'subagent'" class="agents-presence__flag" data-presence-subagent>{{
                    segment.text
                  }}</span><span
                    v-else-if="segment.key === 'liveness'"
                    class="agents-presence__liveness"
                    data-presence-liveness
                    >{{ segment.text }}</span
                  ><span v-else>{{ segment.text }}</span>
                </template>
              </p>
            </li>
            <li
              v-if="virtual && end < rows.length"
              class="agents-presence__spacer"
              aria-hidden="true"
              :style="{ height: `${(rows.length - end) * ROW_HEIGHT}px` }"
            />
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
      </div>
    </div>
    <!--
      The box scrolls sideways when the panel is narrower than the four columns.
      The hint sits outside the scroll port so it never scrolls away with the
      table, and it is the same sentence the productivity table uses.
    -->
    <p
      v-if="state === 'loaded' && rows.length > 0"
      class="caption agents-presence__hint"
      data-presence-hint
    >
      {{ t("agents.presence.scrollHint") }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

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
const truncated = computed<boolean>(() => view.value.truncated);

/* ---------- the virtual window ---------- */

/**
 * Windowing, the same shape as the productivity table's: the owner's list is
 * the journal's sessions, and past `VIRTUAL_THRESHOLD` rows an unbounded DOM
 * made the tab a wall of nodes. Above it the list scrolls inside a ~60 vh box
 * and only the visible window plus `OVERSCAN` rows on each side is mounted; at
 * or below it nothing changes - a short list is cheaper to draw whole.
 *
 * The row height is a constant because the window is arithmetic on `scrollTop`:
 * a wrapped cell would make one row taller than the constant and the window
 * would drift out of step with the scrollbar. That is why every cell stays on
 * one line and ellipsizes - the full text keeps its `title` where it has one,
 * and the detail line is the row's own second line at a fixed 16 px.
 *
 * Accessibility is not a casualty of the window: every drawn row carries
 * `aria-setsize` (the block's whole list) and `aria-posinset` (its 1-based place
 * in that list), so a reader is told "row 63 of 300" although rows 1-62 are not
 * mounted. No row is focusable, and the scroll box - the only focusable thing in
 * the subtree - is never unmounted, so focus can never land on a row that the
 * window removed.
 */
const ROW_HEIGHT = 52;
const OVERSCAN = 3;
const VIRTUAL_THRESHOLD = 50;
/**
 * jsdom has no layout, so `clientHeight` is 0 in the owner test and in any
 * harness that never lays the page out. 540 px is the 60 vh box at a 900 px
 * window, which is what the stand-in has to represent.
 */
const FALLBACK_VIEWPORT = 540;

const scroller = ref<HTMLElement | null>(null);
const head = ref<HTMLElement | null>(null);
const scrollTop = ref(0);
const viewportHeight = ref(0);
const headHeight = ref(0);

const virtual = computed(() => rows.value.length > VIRTUAL_THRESHOLD);

/** The box's measured height, or the 60 vh stand-in when nothing laid it out. */
const viewport = computed(() =>
  viewportHeight.value > 0 ? viewportHeight.value : FALLBACK_VIEWPORT,
);

/**
 * How far the list can really scroll: the sticky head plus every row, less the
 * box. The head is part of the scroll content (it is sticky, not removed from
 * the flow), so leaving it out would park the window a head short of the end.
 */
const maxOffset = computed(() =>
  Math.max(0, headHeight.value + rows.value.length * ROW_HEIGHT - viewport.value),
);

/** `scrollTop`, clamped to the range the content really has. */
const offset = computed(() => Math.min(Math.max(0, scrollTop.value), maxOffset.value));

/** How much of the row area is scrolled past - the head is not a row. */
const rowOffset = computed(() => Math.max(0, offset.value - headHeight.value));

/** The first drawn row: the first visible one, less the overscan above it. */
const start = computed(() =>
  virtual.value ? Math.max(0, Math.floor(rowOffset.value / ROW_HEIGHT) - OVERSCAN) : 0,
);

/** One past the last drawn row: the last visible one, plus the overscan below. */
const end = computed(() =>
  virtual.value
    ? Math.min(
        rows.value.length,
        Math.ceil((rowOffset.value + viewport.value) / ROW_HEIGHT) + OVERSCAN,
      )
    : rows.value.length,
);

/**
 * The rows to draw, each with its index in the block's own list: in the window
 * it is the loop's position *plus* `start`, and that absolute number is what
 * `aria-posinset` has to print.
 */
const windowRows = computed(() =>
  rows.value.slice(start.value, end.value).map((row, at) => ({ row, index: start.value + at })),
);

/** The scroll listener: it reads `scrollTop` and writes no layout. */
function onScroll(event: Event): void {
  const el = event.currentTarget as HTMLElement | null;
  if (el !== null) scrollTop.value = el.scrollTop;
}

/** Read the box's own height and the head's, so the window math matches the layout. */
function measure(): void {
  const el = scroller.value;
  if (el === null) return;
  viewportHeight.value = el.clientHeight;
  headHeight.value = head.value?.clientHeight ?? 0;
}

let observer: ResizeObserver | null = null;

/*
 * The box appears with the first block and is re-laid-out when the tab it lives
 * in becomes visible (a `hidden` panel has no height). A resize observer turns
 * both into a new window; `measure()` on mount covers the case where no observer
 * exists at all (jsdom, an old browser).
 */
watch(scroller, (el) => {
  observer?.disconnect();
  observer = null;
  if (el === null) return;
  measure();
  if (typeof ResizeObserver === "undefined") return;
  observer = new ResizeObserver(() => measure());
  observer.observe(el);
});

onBeforeUnmount(() => {
  observer?.disconnect();
  observer = null;
});

/* ---------- the cells ---------- */

/** The cap's sentence: its two numbers, each through `int`, or the bare note. */
const truncatedText = computed(() => {
  const total = view.value.totalSessions;
  return total !== null && total > rows.value.length
    ? t("agents.presence.truncatedTotal", {
        shown: int(rows.value.length),
        total: int(total),
      })
    : t("agents.presence.truncated");
});

/**
 * The state word: the only place a threshold reaches the page.
 *
 * It never swaps the number for a sentence - the age is its own column, and a
 * row whose age is unknown prints the formatter's dash there, because that
 * sentence would claim something the block never measured (R2.1, R6.2).
 */
function stateWordOf(row: PresenceRowView): string {
  return row.active ? t("agents.presence.stateWorking") : t("agents.presence.stateIdle");
}

/** The age column: the formatter's minutes, or its dash when none was measured. */
function ageTextOf(row: PresenceRowView): string {
  return t("agents.presence.age", { n: num(row.ageMinutes, 0) });
}

/** One detail-line segment: a key for the class and the text to print. */
interface DetailSegment {
  key: string;
  text: string;
}

/**
 * The dim detail line, one segment per fact, in the design's own order: the
 * subagent mark first (it changes what the agent word means), then role,
 * runtime, models, spec/task, and the journal's liveness last - a fact beside
 * the label, never the label itself.
 */
function metaOf(row: PresenceRowView): DetailSegment[] {
  const segments: DetailSegment[] = [];
  if (row.subagent) {
    segments.push({
      key: "subagent",
      text: t("agents.presence.subagent", { parent: row.parentSessionId ?? DASH }),
    });
  }
  segments.push({ key: "role", text: row.role ?? DASH });
  segments.push({ key: "runtime", text: row.runtime ?? DASH });
  segments.push({ key: "models", text: row.models.length > 0 ? row.models.join(", ") : DASH });
  segments.push({ key: "work", text: workLabelOf(row) ?? DASH });
  if (row.liveness !== null) {
    segments.push({ key: "liveness", text: t("agents.presence.liveness", { value: row.liveness }) });
  }
  return segments;
}
</script>

<style scoped>
/* ---------- the scroll port ---------- */

/* The section scrolls inside itself instead of pushing every block below it off
 * the page: ~60 vh, which is one wheel-turn at a 900 px window. The head inside
 * is sticky, so the title and the column vocabulary never leave the screen. */
.agents-presence__scroll {
  max-height: 60vh;
  overflow: auto;
  /* A scrollport is its own containment: the sticky head pins to this box. */
  position: relative;
  /* Reaching the end of the list must not hand the wheel to the page: on a
   * phone the list would otherwise jump a screen the moment it ends. */
  overscroll-behavior: contain;
}

/* The box is the one focusable thing in the list (see the window note), so it
 * has to say it has focus - the page's ring, drawn inside because the box sits
 * flush with the panel's edge. */
.agents-presence__scroll:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

/* A table narrower than this squeezes a project name to two letters; below it
 * the box scrolls sideways instead, and the caption under it says so. */
.agents-presence__inner {
  min-width: 33rem;
}

/* The panel's own padding stays outside the scroll port, so the box has no
 * border of its own: the rows already end on the panel's inner edge. */
.agents-presence__head--sticky {
  position: sticky;
  top: 0;
  z-index: 2;
  display: block;
  margin-bottom: 0;
  padding-bottom: 0;
  background: var(--panel);
}

.agents-presence__title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  margin-bottom: var(--space-2);
}

/* The cap's sentence borrows the caution colour plus a word, never colour
 * alone: a truncated list is a fact worth a look, not a failure. */
.agents-presence__note {
  margin: 0 0 var(--space-2);
  color: var(--caution);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

/* ---------- the column line ---------- */

/* The board's table heads, one size down and pinned inside the port: uppercase,
 * micro, muted, and a hairline that says where the sticky band ends. */
.agents-presence__columns,
.agents-presence__row {
  display: grid;
  grid-template-columns: 7rem minmax(0, 18rem) minmax(0, 1fr) 5rem;
  column-gap: var(--space-3);
  align-items: center;
}

.agents-presence__columns {
  padding-bottom: var(--space-1);
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: var(--type-micro-size);
  font-weight: 600;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  white-space: nowrap;
}

.agents-presence__columns-age {
  text-align: right;
}

/* ---------- rows ---------- */

.agents-presence__list {
  margin: 0;
  padding: 0;
  list-style: none;
}

/* A fixed 52 px: the table line (18 px), a two px gap, the detail line (16 px)
 * and the eight px of breathing room above and below. The window is arithmetic
 * on this number, so a row may not grow with its content - every cell stays on
 * one line and ellipsizes. */
.agents-presence__row {
  grid-template-rows: 18px 16px;
  row-gap: 2px;
  height: 52px;
  border-bottom: 1px solid var(--line-soft);
  align-content: center;
  overflow: hidden;
}

.agents-presence__row:last-child {
  border-bottom: 0;
}

@media (hover: hover) and (pointer: fine) {
  .agents-presence__row:hover {
    background: rgba(255, 255, 255, 0.035);
  }
}

/* The state word carries the meaning; the colour only repeats it. "Working" is
 * the agreement green of the status scale, and it is never the only channel.
 * It reads at the small step, not the micro one: it is the first thing the eye
 * lands on in the row, and a 11 px word in a 4-column table is a whisper. */
.agents-presence__state {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--type-small-size);
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--muted);
}

.agents-presence__row[data-active="true"] .agents-presence__state {
  color: var(--pos);
}

.agents-presence__agent,
.agents-presence__repo {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agents-presence__agent {
  font-weight: 600;
  color: var(--text);
}

/* The project is the grouping a reader scans for, so it is the one cell that is
 * not dim; `(catalog)` reads as a project name, as the block sends it. */
.agents-presence__repo {
  color: var(--muted);
}

/* The age is the column a reader compares down the list: tabular digits, right
 * aligned, one x-position for every row. */
.agents-presence__age {
  text-align: right;
  color: var(--muted);
  font-size: var(--type-small-size);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

/* The detail line spans the whole row: it is the trace under the scan line, not
 * a column. One line, ellipsized, because the row height is fixed. */
.agents-presence__meta {
  grid-column: 1 / -1;
  margin: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: 16px;
}

.agents-presence__sep {
  margin: 0 var(--space-1);
  color: var(--line-2);
}

.agents-presence__flag {
  padding: 0 var(--space-2);
  border: 1px solid var(--line);
  border-radius: var(--r-pill);
  color: var(--muted);
  font-family: var(--mono);
}

.agents-presence__liveness {
  font-family: var(--mono);
}

/* ---------- the horizontal fallback ---------- */

/* The panel is the container the caption is measured against: the hint belongs
 * to the wrapper's own overflow, not to a viewport guess. */
.agents-presence {
  container-type: inline-size;
}

.agents-presence__hint {
  display: none;
  margin: var(--space-2) 0 0;
}

/* On a narrow panel the title and the threshold share a line with no room to
 * spare: the threshold sentence ran off the box's right edge and was cut
 * mid-word (measured at 390). Stacked, both read whole. */
@container (max-width: 35rem) {
  .agents-presence__title {
    flex-direction: column;
    align-items: flex-start;
  }
}

@container (max-width: 35rem) {
  .agents-presence__hint {
    display: block;
  }
}
</style>
