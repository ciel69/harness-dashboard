<!--
  «Спеки в работе» (`sif-cards` R1.1-R1.6, R2.1-R2.2): the strip above the Tasks
  table that answers "what is in flight right now", where the table answers
  "what happened".

  Three rules from the owner's report shape everything below, and each one is a
  decision this file had to make, not a style:

    * **Grouped by project, only what is active.** One heading per repository
      with its specs under it, never one flat list: the reader reads progress
      project first. Two projects are drawn (`VISIBLE_PROJECTS`) and each shows
      its first `VISIBLE_PER_PROJECT` cards, the rest behind an inline «ещё N» -
      a heading with a hundred rows under it is the same wall as one flat list,
      only taller. A project with nothing in flight renders nothing at all (the
      block does not send such a card), and a block with nothing at all renders
      no strip, so the table keeps the page. The closed list is a disclosure
      line under the projects, not rows printed after every card: seventeen
      closes under two project blocks is the same wall one level down.

    * **The bar shows the tasks, not just the four stages.** One mark per task of
      the spec, filled by the state the block reports (`done`, `inProgress`,
      `stuck.count`, then not started), every mark focusable, its `aria-label`
      and tooltip carrying the same sentence. The four technical stages sit as
      the bar's own checkpoints under it - a scale of the same track, not a row
      of words standing in for progress - and each checkpoint is focusable with
      its state in words ("гейт: не зафиксировано").
      The counts, the wave and the gate verdict stand beside the bar.

    * **A compact strip, not a page.** The list scrolls inside its own box with
      sticky repository headings, so a second long column never pushes the table
      away.

  What the contract does not carry, this file does not invent: `cards[]` has no
  per-task row - no task number, title, worker or verdict per task - so a mark
  names its position and its state, and the card's own worker line names who
  moves the spec. The missing field is reported against `sif-block` rather than
  computed here, because the web layer holds no second arithmetic.

  Motion: none of its own. The strip re-renders on every `specs.in-flight`
  frame, and a board that re-draws once a minute must not move under the reader
  (`design.md`, «Данные не анимируются»). Only colour answers a pointer: a card
  that a click can filter the table by says so on hover, in `--dur-fast`.
-->
<template>
  <section v-if="shown" class="sif" data-widget="specs-in-flight">
    <header class="sif__head">
      <h3 class="sif__title">{{ t("sif.title") }}</h3>
      <p class="sif__sum" data-sif-sum>{{ sumText }}</p>
    </header>

    <div class="sif__scroll" data-sif-scroll>
      <section v-for="group in projectPage.groups" :key="group.repo" class="sif__group" data-sif-group>
        <h4 class="sif__repo" data-sif-repo>{{ group.repo }}</h4>

        <article
          v-for="card in cardsOf(group)"
          :key="card.key"
          class="sif__card"
          data-sif-card
          :data-active="isActive(card) ? 'true' : 'false'"
          @click="open(card)"
        >
          <div class="sif__line">
            <button
              type="button"
              class="sif__open"
              :aria-pressed="isActive(card)"
              :title="t('sif.showTitle', { spec: card.spec })"
            >
              <span class="sif__spec" data-sif-spec>{{ card.spec }}</span>
              <span class="sif__mode">{{ card.mode }}</span>
            </button>
            <span class="sif__figures">
              <span class="sif__counts num" :title="card.countsTitle" data-sif-counts>{{
                card.counts
              }}</span>
              <span class="sif__wave" :title="card.waveTitle">{{ card.wave }}</span>
              <span class="sif__gate" :data-state="card.gateState">{{ card.gate }}</span>
            </span>
          </div>

          <div v-if="card.marks.length > 0" class="sif__bar">
            <div class="sif__rail" role="group" :aria-label="card.railLabel ?? undefined" data-sif-rail>
              <button
                v-for="mark in card.marks"
                :key="mark.key"
                type="button"
                class="sif__mark"
                :data-state="mark.state"
                :aria-label="mark.label"
                :title="mark.label"
              />
            </div>
            <div class="sif__stages" data-sif-stages>
              <span
                v-for="stage in card.stages"
                :key="stage.id"
                class="sif__stage"
                :data-state="stage.state"
                tabindex="0"
                :aria-label="stage.aria"
                :title="stage.aria"
              >
                <span class="sif__glyph" aria-hidden="true">{{ stage.glyph }}</span>
                <span class="sif__stage-name" aria-hidden="true">{{ stage.label }}</span>
              </span>
            </div>
          </div>

          <p v-if="card.worker !== null" class="sif__worker" data-sif-worker>{{ card.worker }}</p>
          <p v-else-if="card.idle !== null" class="sif__worker sif__worker--idle" data-sif-idle>
            {{ card.idle }}
          </p>
          <p v-if="card.stuck !== null" class="sif__stuck" data-sif-stuck>{{ card.stuck }}</p>
        </article>

        <button
          v-if="group.hidden > 0 && !expanded.has(group.repo)"
          type="button"
          class="sif__more"
          data-sif-more
          :title="t('sif.moreSpecs', { n: exactNum(group.hidden) })"
          @click="expand(group.repo)"
        >
          {{ t("sif.more", { n: exactNum(group.hidden) }) }}
        </button>
      </section>

      <!-- The projects the strip did not draw: one more click, never a wall. -->
      <button
        v-if="projectPage.hidden > 0"
        type="button"
        class="sif__more sif__more--projects"
        data-sif-more-projects
        @click="expand(PROJECTS_KEY)"
      >
        {{ t("sif.moreProjects", { n: exactNum(projectPage.hidden) }) }}
      </button>
    </div>

    <section v-if="closed.length > 0" class="sif__closed" data-sif-closed>
      <!-- One disclosure line *under the port*, not the port's own tail: inside
           it, it sat 40 px below the fold and the strip looked finished without
           it. The rows it opens stay bounded - a day of closes is a list, and a
           list under the projects is the same wall one level down. -->
      <button
        type="button"
        class="sif__repo sif__repo--closed"
        data-sif-closed-title
        :aria-expanded="closedOpen"
        @click="closedOpen = !closedOpen"
      >
        {{ t("closed.title", { n: exactNum(closed.length) }) }}
      </button>
      <div v-if="closedOpen" class="sif__closed-list">
        <p
          v-for="row in closedPage.rows"
          :key="row.key"
          class="sif__closed-row"
          data-sif-closed-row
          :data-converged="row.converged ? 'true' : 'false'"
        >
          {{ row.text }}
        </p>
        <button
          v-if="closedPage.hidden > 0"
          type="button"
          class="sif__more"
          data-sif-closed-more
          @click="expand(CLOSED_KEY)"
        >
          {{ t("sif.more", { n: exactNum(closedPage.hidden) }) }}
        </button>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { t, registerMessages } from "@/shared/i18n";
import { exactNum } from "@/shared/lib";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import {
  closedHead,
  groupsOf,
  projectHead,
  specsInFlightSection,
  type CardView,
  type ProjectGroup,
  type SpecRequest,
} from "./model/cards";

registerMessages("en", en);
registerMessages("ru", ru);

export interface SpecsInFlightProps {
  /** The spec the table is currently filtered to, if any: it marks the card. */
  activeSpec?: string;
  /** The repository the table is currently filtered to, if any. */
  activeRepo?: string;
}

const props = withDefaults(defineProps<SpecsInFlightProps>(), {
  activeSpec: "",
  activeRepo: "",
});

const emit = defineEmits<{
  /** A card was clicked: the page puts this pair into the table's own filters. */
  open: [request: SpecRequest];
}>();

/* The block arrives with the rest of the snapshot - the shell subscribes it
   because the page declares it. The widget reads it and nothing else: no fetch,
   no timer, no second source (R2.2). */
const board = useAppState();

const section = computed(() => specsInFlightSection(board.data));
const groups = computed<ProjectGroup[]>(() => groupsOf(section.value.cards));
const closed = computed(() => section.value.closed);

/** The strip exists only when the block named something: otherwise the table is the page. */
const shown = computed(() => groups.value.length > 0 || closed.value.length > 0);

/** The repositories whose inline expansion the reader opened, this session. */
const expanded = ref<Set<string>>(new Set());

/** Whether the reader opened the closed list under the projects. */
const closedOpen = ref(false);

/** The key the closed-day list expands under; no repository name starts with `*`. */
const CLOSED_KEY = "*closed";

/** The key the whole project list expands under. */
const PROJECTS_KEY = "*projects";

/** The projects drawn: two, and the rest behind «ещё N» (`projectHead`). */
const projectPage = computed(() => projectHead(groups.value, expanded.value.has(PROJECTS_KEY)));

/** The cards of one group: the head, or all of them once expanded. */
function cardsOf(group: ProjectGroup): CardView[] {
  return expanded.value.has(group.repo) ? group.cards : group.visible;
}

/** The closed rows: the head, and the tail behind the same inline expansion. */
const closedPage = computed(() => closedHead(closed.value, expanded.value.has(CLOSED_KEY)));

/** Opens one group's tail. */
function expand(repo: string): void {
  const next = new Set(expanded.value);
  next.add(repo);
  expanded.value = next;
}

/** Whether the table is filtered to exactly this card's spec and repository. */
function isActive(card: CardView): boolean {
  return props.activeSpec === card.request.spec && props.activeRepo === card.request.repo;
}

/** A card click: the page owns the filters, the widget only names the pair. */
function open(card: CardView): void {
  emit("open", card.request);
}

/** The strip's own count line: in flight, and closed in the last day. */
const sumText = computed(() =>
  t("sif.counts", {
    busy: exactNum(section.value.cards.length),
    closed: exactNum(closed.value.length),
  }),
);
</script>

<style scoped>
/* ------------------------------------------------------------------ *
 * the strip                                                           *
 * ------------------------------------------------------------------ *
 * Its own band inside the page's panel, separated by a hairline and
 * never by a second surface: a filled box inside a panel is a card in
 * a card, and this is a section of the page, not a card of its own.   */

.sif {
  margin: 0 0 var(--space-3);
  padding: var(--space-3) 0 var(--space-2);
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}

.sif__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-1) var(--space-3);
  flex-wrap: wrap;
  margin-bottom: var(--space-2);
}

/* The strip's title outranks its repository headings: same size ladder as the
   panel title, but in ink rather than grey, because this one names the block
   and the headings below are labels of it. */
.sif__title {
  margin: 0;
  color: var(--ink);
  font-size: var(--type-panel-size);
  font-weight: 600;
  letter-spacing: 0.02em;
  text-transform: none;
}

.sif__sum {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

/* ------------------------------------------------------------------ *
 * the scroll port                                                     *
 * ------------------------------------------------------------------ *
 * The block is a strip, not a page (R1.6): past a couple of specs it
 * scrolls here, under sticky repository headings, so the table below
 * keeps its place on the screen. `scrollbar-gutter` keeps the measure
 * from jumping when the bar appears; `contain` keeps a wheel at the end
 * of the list from scrolling the document abruptly.                   */

.sif__scroll {
  max-height: 320px;
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

.sif__group + .sif__group,
.sif__closed {
  margin-top: var(--space-2);
}

/* The heading and its "ещё N" sit on one line: a block heading would push the
   expansion onto a line of its own and double the head's height. */
.sif__group-head {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
}

.sif__group-head .sif__repo {
  flex: 1 1 auto;
  margin-bottom: 0;
}

.sif__repo {
  position: sticky;
  top: 0;
  z-index: 1;
  margin: 0 0 var(--space-1);
  padding: var(--space-1) 0;
  background: var(--panel);
  color: var(--muted);
  font-size: var(--type-micro-size);
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

/* ------------------------------------------------------------------ *
 * one card                                                            *
 * ------------------------------------------------------------------ *
 * Two lines and one bar. The card is the click target - a click puts
 * its spec and repository into the table's filters - so it takes the
 * page's own hover wash, and the button inside it is the keyboard path
 * to the same action.                                                 */

.sif__card {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2) var(--space-2);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .sif__card:hover {
    background: var(--raised);
  }
}

/* The applied filter is a state of the card, not a hover: the ring says "the
   table is filtered to this spec" without turning the card into a small card
   of its own - the fill stays the hover's channel, the ring is the state's. */
.sif__card[data-active="true"] {
  box-shadow: inset 0 0 0 1px var(--line-2);
}

.sif__line {
  display: flex;
  align-items: baseline;
  gap: var(--space-1) var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

/* A reset button: no chrome of its own, the card behind it is the surface. */
.sif__open {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-2);
  min-width: 0;
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.sif__open:focus-visible,
.sif__mark:focus-visible,
.sif__more:focus-visible,
.sif__stage:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.sif__spec {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 40ch;
  color: var(--ink);
  font-size: var(--type-body-size);
  font-weight: 600;
  line-height: 1.2;
}

.sif__mode {
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: 1.2;
  white-space: nowrap;
}

/* The figures sit hard right, on their own baseline: the counts first, the
   wave beside them, the gate's verdict last, because that is the order of the
   questions a reader asks ("how far", "which wave", "did it pass"). */
.sif__figures {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-2);
  flex-wrap: wrap;
  margin-left: auto;
}

.sif__counts {
  color: var(--text);
  font-size: var(--type-small-size);
  line-height: 1.2;
  white-space: nowrap;
}

.sif__wave {
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: 1.2;
  white-space: nowrap;
}

/* The verdict is its own state, in a word the reader can read without colour:
   the colour only repeats what "APPROVED" or "не зафиксирован" already says. */
.sif__gate {
  font-size: var(--type-micro-size);
  line-height: 1.2;
  white-space: nowrap;
}

.sif__gate[data-state="proven"] {
  color: var(--pos);
}

.sif__gate[data-state="gaps"] {
  color: var(--neg);
}

.sif__gate[data-state="missing"] {
  color: var(--dim);
}

/* ------------------------------------------------------------------ *
 * the bar: one mark per task                                          *
 * ------------------------------------------------------------------ *
 * The mark's box is 14 px and the paint is the 8 px inside it, so the
 * target a pointer has to hit is bigger than the bar it sees. The
 * states are three fills and one gap; the distribution is the block's
 * own counters, printed beside the bar in words as well.              */

.sif__bar {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.sif__rail {
  display: flex;
  gap: 2px;
  height: 14px;
  min-width: 0;
}

.sif__mark {
  flex: 1 1 0;
  min-width: 4px;
  height: 14px;
  padding: 3px 0;
  background-clip: content-box;
  background-color: var(--line-2);
  border: 0;
  border-radius: var(--r-xs);
  cursor: pointer;
}

.sif__mark[data-state="done"] {
  background-color: var(--pos);
}

.sif__mark[data-state="progress"] {
  background-color: var(--info);
}

.sif__mark[data-state="blocked"] {
  background-color: var(--neg);
}

/* The four checkpoints are the bar's scale: one column per stage, under the
   track they belong to, each with its glyph and its short name. The glyph is
   the state (✓ passed, · not recorded, ! recorded but not approving) so the
   state never rides on colour alone. */
.sif__stages {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-1);
}

.sif__stage {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 3px;
  min-width: 0;
  color: var(--dim);
  cursor: help;
}

.sif__glyph {
  font-size: var(--type-micro-size);
  line-height: 1;
}

.sif__stage-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--type-micro-size);
  line-height: 1.2;
  letter-spacing: 0.02em;
}

.sif__stage[data-state="proven"] {
  color: var(--pos);
}

.sif__stage[data-state="gaps"] {
  color: var(--neg);
}

/* ------------------------------------------------------------------ *
 * who works, what hangs                                               *
 * ------------------------------------------------------------------ */

.sif__worker {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: 1.35;
  overflow-wrap: anywhere;
}

/* No live dispatch is a state of its own, and it reads quieter than a worker
   line: nothing is moving, so nothing here should look like it is. */
.sif__worker--idle {
  color: var(--dim);
}

/* Hung work is not a shade of "idle": it is the one line on this card that
   needs a reader's eyes, and it says so in its own sentence. */
.sif__stuck {
  margin: 0;
  color: var(--neg);
  font-size: var(--type-micro-size);
  line-height: 1.35;
}

/* ------------------------------------------------------------------ *
 * the tail of a group, and what closed today                          *
 * ------------------------------------------------------------------ */

.sif__more {
  padding: 2px 0;
  border: 0;
  background: none;
  color: var(--muted);
  font: inherit;
  font-size: var(--type-micro-size);
  cursor: pointer;
  text-decoration: underline;
  text-underline-offset: 3px;
}

@media (hover: hover) and (pointer: fine) {
  .sif__more:hover {
    color: var(--ink);
  }
}

/* The projects' own expansion sits on the strip's own left edge, outside any
   group: it adds projects, not specs of one. It names its scope in words -
   «ещё 3» under a project heading means that project's own tail, and two bare
   counts one under the other would be two controls nobody can tell apart. */
.sif__more--projects {
  display: block;
  margin-top: var(--space-1);
}

.sif__closed {
  padding-top: var(--space-2);
  border-top: 1px solid var(--line-soft);
}

/* The opened day of closes: bounded, so seventeen rows cannot turn the strip
   into the column the table sits under. */
.sif__closed-list {
  max-height: 132px;
  overflow: auto;
  overscroll-behavior: contain;
  margin-top: var(--space-1);
}

.sif__repo--closed {
  position: static;
  display: block;
  width: 100%;
  border: 0;
  background: none;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

/* The disclosure's own caret: the label says what closes, the caret says that
   there is more behind it. Colour repeats what the caret already states. */
.sif__repo--closed::after {
  content: "▸";
  margin-left: var(--space-2);
  color: var(--dim);
}

.sif__repo--closed[aria-expanded="true"]::after {
  content: "▾";
}

/* One line per closed spec, not a card: the count is the heading, and the row
   says repository, spec, date and whether a converge verdict stands behind the
   close. The distinction is a word («сверена» / «без сверки»), not a colour:
   on the live board almost every close of the day is still unconverged, so a
   caution tint here would paint the whole list and mark nothing. */
.sif__closed-row {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: 1.5;
}

/* ------------------------------------------------------------------ *
 * the phone                                                           *
 * ------------------------------------------------------------------ */

@media (max-width: 639px) {
  /* Two project blocks and the strip's own expansions measure 343 px at 390:
     the cap sits just above that, so the default view never drags a scrollbar
     for three pixels of padding while an expanded list still wins the scroll. */
  .sif__scroll {
    max-height: 352px;
  }

  .sif__card {
    padding: 0 var(--space-1) var(--space-2);
  }

  /* The figures take their own line rather than squeezing the spec's name to
     nothing; the bar keeps the full width under both. */
  .sif__figures {
    margin-left: 0;
    flex-basis: 100%;
  }

  .sif__spec {
    max-width: 24ch;
  }
}

/* Colour is the only thing that moves here, so the reduced-motion reader loses
   nothing: the fade is disabled, the states stay. */
@media (prefers-reduced-motion: reduce) {
  .sif__card {
    transition: none;
  }
}
</style>
