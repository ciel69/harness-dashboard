<!--
  «Спеки в работе» - the board of what is being built right now: which project,
  which spec, how far along, by whom, and what has stopped moving.

  Composition (the ranking this file lays out, in the order it was decided):

    1. the project, as a pinned heading, because the board reports across
       repositories and a flat run of six projects is not a board (owner order,
       01.12.2026);
    2. the spec's name, because "which spec" is the question the reader came
       with;
    3. the segmented progress bar with its counts beside it, because "how far"
       is the second question and a row of labels with ticks does not answer it:
       four segments, filled to the stage reached, then the point count and the
       wave as figures, then one sentence naming the stage the spec stands on
       (`gate: CHANGES REQUESTED`) - the words the fill cannot say;
    4. the live run and the stuck line - two separate answers (`worker` and
       `stuck`), never derived from one another;
    5. the day's closures, one line per spec, below everything: history, not work.

  The board is **bounded**: it scrolls inside its own box with the project
  headings pinned to its top, so eighty specs on a busy machine never grow the
  page under the ledger (owner order, 01.12.2026). The page itself scrolls the
  document; this is the one collection longer than a screen.

  Everything numeric is printed through `exactNum` (owner order, 30.11.2026): the
  grouping and the dash for a missing value are the project's, not this widget's.

  Motion: none of its own. The card is data the reader is scanning while a minute
  clock re-renders it, and a board that re-enters on every poll would move under
  the eye (`design.md`, «Данные не анимируются»); the bar is a state, not a
  transition, so its fill is painted, never animated. The only transitions are
  the hover wash on a card and the button's own focus ring - colour and shadow,
  gated behind `hover: hover` so a tap on a phone does not leave a state stuck on.
-->
<template>
  <section
    v-if="shown"
    class="sif"
    data-widget="specs-in-flight"
    :data-empty="board.empty ? 'true' : 'false'"
  >
    <header class="sif__head">
      <h3 class="sif__title">{{ t("sif.title") }}</h3>
      <div class="sif__head-right">
        <span class="sif__count" data-sif-count>{{ board.count }}</span>
        <!-- A real board of a busy machine carries eighty specs: the ledger is
             one tab away, and the plates fold in one click. The count stays in
             the head, which is what a folded board still answers ("how much is
             going on"). -->
        <button
          v-if="!board.empty"
          type="button"
          class="btn sif__toggle"
          :aria-expanded="open ? 'true' : 'false'"
          aria-controls="specs-in-flight-body"
          @click="open = !open"
        >
          {{ open ? t("sif.collapse") : t("sif.expand") }}
        </button>
      </div>
    </header>

    <div id="specs-in-flight-body">
      <!-- No work in flight: one sentence where the plates would be, not an
           empty frame - a frame with nothing in it reads as "loading". -->
      <p v-if="board.empty" class="sif__empty" data-sif-empty>{{ t("sif.empty") }}</p>

      <template v-else-if="open">
        <!-- The bounded surface: the headings pin to this box's top edge, so a
             reader fourteen cards down still knows which project they are in. -->
        <div class="sif-board" data-sif-board>
          <section
            v-for="group in board.groups"
            :key="group.repoKey"
            class="sif-group"
            :data-project="group.repoKey"
          >
            <h4 class="sif-group__head">
              <span class="sif-group__repo">{{ group.repo }}</span>
              <span class="sif-group__count num" :title="group.title">{{ group.count }}</span>
            </h4>

            <ul class="sif__grid">
              <li v-for="card in group.cards" :key="card.key" class="sif__cell">
                <!-- The whole plate is the filter target; the button below is
                     the same action for a keyboard, so the pointer convenience
                     never becomes the only way to reach it. -->
                <article class="sif-card" :data-spec="card.specKey" @click="pick(card)">
                  <header class="sif-card__head">
                    <h5 class="sif-card__spec">{{ card.spec }}</h5>
                    <!-- `mode` is whatever the spec's `Mode:` line says, and on
                         a real board that is sometimes a paragraph. It is a tag
                         here, so it is clamped to its line and the tooltip keeps
                         the whole sentence - the card must not grow five lines
                         for it. -->
                    <span class="sif-card__mode" :title="card.mode">{{ card.mode }}</span>
                  </header>

                  <!-- The bar and its figures are one line: the fill says how
                       far, the numbers beside it say of what. -->
                  <div class="sif-progress">
                    <div class="sif-bar" role="img" :aria-label="card.barLabel">
                      <span
                        v-for="stage in card.stages"
                        :key="stage.id"
                        class="sif-bar__seg"
                        :data-state="stage.state"
                        :title="stage.caption"
                      />
                    </div>
                    <p class="sif-progress__facts">
                      <span class="sif-progress__unit">{{ t("sif.steps") }}</span>
                      <span class="sif-progress__count num">{{ card.progress }}</span>
                      <span class="sif-progress__wave">{{ card.wave }}</span>
                    </p>
                  </div>

                  <!-- The stage the spec stands on, in words: the one fact the
                       fill cannot carry. Colour repeats the word, never
                       replaces it. -->
                  <p class="sif-card__standing" :data-state="card.standing.state">
                    {{ card.standing.text }}
                  </p>

                  <div class="sif-card__now">
                    <p v-if="card.worker" class="sif-now sif-now--live" data-sif-worker>
                      <span class="sif-now__dot" aria-hidden="true" />
                      <span class="sif-now__text">{{ card.worker }}</span>
                      <span v-if="card.others" class="sif-now__extra">{{ card.others }}</span>
                    </p>
                    <p v-else class="sif-now sif-now--idle" data-sif-idle>
                      <span class="sif-now__dot" aria-hidden="true" />
                      <span class="sif-now__text">{{ card.idle }}</span>
                      <span v-if="card.idleTag" class="chip">{{ card.idleTag }}</span>
                    </p>
                    <p v-if="card.stuck" class="sif-now sif-now--stuck" data-sif-stuck>
                      <span class="sif-now__dot" aria-hidden="true" />
                      <span class="sif-now__text">{{ card.stuck }}</span>
                    </p>
                  </div>

                  <button
                    type="button"
                    class="btn sif-card__open"
                    :title="card.title"
                    @click.stop="pick(card)"
                  >
                    {{ t("sif.card.open") }}
                  </button>
                </article>
              </li>
            </ul>
          </section>
        </div>

        <!-- History, not work: a count and one line per spec, so "closed and
             converged" can be told from "closed without a converge pass". -->
        <footer class="sif-closed">
          <p class="sif-closed__head">
            <span class="sif-closed__label">{{ t("sif.closed.title") }}</span>
            <span class="sif-closed__count num" data-sif-closed-count>{{ board.closedCount }}</span>
          </p>
          <ul v-if="board.closed.length" class="sif-closed__rows">
            <li v-for="row in board.closed" :key="row.key" class="sif-closed__row">
              <span class="sif-closed__text">{{ row.text }}</span>
              <span class="sif-closed__state" :data-converged="row.converged ? 'true' : 'false'">
                {{ row.state }}
              </span>
            </li>
          </ul>
          <p v-else class="sif-closed__none">{{ t("sif.closed.none") }}</p>
        </footer>
      </template>
    </div>
  </section>
</template>

<script setup lang="ts">
// One block, one section: the payload comes from the app state the shell already
// subscribed (D-6) - no request and no timer of this widget's own.
import { computed, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { registerMessages, t } from "@/shared/i18n";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { boardOf, type CardView } from "./model/cards";

registerMessages("en", en);
registerMessages("ru", ru);

/** What a card's click asks the page for: one spec, in one repository. */
export interface SpecsSelection {
  spec: string;
  repo: string;
}

export interface SpecsInFlightProps {
  /** The block this section draws from; named once so the store and the head agree. */
  block?: string;
}

const props = withDefaults(defineProps<SpecsInFlightProps>(), { block: "specs.in-flight" });
const emit = defineEmits<{ select: [selection: SpecsSelection] }>();

const store = useAppState();

/** Whether the block has arrived at all: no frame, no section, no layout jump. */
const shown = computed(() => store.has([props.block]));

/** The payload as the block wrote it; anything unreadable reads as an empty board. */
const payload = computed<unknown>(() => {
  const summary = store.data?.["summary"];
  const record =
    summary !== null && typeof summary === "object" && !Array.isArray(summary)
      ? (summary as Record<string, unknown>)
      : null;
  return record?.["specsInFlight"];
});

const board = computed(() => boardOf(payload.value));

/** Whether the plates are on screen; the head's count answers when they are not. */
const open = ref(true);

/** Asks the page to filter the ledger; the page owns the filter object (D-4). */
function pick(card: CardView): void {
  emit("select", { spec: card.specKey, repo: card.repoKey });
}
</script>

<style scoped>
/* A band of the ledger panel, not a panel of its own: the page already owns the
   surface, so the widget brings no second fill, no second shadow and no radius -
   only a rule under it and the plates it draws inside. */
.sif {
  padding-bottom: var(--space-4);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--line-soft);
}

.sif__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.sif__head-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}

/* The fold control is a word, not an icon: the head already carries one figure,
   and a second glyph would have to be learned. */
.sif__toggle {
  height: 24px;
  padding: 0 var(--space-2);
  font-size: var(--type-micro-size);
}

/* The section label keeps the page's own h3 voice (small, uppercase, muted) and
   only tightens the margin the global rule adds under it. */
.sif__title {
  margin: 0;
}

.sif__count {
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  white-space: nowrap;
}

.sif__empty {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

/* ---------- the bounded board ---------- */

/* The board is one bounded surface, not a wall: just over half a viewport - the
   height that leaves the day's closures under it on a 1440 x 900 window - so the
   ledger stays where the reader left it, however many specs a busy machine
   carries. `overscroll-behavior: contain` keeps a phone's flick from jumping a
   screen the moment the list ends. */
.sif-board {
  position: relative;
  max-height: min(56vh, 560px);
  overflow: auto;
  overscroll-behavior: contain;
}

.sif-group + .sif-group {
  margin-top: var(--space-3);
}

/* The project heading is the board's header: pinned to the top of the box, so
   the answer to "which project is this card from" never scrolls away. Its fill
   is the panel's own, because cards pass underneath it; the padding is inside
   the box so the hairline travels with the fill rather than leaving a gap. */
.sif-group__head {
  position: sticky;
  top: 0;
  z-index: 1;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  margin: 0;
  padding: var(--space-1) 0 var(--space-2);
  border-bottom: 1px solid var(--line-soft);
  background: var(--panel);
  color: var(--text);
  font-size: var(--type-micro-size);
  font-weight: 600;
  line-height: var(--type-micro-line);
  letter-spacing: 0.02em;
}

.sif-group__repo {
  min-width: 0;
  overflow-wrap: anywhere;
}

.sif-group__count {
  flex: 0 0 auto;
  color: var(--muted);
  font-weight: 400;
}

/* Three plates on a desktop, two on a laptop, one on a phone - the widths are
   the plates', not the grid's, so a 1240 px panel never leaves a 90 px gap. */
.sif__grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.sif__cell {
  min-width: 0;
}

/* A card is a recessed plate: the rail's fill and a ring, no shadow. On hover it
   comes forward to `--raised` - the one affordance that says "this is clickable"
   without turning the whole plate into a button. */
.sif-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  height: 100%;
  padding: var(--space-3);
  background: var(--bg-soft);
  border-radius: var(--radius-sm);
  box-shadow: inset 0 0 0 1px var(--line-soft);
  transition:
    background-color var(--dur-fast) var(--ease-out),
    box-shadow var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .sif-card:hover {
    background: var(--raised);
    box-shadow: inset 0 0 0 1px var(--line-2);
    cursor: pointer;
  }
}

.sif-card__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  min-width: 0;
}

/* The spec is the card's title: one step above the body face and one weight
   above everything else on the plate, so a scan reads names, not words. */
.sif-card__spec {
  margin: 0;
  color: var(--ink);
  font-size: var(--type-body-size);
  font-weight: 600;
  line-height: var(--type-panel-line);
  overflow-wrap: anywhere;
}

/* The mode sits at the far end of the head: it qualifies the spec, it does not
   compete with the name. Plain words, not a chip - a chip's dot is a status
   signal, and a mode is not one. One line, ellipsised: the field is free text on
   a spec's `Mode:` line and can be a paragraph (measured 2026-12-01). */
.sif-card__mode {
  margin-left: auto;
  max-width: 46%;
  overflow: hidden;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  letter-spacing: 0.02em;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---------- progress: a segmented bar, not a row of ticks ---------- */

/* The bar takes the room it can and the figures keep their own: on a 300 px
   plate the four segments still read as four, and the counts stay unbroken. */
.sif-progress {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

/* Four equal segments with a hair of air between them: filled up to the stage
   the spec reached, hollow after it. The states are the status ramp's, and the
   sentence under the bar repeats them in words, so the fill is never the only
   signal. */
.sif-bar {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 2px;
  flex: 1 1 auto;
  min-width: 64px;
  height: 6px;
}

.sif-bar__seg {
  border-radius: var(--radius-pill);
  background: var(--line);
}

/* Passed: the "done" green, the same one the stage words use. */
.sif-bar__seg[data-state="proven"] {
  background: var(--pos);
}

/* A record that does not approve: caution, the same tone the chips use. */
.sif-bar__seg[data-state="gaps"] {
  background: var(--caution);
}

.sif-progress__facts {
  display: flex;
  align-items: baseline;
  flex: 0 0 auto;
  gap: var(--space-1);
  margin: 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  white-space: nowrap;
}

/* The number is the fact; its unit and the wave are the labels around it. */
.sif-progress__count {
  color: var(--text);
}

.sif-progress__wave {
  padding-left: var(--space-1);
  border-left: 1px solid var(--line-soft);
  color: var(--dim);
}

/* The stage the spec stands on. Muted is the resting tone; a stage without
   evidence is dimmer still, a gate that does not approve is caution, and a spec
   with nothing in front of it is the one green sentence on the plate. */
.sif-card__standing {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  overflow-wrap: anywhere;
}

.sif-card__standing[data-state="missing"] {
  color: var(--dim);
}

.sif-card__standing[data-state="gaps"] {
  color: var(--caution);
}

.sif-card__standing[data-state="done"] {
  color: var(--pos);
}

/* The two "now" answers. One line each, aligned on their dot; a long model name
   wraps inside the plate instead of widening it. They sit where the progress
   line ends, so a card with no run does not open a hole above its button. */
.sif-card__now {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.sif-now {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.sif-now__dot {
  flex: 0 0 auto;
  align-self: center;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--dim);
}

/* A live run is the one thing on this board that is happening at all. */
.sif-now--live .sif-now__dot {
  background: var(--pos);
}

/* A stuck run is a warning, not a decoration: the dot and the words agree. */
.sif-now--stuck .sif-now__dot {
  background: var(--neg);
}

.sif-now--stuck .sif-now__text {
  color: var(--neg);
}

.sif-now__text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.sif-now__extra {
  color: var(--muted);
  white-space: nowrap;
}

/* The one action of a plate, parked at its foot so a taller card and a shorter
   one put their buttons on the same line of the row. */
.sif-card__open {
  align-self: flex-start;
  margin-top: auto;
}

/* The day's closures: a header line with the count, then one line per spec. */
.sif-closed {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-top: var(--space-3);
}

.sif-closed__head {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

.sif-closed__count {
  color: var(--text);
}

.sif-closed__rows {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}

.sif-closed__row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  min-width: 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.sif-closed__text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.sif-closed__state {
  flex: 0 0 auto;
  white-space: nowrap;
}

/* Converged and not-yet-converged are words first; the colour only repeats what
   the word already said. */
.sif-closed__state[data-converged="true"] {
  color: var(--pos);
}

.sif-closed__state[data-converged="false"] {
  color: var(--caution);
}

.sif-closed__none {
  margin: 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

/* A phone: one plate per line, and the figures beside the bar may take the line
   under it - a 300 px plate holds the bar and the counts together, a 350 px
   screen with the page's padding does not always. */
@media (max-width: 639px) {
  .sif__grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .sif-progress {
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-2);
  }

  .sif-bar {
    flex: 1 1 100%;
  }

  .sif-card__mode {
    margin-left: 0;
  }
}

/* The reader who asked for less motion keeps the colour change (it is the
   affordance) and loses nothing else, because nothing else moves. */
@media (prefers-reduced-motion: reduce) {
  .sif-card {
    transition: none;
  }
}
</style>
