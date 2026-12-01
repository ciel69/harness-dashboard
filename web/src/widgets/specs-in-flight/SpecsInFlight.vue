<!--
  «Спеки в работе» - the board of what is being built right now, one project at a
  time. Its own page since 01.12.2026 (owner order): the ledger is a table, and
  this is the live picture beside it.

  Composition, in the order it was decided:

    1. the project - a pinned heading, because the board reports across
       repositories and a flat run of six projects is not a board;
    2. the spec's name - "which spec" is the question the reader came with;
    3. the state line: who is on it (agent, role, runtime, model, task, minutes,
       and how many more runs are live), or, when nothing runs, how long ago the
       spec was last heard from - with "idle" and the hang as their own captions;
    4. the bar of work units: one dot per task of `tasks.md`, filled by that
       task's own state (done, in progress, blocked, not started), with the four
       lifecycle stages as thin markers above it - reached ones filled;
    5. the figures beside the bar: `3/7 · гейт: APPROVED · волна 2`, every number
       through the shared formatter;
    6. the day's closures, folded below everything: history, not work.

  Every dot is a task and answers for itself on hover or focus: `#3 — «Название»`,
  its state and (when a run is live) the worker's role and model, the minutes on
  it, the last gate verdict for that task, and a link into the ledger that opens
  the task already selected (`#/tasks/<key>?spec=…&repo=…`). The row carries the
  same filter without a task (`#/tasks?spec=…&repo=…`, `data-sif-ledger`), so the
  journal arrives already narrowed to the spec the reader came from. The
  tooltip is keyboard-reachable - Enter/Space opens it, arrows walk the dots,
  Escape closes it - and the dot's `aria-label` carries the same sentence, so
  nothing here depends on a pointer.

  The page scrolls the document; this widget has no scroller of its own. Each
  project draws at most five specs with the rest one inline click away, which is
  what keeps the second project on the first screen.

  Motion: the in-progress dot's running highlight is the only continuous
  animation - a state indication the brief asks for, at 2 s, with its movement
  removed under `prefers-reduced-motion`. The tooltip enters with opacity and a
  4 px rise over 150 ms and leaves faster than it came; the row's hover wash is a
  colour change gated behind `hover: hover`. Data itself never animates.
-->
<template>
  <section ref="root" class="sif" data-widget="specs-in-flight">
    <div class="sif-board" data-sif-board>
      <section
        v-for="group in board.groups"
        :key="group.repoKey"
        class="sif-group"
        :data-project="group.repoKey"
      >
        <h3 class="sif-group__head">
          <span class="sif-group__repo">{{ group.repo }}</span>
          <span class="sif-group__count num" :title="group.title">{{ group.count }}</span>
        </h3>

        <ul class="sif-rows">
          <li v-for="card in rowsOf(group)" :key="card.key" class="sif-row" :data-spec="card.specKey">
            <div class="sif-row__head">
              <p class="sif-row__spec">{{ card.spec }}</p>
              <!-- The spec's own way into the journal: the ledger, filtered to this
                   spec and this repo. One link per row, plain text, not a `title`. -->
              <a class="sif-row__ledger" data-sif-ledger :href="card.ledgerHref">
                {{ t("sif.card.ledger") }}
              </a>
            </div>

            <!-- Who is on the spec, or why nobody is: the run's own identities and
                 minutes, else the idle sentence. Read, not hunted - both captions
                 are plain text, never a `title`, and "stalled" and the hang are
                 separate facts where neither silences the other (R1.7, R2.2). -->
            <p class="sif-row__state">
              <span class="sif-row__worker" data-sif-worker>{{ card.workerLine }}</span>
              <span v-if="card.stalled" class="sif-row__stalled" data-sif-stalled>{{ t("sif.card.stalled") }}</span>
              <span v-if="card.stuck" class="sif-row__stuck" data-sif-stuck>{{ card.stuck }}</span>
            </p>

            <div class="sif-row__line">
              <div class="sif-row__bar">
                <!-- The four lifecycle stages: thin markers above the bar, filled
                     to the one reached. Each carries its own words as a tooltip
                     and an accessible name, so the fill is never the only signal. -->
                <div class="sif-stages" role="group" :aria-label="card.stagesLabel" data-sif-stages>
                  <span
                    v-for="stage in card.stages"
                    :key="stage.id"
                    class="sif-stage"
                    :data-stage="stage.id"
                    :data-state="stage.state"
                    role="img"
                    :title="stage.caption"
                    :aria-label="stage.caption"
                  />
                </div>

                <!-- One dot per task, in the file's own order. The bar is one tab
                     stop: arrows walk its dots, so a 95-task spec does not put 95
                     stops between the header and the next project. -->
                <div
                  class="sif-dots"
                  role="group"
                  :aria-label="card.marksLabel"
                  @keydown="onDotsKeydown($event, card)"
                >
                  <span
                    v-for="(mark, index) in card.marks"
                    :key="mark.key"
                    class="sif-dot-wrap"
                    @mouseenter="show(card, mark, $event)"
                    @mouseleave="hide(card, mark)"
                    @focusin="show(card, mark, $event)"
                    @focusout="onFocusOut"
                    @click="show(card, mark, $event)"
                  >
                    <button
                      type="button"
                      class="sif-dot"
                      data-dot
                      :data-state="mark.state"
                      :data-mark="mark.key"
                      :tabindex="index === caret(card) ? 0 : -1"
                      :aria-label="mark.label"
                      :aria-describedby="isOpen(card, mark) ? tipIdOf(card, mark) : undefined"
                      @focus="setCaret(card, index)"
                    />
                    <span
                      v-if="isOpen(card, mark)"
                      :id="tipIdOf(card, mark)"
                      class="sif-tip"
                      role="tooltip"
                      :style="tipStyle"
                      @click.stop
                    >
                      <span class="sif-tip__head">{{ mark.heading }}</span>
                      <span class="sif-tip__line">{{ mark.stateLine }}</span>
                      <span class="sif-tip__line">{{ mark.factsLine }}</span>
                      <a class="sif-tip__link" :href="mark.href" @click="close">
                        {{ t("sif.tip.link") }}
                      </a>
                    </span>
                  </span>
                  <!-- No task rows and no counter is no bar: one hollow slot says
                       "this spec did not record its tasks", not "zero tasks". -->
                  <span
                    v-if="card.marks.length === 0"
                    class="sif-dot sif-dot--blank"
                    role="img"
                    :title="card.marksLabel"
                    :aria-label="card.marksLabel"
                  />
                </div>
              </div>

              <p class="sif-facts">
                <span class="sif-facts__count num" data-sif-count>{{ card.progress }}</span>
                <span class="sif-facts__sep" aria-hidden="true">·</span>
                <span class="sif-facts__gate" :data-state="card.stages[1]?.state">{{ card.gate }}</span>
                <span class="sif-facts__sep" aria-hidden="true">·</span>
                <span class="sif-facts__wave">{{ card.wave }}</span>
              </p>
            </div>
          </li>
        </ul>

        <!-- The cap, and the way past it in place: a project with twelve specs
             shows five and offers the rest here, so the next project stays on
             the first screen. -->
        <button
          v-if="group.more"
          type="button"
          class="btn sif-group__more"
          :aria-expanded="expanded.includes(group.repoKey) ? 'true' : 'false'"
          @click="toggleGroup(group.repoKey)"
        >
          {{ expanded.includes(group.repoKey) ? t("sif.group.less") : group.more }}
        </button>
      </section>
    </div>

    <!-- History, not work: the count is on screen, the rows wait behind one
         toggle. A finished population printed in full is the same wall as a flat
         list, only taller (owner rule, 01.12.2026). -->
    <footer class="sif-closed">
      <p v-if="!board.closed.length" class="sif-closed__none">{{ t("sif.closed.none") }}</p>
      <template v-else>
        <button
          type="button"
          class="sif-closed__head"
          :aria-expanded="closedOpen ? 'true' : 'false'"
          aria-controls="sif-closed-rows"
          @click="closedOpen = !closedOpen"
        >
          <span class="sif-closed__label">{{ t("sif.closed.title") }}</span>
          <span class="sif-closed__count num" data-sif-closed-count>{{ board.closedCount }}</span>
          <span class="sif-closed__cue">{{ closedOpen ? t("sif.group.less") : t("sif.closed.open") }}</span>
        </button>
        <ul v-if="closedOpen" id="sif-closed-rows" class="sif-closed__rows">
          <li v-for="row in board.closed" :key="row.key" class="sif-closed__row">
            <span class="sif-closed__text">{{ row.text }}</span>
            <span class="sif-closed__state" :data-converged="row.converged ? 'true' : 'false'">
              {{ row.state }}
            </span>
          </li>
        </ul>
      </template>
    </footer>
  </section>
</template>

<script setup lang="ts">
// One block, one section: the payload comes from the app state the shell already
// subscribed - no request and no timer of this widget's own.
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { registerMessages, t } from "@/shared/i18n";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { boardOf, specsInFlightOf, type CardGroup, type CardView, type MarkView } from "./model/cards";

registerMessages("en", en);
registerMessages("ru", ru);

const store = useAppState();

/** The board's payload, out of the data object the shell wrote. */
const board = computed(() => boardOf(specsInFlightOf(store.data)));

/** The board's own box: the popover is kept inside it, never over the rail. */
const root = ref<HTMLElement | null>(null);

/** The projects whose whole run is on screen; the cap itself lives in the model. */
const expanded = ref<string[]>([]);

/** The day's closures are history: the count shows, the rows wait for one click. */
const closedOpen = ref(false);

/** The projects' rows as they are drawn now: the visible set, or all of it. */
function rowsOf(group: CardGroup): CardView[] {
  return expanded.value.includes(group.repoKey) ? group.cards : group.shown;
}

/** Opens or folds one project's hidden rows; the cap is never lifted globally. */
function toggleGroup(repoKey: string): void {
  expanded.value = expanded.value.includes(repoKey)
    ? expanded.value.filter((key) => key !== repoKey)
    : [...expanded.value, repoKey];
}

/* ------------------------------------------------------------------ */
/* the tooltip                                                         */
/* ------------------------------------------------------------------ */

/**
 * The open tooltip: which dot it belongs to and where it is drawn.
 *
 * It is `position: fixed` and clamped to the board's own box, because a 300 px
 * popover anchored to a 7 px dot at the far right of a bar would otherwise
 * overflow the page - and the tooltip is a child of the dot's wrapper, so moving
 * the pointer into it never closes it (a `mouseleave` fires only when the pointer
 * leaves the element *and its descendants*).
 */
interface OpenTip {
  cardKey: string;
  markKey: string;
  left: number;
  top: number;
}

const openTip = ref<OpenTip | null>(null);

/** Where the popover is aimed and how wide it is; the height is an estimate. */
const TIP_WIDTH = 300;
const TIP_HEIGHT = 150;
const TIP_GAP = 8;
const TIP_PAD = 12;

/** The pointer's current target, kept out of the reactive state on purpose. */
let anchor: HTMLElement | null = null;

/**
 * The box a `position: fixed` child is really placed against.
 *
 * A page root that carries an animation or a transform is the containing block
 * for every fixed descendant (`.view` animates its entrance, and the identity
 * matrix it settles on is still a containing block). Measuring against the
 * viewport alone would therefore put the popover a panel-width off; the origin
 * of the nearest such ancestor is subtracted instead.
 */
function containingBlock(): { left: number; top: number } {
  let node: HTMLElement | null = anchor?.parentElement ?? null;
  while (node !== null && node !== document.body && node !== document.documentElement) {
    const style = window.getComputedStyle(node);
    const transformed =
      style.transform !== "" && style.transform !== "none"
        ? true
        : style.filter !== "" && style.filter !== "none"
          ? true
          : style.perspective !== "" && style.perspective !== "none"
            ? true
            : style.contain !== "" && style.contain !== "none";
    if (transformed) {
      const box = node.getBoundingClientRect();
      return { left: box.left, top: box.top };
    }
    node = node.parentElement;
  }
  return { left: 0, top: 0 };
}

/** The dot's box to the popover's box: below it, or above when the room is short. */
function anchorOf(element: HTMLElement): { left: number; top: number } {
  const box = element.getBoundingClientRect();
  const origin = containingBlock();
  const width = window.innerWidth || 1024;
  const height = window.innerHeight || 768;
  const room = Math.min(TIP_WIDTH, width - TIP_PAD * 2);
  /* The popover stays inside the board, not merely inside the window: a 300 px
     plate hanging over the navigation rail is a popover nobody asked for. */
  const frame = root.value?.getBoundingClientRect() ?? null;
  const low = (frame === null ? TIP_PAD : frame.left + TIP_PAD) - origin.left;
  const high =
    (frame === null ? width - TIP_PAD : frame.right - TIP_PAD) - origin.left - room;
  const left = Math.min(Math.max(box.left + box.width / 2 - room / 2 - origin.left, low), Math.max(low, high));
  const below =
    box.bottom + TIP_GAP + TIP_HEIGHT <= height || box.top - TIP_GAP - TIP_HEIGHT < TIP_PAD;
  const top =
    (below ? box.bottom + TIP_GAP : Math.max(TIP_PAD, box.top - TIP_GAP - TIP_HEIGHT)) - origin.top;
  return { left, top };
}

/** The open target as one key: one comparison, no nested lookups in the template. */
function tipIsFor(card: CardView, mark: MarkView): boolean {
  const tip = openTip.value;
  return tip !== null && tip.cardKey === card.key && tip.markKey === mark.key;
}

function isOpen(card: CardView, mark: MarkView): boolean {
  return tipIsFor(card, mark);
}

/** A DOM-safe id for the tooltip a dot describes; the key's slash is not one. */
function tipIdOf(card: CardView, mark: MarkView): string {
  return `sif-tip-${`${card.specKey}-${mark.key}`.replace(/[^\w-]+/g, "-")}`;
}

/** Opens the popover for one dot and anchors it to that dot's box. */
function show(card: CardView, mark: MarkView, event: Event): void {
  const target = event.currentTarget;
  if (!(target instanceof HTMLElement)) return;
  anchor = target;
  openTip.value = { cardKey: card.key, markKey: mark.key, ...anchorOf(target) };
}

/** Closes the popover when the pointer leaves the dot and its tooltip. */
function hide(card: CardView, mark: MarkView): void {
  if (tipIsFor(card, mark)) close();
}

/**
 * The focus walked out of one dot's wrapper.
 *
 * A tooltip holds a link, so focus moving *into* it must keep it open; only a
 * focus that left the wrapper entirely closes it.
 */
function onFocusOut(event: FocusEvent): void {
  const next = event.relatedTarget;
  const current = event.currentTarget;
  if (next instanceof Node && current instanceof Node && current.contains(next)) return;
  close();
}

/** Closes the popover; every path (Escape, a click on the link, a rerender) ends here. */
function close(): void {
  openTip.value = null;
  anchor = null;
}

/** Re-anchors the open popover after the page moved under it. */
function reposition(): void {
  if (openTip.value === null || anchor === null) return;
  const position = anchorOf(anchor);
  openTip.value = { ...openTip.value, ...position };
}

/** The popover's own box: its width is capped so a narrow window still fits it. */
const tipStyle = computed(() => {
  const tip = openTip.value;
  if (tip === null) return {};
  return {
    left: `${tip.left}px`,
    top: `${tip.top}px`,
    width: `min(${TIP_WIDTH}px, calc(100vw - ${TIP_PAD * 2}px))`,
  };
});

/* ------------------------------------------------------------------ */
/* the dots' keyboard                                                  */
/* ------------------------------------------------------------------ */

/** Which dot of a bar is the tab stop; one per card, so each bar is one stop. */
const carets = ref<Record<string, number>>({});

/** The dot index a bar currently exposes to Tab. */
function caret(card: CardView): number {
  return carets.value[card.key] ?? 0;
}

/** Moves a bar's tab stop onto the dot the reader is on. */
function setCaret(card: CardView, index: number): void {
  carets.value = { ...carets.value, [card.key]: index };
}

/**
 * Arrow keys walk the dots, Home/End jump to the ends.
 *
 * The handler sits on the bar, not on each dot, because the roving `tabindex`
 * leaves exactly one dot focusable: a per-dot handler would stop firing the
 * moment focus sat on a `tabindex="-1"` dot.
 */
function onDotsKeydown(event: KeyboardEvent, card: CardView): void {
  const bar = event.currentTarget;
  if (!(bar instanceof HTMLElement)) return;
  const dots = Array.from(bar.querySelectorAll<HTMLElement>("[data-dot]"));
  if (dots.length === 0) return;
  const at = dots.indexOf(document.activeElement as HTMLElement);
  let next: number;
  switch (event.key) {
    case "ArrowRight":
      next = at < 0 ? 0 : (at + 1) % dots.length;
      break;
    case "ArrowLeft":
      next = at <= 0 ? dots.length - 1 : at - 1;
      break;
    case "Home":
      next = 0;
      break;
    case "End":
      next = dots.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  setCaret(card, next);
  dots[next].focus();
}

/* ------------------------------------------------------------------ */
/* the clock and the pointer                                           */
/* ------------------------------------------------------------------ */

/** Escape closes the popover from anywhere, including a pointer-only hover. */
function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape" && openTip.value !== null) close();
}

function onScroll(): void {
  reposition();
}

onMounted(() => {
  document.addEventListener("keydown", onKeydown);
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", reposition);
});

onBeforeUnmount(() => {
  document.removeEventListener("keydown", onKeydown);
  window.removeEventListener("scroll", onScroll);
  window.removeEventListener("resize", reposition);
});
</script>

<style scoped>
/* The board is the page's body, not a panel of its own: the page owns the
   surface, so this section brings no second fill, no second shadow and no
   radius - only the rows it draws. */
.sif {
  min-width: 0;
}

.sif-group + .sif-group {
  margin-top: var(--space-4);
}

/* The project heading is the board's header, pinned under the top bar while its
   own rows scroll past, so the answer to "which project is this spec from"
   never leaves the screen. Its fill is the panel's own, because rows pass
   underneath it. */
.sif-group__head {
  position: sticky;
  top: var(--top-bar-h);
  z-index: 1;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  margin: 0;
  padding: var(--space-2) 0 var(--space-1);
  border-bottom: 1px solid var(--line-soft);
  background: var(--panel);
  color: var(--text);
  font-size: var(--type-micro-size);
  font-weight: 600;
  line-height: var(--type-micro-line);
  letter-spacing: 0.06em;
  text-transform: uppercase;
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

/* A spec is a row, not a card: fifteen cards are a wall, fifteen rows are a
   list. The rows share one hairline and one hover wash. */
.sif-rows {
  margin: 0;
  padding: 0;
  list-style: none;
}

.sif-row {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2) var(--space-2) var(--space-2) 0;
  border-bottom: 1px solid var(--line-soft);
  border-radius: var(--r-xs);
  transition: background-color var(--dur-fast) var(--ease-out);
}

.sif-row:last-child {
  border-bottom: 0;
}

@media (hover: hover) and (pointer: fine) {
  .sif-row:hover {
    background: rgba(255, 255, 255, 0.025);
  }
}

/* The name and its way into the journal share the row's first line: name left,
   link right, so the row gains a destination without gaining a line. */
.sif-row__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-3);
  min-width: 0;
}

/* The name is the row's title: one step above the body face and one weight above
   every other word on the line, so a scan reads names, not numbers. */
.sif-row__spec {
  flex: 1 1 auto;
  min-width: 0;
  margin: 0;
  color: var(--ink);
  font-size: var(--type-body-size);
  font-weight: 600;
  line-height: var(--type-panel-line);
  overflow-wrap: anywhere;
}

/* The row's one action: the journal, already filtered to this spec. It sits on
   the name's line so every row keeps its height, and it is quieter than the name
   - a way out of the row, not a second title. The global `a` style keeps the
   hairline underline, which is what marks it as a link without a colour. */
.sif-row__ledger {
  flex: 0 0 auto;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  white-space: nowrap;
}

/* Who is on the spec: one quiet line under the name, read as supporting detail
   rather than as a second title. It wraps instead of truncating - a run's identity
   chain is long, and half a model name is worse than two lines. */
.sif-row__state {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-2);
  min-width: 0;
  margin: 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.sif-row__worker {
  min-width: 0;
  overflow-wrap: anywhere;
}

/* Both captions are words first and colour second. "Stalled" is the softer fact
   (no run, a stale event); a hang is the one that asks to be acted on, so it takes
   the warning tone the tooltip used to give it. */
.sif-row__stalled {
  color: var(--caution);
}

.sif-row__stuck {
  color: var(--warn);
}

/* The bar and its figures are one line: the dots say how far in work units, the
   numbers say of what. They wrap on a phone, where the figures get their own
   line rather than squeezing the dots into a smear. */
.sif-row__line {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  min-width: 0;
}

.sif-row__bar {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  gap: 5px;
  min-width: 0;
}

/* ---------- the four lifecycle stages: thin markers above the bar ---------- */

/* Four markers, filled to the stage the spec reached: one rail of four equal
   segments, so the row reads as a lifecycle rather than as four more tasks. */
.sif-stages {
  display: flex;
  align-items: stretch;
  gap: 2px;
  width: 96px;
  max-width: 40%;
  height: 3px;
}

.sif-stage {
  flex: 1 1 0;
  min-width: 4px;
  height: 100%;
  border-radius: 1px;
  background: var(--line);
}

.sif-stage[data-state="proven"] {
  background: var(--pos);
}

.sif-stage[data-state="gaps"] {
  background: var(--caution);
}

/* ---------- the dot bar: one dot per task ---------- */

/* `flex-basis: 0` with a 2 px floor keeps a 95-task spec a bar and not a smear;
   a short spec's dots stay a cluster at the left, never a row of beads spread
   over the whole width (the wrapper is capped at its own hit area). */
.sif-dots {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
  min-height: 16px;
}

/* The wrapper is the hover/focus area and the tooltip's DOM parent, so the
   pointer can travel from an 8 px dot into a 300 px popover without the popover
   closing under it. */
.sif-dot-wrap {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1 1 0;
  min-width: 2px;
  max-width: 16px;
  height: 16px;
  cursor: pointer;
}

/* The visual dot: 7 px, centred in a 16 px hit area. `outline` is the state's
   ring, `background` its fill - the two are independent so a blocked dot can be
   hollow and a done one solid. */
.sif-dot {
  display: block;
  width: 100%;
  max-width: 7px;
  min-width: 3px;
  height: 7px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-pill);
  background: transparent;
  box-shadow: inset 0 0 0 1px var(--line-2);
  cursor: pointer;
}

/* Not started: the thin outline the bar rests in. */
.sif-dot[data-state="open"] {
  box-shadow: inset 0 0 0 1px var(--line-2);
}

/* Done: filled, in the "done" green the rest of the board uses for finished. */
.sif-dot[data-state="done"] {
  background: var(--pos);
  box-shadow: none;
}

/* In progress: filled in the info blue, with the running highlight the brief
   asks for. Deliberately not the lime accent - lime against the done green is
   two greens at a glance, and the one distinction this bar exists for is
   "finished" against "being worked on right now". */
.sif-dot[data-state="active"] {
  background: var(--info);
  box-shadow: none;
  animation: sif-run 2s var(--ease-in-out) infinite;
}

@keyframes sif-run {
  0%,
  100% {
    box-shadow:
      0 0 0 1px rgba(124, 196, 255, 0.65),
      0 0 6px rgba(124, 196, 255, 0.25);
  }
  50% {
    box-shadow:
      0 0 0 1px rgba(124, 196, 255, 0.15),
      0 0 12px rgba(124, 196, 255, 0.55);
  }
}

/* Blocked: a warning ring drawn *outside* the dot, hollow inside - a 2 px inset
   ring on a 7 px dot would read as a solid orange bead. The one state that asks
   to be acted on, so it is also the one state that grows a little. */
.sif-dot[data-state="blocked"] {
  background: transparent;
  box-shadow: 0 0 0 2px var(--warn);
}

/* The block published no task rows at all: one hollow slot, never a full bar. */
.sif-dot--blank {
  flex: 1 1 auto;
  width: auto;
  max-width: none;
  height: 6px;
  cursor: default;
  box-shadow: inset 0 0 0 1px var(--line);
}

/* The dots are focusable, so the ring has to outrank the dot's own 6 px: an
   accent outline around the hit area, never a colour change. */
.sif-dot:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}

/* ---------- the figures beside the bar ---------- */

.sif-facts {
  display: flex;
  align-items: baseline;
  flex: 0 0 auto;
  gap: var(--space-1);
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  white-space: nowrap;
}

/* The count is the fact; the separators are the punctuation between facts. */
.sif-facts__count {
  color: var(--text);
}

.sif-facts__sep {
  color: var(--dim);
}

/* A gate without evidence is dimmer still; a gate that does not approve is the
   caution tone, and a passed one text. Colour repeats the word, never replaces
   it. */
.sif-facts__gate[data-state="missing"] {
  color: var(--dim);
}

.sif-facts__gate[data-state="gaps"] {
  color: var(--caution);
}

.sif-facts__wave {
  color: var(--muted);
}

/* ---------- the tooltip ---------- */

/* A raised plate above the row: the overlay level, its own fill, and enough
   width for a task title to read as a title. `pointer-events: auto` is what
   makes its link clickable at all. */
.sif-tip {
  position: fixed;
  z-index: 40;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-2) var(--space-3);
  background: var(--raised);
  border: 1px solid var(--line-2);
  border-radius: var(--r-sm);
  box-shadow: var(--elevation-2), 0 2px 8px rgba(0, 0, 0, 0.45);
  color: var(--muted);
  font: 400 var(--type-micro-size) / var(--type-micro-line) var(--sans);
  text-align: left;
  white-space: normal;
  cursor: default;
  animation: sif-tip-in 150ms var(--ease-out) both;
}

@keyframes sif-tip-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* The task itself: number and title, in the strongest voice the popover has. */
.sif-tip__head {
  color: var(--ink);
  font-size: var(--type-small-size);
  font-weight: 600;
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

.sif-tip__line {
  overflow-wrap: anywhere;
}

/* The one action of the popover: a link, because a task is a place. */
.sif-tip__link {
  align-self: flex-start;
  margin-top: var(--space-1);
  color: var(--ink);
  text-decoration-color: var(--accent);
}

/* ---------- the cap and the closures ---------- */

.sif-group__more {
  margin-top: var(--space-2);
  height: 24px;
  padding: 0 var(--space-2);
  font-size: var(--type-micro-size);
}

.sif-closed {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  margin-top: var(--space-4);
  padding-top: var(--space-3);
  border-top: 1px solid var(--line-soft);
}

/* A word-like button, not a panel: no fill at rest, the accent only on focus, and
   the count stays readable so a folded history still says how much it holds. */
.sif-closed__head {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  height: auto;
  padding: 0;
  border: 0;
  background: none;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  text-align: left;
  cursor: pointer;
}

@media (hover: hover) and (pointer: fine) {
  .sif-closed__head:hover .sif-closed__cue {
    color: var(--text);
    border-color: var(--line-2);
  }
}

.sif-closed__head:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.sif-closed__count {
  color: var(--text);
}

/* The cue reads as an affordance only: the count is the fact. */
.sif-closed__cue {
  padding: 0 var(--space-2);
  border: 1px solid var(--line-soft);
  border-radius: var(--r-xs);
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: 1.6;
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

/* A phone: the figures take their own line under the bar, which then runs the
   full width of the row. */
@media (max-width: 639px) {
  .sif-row__line {
    flex-wrap: wrap;
    gap: var(--space-1) 0;
  }

  .sif-row__bar {
    flex: 1 1 100%;
  }

  .sif-dots {
    gap: 1px;
  }

  .sif-stage {
    max-width: 22%;
  }

  .sif-facts {
    flex: 1 1 100%;
  }
}

/* A reader who asked for less motion keeps every state and loses the movement:
   the running dot keeps its fill and its ring, and the popover fades in place. */
@media (prefers-reduced-motion: reduce) {
  .sif-dot[data-state="active"] {
    animation: none;
    box-shadow: 0 0 0 1px rgba(124, 196, 255, 0.45);
  }

  .sif-tip {
    animation-name: sif-tip-fade;
  }

  .sif-row {
    transition: none;
  }
}

@keyframes sif-tip-fade {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}
</style>
