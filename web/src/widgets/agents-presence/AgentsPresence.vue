<!--
  «Сейчас работают» (`agents-page` R2.1-R2.3, D-2; `harness-in-vm` R4.3/R4.6):
  who works now, read as a table - from the presence snapshot when the block
  carries one, from the journal's sessions when it does not.

  **Two row shapes, one table.** In the container mode the block's rows are the
  presence snapshot's terminals: a handle, a title, `ageSeconds`, and the
  block's own `confirmed`/`dispatchKnown` verdicts. In the host mode they are
  journal sessions, exactly as before. The reader classifies each row by the
  snapshot's `confirmed` field, so it prints whichever shape it was given; the
  table's mechanics (sticky head, one scroll port, `aria-setsize`/
  `aria-posinset`, the virtual window) are written once, over one list.

  **Three states, and the third is the one that used to lie (R4.3).**
  `confirmed: true` is a terminal the block can vouch for: the word
  «подтверждён», in the agreement green, and nothing else on the row needs a
  mark. `confirmed: false` is a snapshot older than the TTL: the row carries the
  badge **«не подтверждено»**, its `ageSeconds` is labelled «нет данных N мин»,
  and no element of that row may look alive - green is painted by
  `data-live="true"` alone, which an unconfirmed row never carries, and nothing
  here pulses. An empty block **with no snapshot at all** is «присутствие не
  настроено», not «агентов нет»: nobody has pushed anything, so nothing was
  observed. An empty snapshot that *was* read is «снимок пуст» - a different
  sentence for a different fact - and a journal list that answered with no row
  is «журнал пуст», because that list was read and the answer was "no session".

  **A dispatch is a link only when the journal confirmed it (R4.6).** The
  terminal's detail line names the dispatch the snapshot pushed; the id becomes
  an anchor only when `dispatchKnown` is `true` *and* the stack's Grafana
  address is known, so a terminal the journal cannot tie to a dispatch is shown
  without one. `dispatchKnown` is copied from the block, never inferred from the
  id's shape.

  The section draws `summary.presence` and nothing else. It sorts nothing (the
  block's order is age, then agent, then id - R2.7), counts nothing, and never
  decides activity itself: `active`/`confirmed` arrive from the block, where the
  one rule lives (D-2, R4.3). `liveness` is the journal's separate fact and is
  printed beside the label, never instead of it.

  The row is two lines: the table line (**состояние · терминал/агент ·
  источник/проект · возраст**) and a dim detail line (status/handle/dispatch, or
  role, runtime, models, spec/task, journal liveness). The four column labels
  are the vocabulary the owner asked for, and they change with the row shape -
  «Терминал / Источник / Данные» for a snapshot, «Агент / Проект / Возраст» for
  a session - because a header that called a terminal's source a "project" would
  be a word that lies. The age is a column of its own rather than the tail of
  the state phrase: a number a reader compares down the list has to sit at one
  x-position, and every number here goes through the shared formatter.

  An active session reads «работает», an idle one «простаивает», both with the
  age beside them, because a session older than the threshold must stay visible
  with its age - a vanished row reads as "the agent is gone" (R2.3). A missing
  age prints the formatter's dash («— мин») and never a zero or a sentence about
  a fact nobody measured; an unknown agent, role, runtime or model keeps the
  dash too (Requirement 7.1's rule).

  **Scroll and window (owner order 2026-11-30).** The section is its own scroll
  port: `max-height` ~60 vh, `overflow: auto`, and the panel head - title, the
  rule sentence and the column line - is sticky inside it, so a reader always
  knows what the list is while scrolling. Past `VIRTUAL_THRESHOLD` rows only the
  visible window plus `OVERSCAN` rows are in the DOM; a shorter list is drawn
  whole. The block caps the journal list itself, so a cap that reported itself
  prints one note with its numbers through `int`; a snapshot list is not capped
  and carries no such note.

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
    :data-presence-mode="mode"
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
              v-if="state === 'loaded' && caption !== null"
              class="muted"
              data-presence-threshold
            >
              {{ caption }}
            </span>
          </div>
          <p v-if="state === 'loaded' && truncated" class="agents-presence__note" data-presence-truncated>
            {{ truncatedText }}
          </p>
          <div v-if="state === 'loaded' && list.length > 0" class="agents-presence__columns" aria-hidden="true">
            <span
              v-for="(label, at) in columns"
              :key="at"
              :class="{ 'agents-presence__columns-age': at === 3 }"
            >
              {{ label }}
            </span>
          </div>
        </header>

        <template v-if="state === 'loaded'">
          <ul v-if="list.length > 0" class="agents-presence__list" data-presence-rows>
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
              :data-active="isActive(row) ? 'true' : 'false'"
              :data-confirmed="row.terminal === null ? undefined : row.terminal.confirmed ? 'true' : 'false'"
              :data-subagent="row.session?.subagent === true ? 'true' : 'false'"
              :aria-setsize="list.length"
              :aria-posinset="index + 1"
            >
              <span
                class="agents-presence__state"
                data-presence-state-cell
                :data-live="isLive(row) ? 'true' : 'false'"
              >
                <span
                  v-if="row.terminal !== null && row.terminal.confirmed === false"
                  class="agents-presence__badge"
                  data-presence-badge
                  >{{ t("agents.presence.unconfirmed") }}</span
                >
                <template v-else>{{ stateWordOf(row) }}</template>
              </span>
              <span
                class="agents-presence__agent"
                data-presence-agent
                :title="titleOf(row) !== DASH ? titleOf(row) : undefined"
                >{{ titleOf(row) }}</span
              >
              <span class="agents-presence__repo" data-presence-repo :title="sourceOf(row) !== DASH ? sourceOf(row) : undefined">
                {{ sourceOf(row) }}</span
              >
              <span class="agents-presence__age" data-presence-age>{{ ageTextOf(row) }}</span>
              <p class="agents-presence__meta" :title="metaTitleOf(row)">
                <template v-for="(segment, at) in metaOf(row)" :key="segment.key">
                  <span v-if="at > 0" class="agents-presence__sep" aria-hidden="true">·</span>
                  <a
                    v-if="segment.href !== undefined"
                    class="agents-presence__dispatch"
                    data-presence-dispatch
                    :href="segment.href"
                    :title="segment.title"
                    target="_blank"
                    rel="noopener"
                    >{{ segment.text }}</a
                  ><span v-else-if="segment.key === 'subagent'" class="agents-presence__flag" data-presence-subagent>{{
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
              v-if="virtual && end < list.length"
              class="agents-presence__spacer"
              aria-hidden="true"
              :style="{ height: `${(list.length - end) * ROW_HEIGHT}px` }"
            />
          </ul>
          <p v-else class="empty-cell" data-presence-empty>{{ emptyText }}</p>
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
      v-if="state === 'loaded' && list.length > 0"
      class="caption agents-presence__hint"
      data-presence-hint
    >
      {{ t("agents.presence.scrollHint") }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { exploreUrl, useGrafanaBase } from "@/entities/grafana-link";
import { registerMessages, t } from "@/shared/i18n";
import { DASH, int, num } from "@/shared/lib";
import { BlockError, EmptyState, type BlockPhase } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import {
  presenceViewOf,
  traceQlByDispatch,
  workLabelOf,
  type PresenceRowView,
  type TerminalRowView,
} from "./model/presence";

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

/**
 * Which table the block's answer calls for.
 *
 * `terminals` - the presence snapshot (container mode): the block sent the
 * snapshot's rows, so the panel prints them, with the block's own `confirmed`
 * verdict. `sessions` - the host mode's journal sessions, unchanged. `empty` -
 * the block answered with neither, and the sentence below says which silence
 * that is.
 */
type PresenceMode = "terminals" | "sessions" | "empty";

/**
 * One row of the table, whichever shape it came in.
 *
 * One list, one window, one scroll port: the two row shapes are drawn by the
 * same `<li>`, so the table's mechanics (sticky head, `aria-setsize`/
 * `aria-posinset`, the virtual window) are written once. `terminal` and
 * `session` are mutually exclusive by construction.
 */
interface PresenceListRow {
  terminal: TerminalRowView | null;
  session: PresenceRowView | null;
}

const mode = computed<PresenceMode>(() => {
  if (view.value.terminals.length > 0) return "terminals";
  if (view.value.rows.length > 0) return "sessions";
  return "empty";
});

const list = computed<PresenceListRow[]>(() =>
  mode.value === "terminals"
    ? view.value.terminals.map((terminal) => ({ terminal, session: null }))
    : view.value.rows.map((session) => ({ terminal: null, session })),
);

const threshold = computed<number | null>(() => view.value.thresholdMinutes);
const truncated = computed<boolean>(() => view.value.truncated && mode.value === "sessions");

/**
 * The caption beside the title: the rule this table applies.
 *
 * Sessions are judged by the last event's age, so the block's threshold is the
 * sentence. Terminals are judged by the snapshot's age, so the block's TTL is -
 * and a block that states no TTL gets no caption rather than an invented one.
 */
const caption = computed<string | null>(() => {
  if (props.state !== "loaded") return null;
  if (mode.value === "terminals") {
    const ttl = view.value.ttlSeconds;
    return ttl === null ? null : t("agents.presence.ttl", { n: num(ttl / 60, 0) });
  }
  return threshold.value === null
    ? null
    : t("agents.presence.threshold", { n: int(threshold.value) });
});

/**
 * The column vocabulary: sessions name what a journal row holds, terminals name
 * what a snapshot row holds. Four cells in both, so the grid never changes.
 */
const columns = computed<string[]>(() =>
  mode.value === "terminals"
    ? [
        t("agents.presence.colState"),
        t("agents.presence.colTerminal"),
        t("agents.presence.colSource"),
        t("agents.presence.colData"),
      ]
    : [
        t("agents.presence.colState"),
        t("agents.presence.colAgent"),
        t("agents.presence.colProject"),
        t("agents.presence.colAge"),
      ],
);

/**
 * The empty sentence, and the whole third state of R4.3.
 *
 * Three different silences, three different sentences. A snapshot that was read
 * and named nobody is «снимок пуст». A journal list that answered with no row is
 * «журнал пуст» - it was read, and the answer was "no session". A block that
 * carries neither a snapshot nor a journal answer is «присутствие не
 * настроено»: nobody has pushed anything, so nothing was observed. Reading the
 * third as either of the first two would claim the harness looked into an empty
 * room it never looked into.
 */
const emptyText = computed<string>(() => {
  if (view.value.snapshotPresent) return t("agents.presence.snapshotEmpty");
  if (view.value.journalAnswered) return t("agents.presence.empty");
  return t("agents.presence.notConfigured");
});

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

const virtual = computed(() => list.value.length > VIRTUAL_THRESHOLD);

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
  Math.max(0, headHeight.value + list.value.length * ROW_HEIGHT - viewport.value),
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
        list.value.length,
        Math.ceil((rowOffset.value + viewport.value) / ROW_HEIGHT) + OVERSCAN,
      )
    : list.value.length,
);

/**
 * The rows to draw, each with its index in the block's own list: in the window
 * it is the loop's position *plus* `start`, and that absolute number is what
 * `aria-posinset` has to print.
 */
const windowRows = computed(() =>
  list.value.slice(start.value, end.value).map((row, at) => ({ row, index: start.value + at })),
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
  return total !== null && total > view.value.rows.length
    ? t("agents.presence.truncatedTotal", {
        shown: int(view.value.rows.length),
        total: int(total),
      })
    : t("agents.presence.truncated");
});

/** Whether the row's block calls it alive - the one fact the green repeats. */
function isLive(row: PresenceListRow): boolean {
  if (row.terminal !== null) return row.terminal.confirmed;
  return row.session?.active === true;
}

/** Whether the session row is the block's active one (the sessions table only). */
function isActive(row: PresenceListRow): boolean {
  return row.session?.active === true;
}

/**
 * The state word: the only place a threshold reaches the page.
 *
 * It never swaps the number for a sentence - the age is its own column, and a
 * row whose age is unknown prints the formatter's dash there, because that
 * sentence would claim something the block never measured (R2.1, R6.2). A
 * terminal is worded by the snapshot's own verdict: «подтверждён» is the block
 * saying "this terminal was named within the TTL"; an unconfirmed one is a badge
 * in the template, never a word that could be mistaken for a live status.
 */
function stateWordOf(row: PresenceListRow): string {
  if (row.terminal !== null) return t("agents.presence.confirmed");
  return row.session?.active === true
    ? t("agents.presence.stateWorking")
    : t("agents.presence.stateIdle");
}

/** The agent cell: a session's agent, or the terminal's own title. */
function titleOf(row: PresenceListRow): string {
  if (row.terminal !== null) return row.terminal.title ?? row.terminal.handle ?? DASH;
  return row.session?.agent ?? DASH;
}

/** The project cell: a session's repo, or the source that pushed the snapshot. */
function sourceOf(row: PresenceListRow): string {
  if (row.terminal !== null) return row.terminal.source ?? DASH;
  const repo = row.session?.repo ?? "";
  return repo === "" ? DASH : repo;
}

/**
 * The age column: minutes through the formatter, or its dash.
 *
 * A terminal's age is the snapshot's - whole seconds, floored to minutes, so
 * `ageSeconds: 3600` reads «60 мин». Unconfirmed rows carry the design's own
 * wording («нет данных 14 мин»): the number is still the fact, and the word in
 * front of it is the reason it proves nothing.
 */
function ageTextOf(row: PresenceListRow): string {
  if (row.terminal !== null) {
    const minutes =
      row.terminal.ageSeconds === null ? null : Math.floor(row.terminal.ageSeconds / 60);
    return row.terminal.confirmed
      ? t("agents.presence.age", { n: num(minutes, 0) })
      : t("agents.presence.ageStale", { n: num(minutes, 0) });
  }
  return t("agents.presence.age", { n: num(row.session?.ageMinutes ?? null, 0) });
}

/** One detail-line segment: a key for the class, the text, and an optional link. */
interface DetailSegment {
  key: string;
  text: string;
  href?: string;
  title?: string;
}

/** The store's Grafana address, asked once; `null` means no dispatch link. */
const grafanaBase = useGrafanaBase();

/**
 * The dispatch's trace link, only for a dispatch the journal confirmed.
 *
 * R4.6: a terminal whose `dispatchKnown` is `false` is shown **without** a
 * dispatch, so the id the snapshot pushed is never turned into a link here -
 * the block's verdict is the only permission this code has. A known dispatch
 * opens its spans in Tempo, the same destination the rest of the board uses for
 * a dispatch (`app/grafana-links.ts`'s legacy builder).
 */
function dispatchHrefOf(terminal: TerminalRowView): string | undefined {
  const base = grafanaBase.value;
  if (!terminal.dispatchKnown || terminal.dispatchId === null || base === null) return undefined;
  return exploreUrl(base, { datasource: "tempo", expr: traceQlByDispatch(terminal.dispatchId) });
}

/** The terminal's detail line: its status, handle and confirmed dispatch. */
function terminalMetaOf(terminal: TerminalRowView): DetailSegment[] {
  const segments: DetailSegment[] = [
    { key: "status", text: terminal.status ?? DASH },
    { key: "handle", text: terminal.handle ?? DASH },
  ];
  if (terminal.dispatchKnown && terminal.dispatchId !== null) {
    segments.push({
      key: "dispatch",
      text: t("agents.presence.dispatch", { id: terminal.dispatchId }),
      href: dispatchHrefOf(terminal),
      title: t("agents.presence.traceTitle"),
    });
  }
  return segments;
}

/**
 * The dim detail line, one segment per fact, in the design's own order: the
 * subagent mark first (it changes what the agent word means), then role,
 * runtime, models, spec/task, and the journal's liveness last - a fact beside
 * the label, never the label itself. A terminal's line is its own three facts.
 */
function metaOf(row: PresenceListRow): DetailSegment[] {
  if (row.terminal !== null) return terminalMetaOf(row.terminal);
  const session = row.session;
  if (session === null) return [];
  const segments: DetailSegment[] = [];
  if (session.subagent) {
    segments.push({
      key: "subagent",
      text: t("agents.presence.subagent", { parent: session.parentSessionId ?? DASH }),
    });
  }
  segments.push({ key: "role", text: session.role ?? DASH });
  segments.push({ key: "runtime", text: session.runtime ?? DASH });
  segments.push({
    key: "models",
    text: session.models.length > 0 ? session.models.join(", ") : DASH,
  });
  segments.push({ key: "work", text: workLabelOf(session) ?? DASH });
  if (session.liveness !== null) {
    segments.push({
      key: "liveness",
      text: t("agents.presence.liveness", { value: session.liveness }),
    });
  }
  return segments;
}

/** The detail line's whole sentence, for the hover a one-line row ellipsizes. */
function metaTitleOf(row: PresenceListRow): string {
  return metaOf(row)
    .map((segment) => segment.text)
    .join(" · ");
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

/* A snapshot row carries a badge and a labelled age («не подтверждено», «нет
 * данных 1 440 мин»), which the sessions grid would clip: 7 rem holds the state
 * word but not the pill, and 5 rem cuts the age in the middle of its number.
 * The terminal grid gives both their width and lets the title take the rest;
 * the inner box keeps the same 33 rem floor, so a phone scrolls the table
 * sideways exactly as it already did. */
.agents-presence[data-presence-mode="terminals"] .agents-presence__columns,
.agents-presence[data-presence-mode="terminals"] .agents-presence__row {
  grid-template-columns: 9rem minmax(0, 1fr) minmax(4rem, 7rem) 9.5rem;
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

/* The state word carries the meaning; the colour only repeats it. `data-live`
 * is the block's verdict, and it is the *only* thing that paints the cell green:
 * a terminal with `confirmed: false` and a session with `active: false` both
 * carry `data-live="false"`, so an unconfirmed row cannot look alive through a
 * stray class. It reads at the small step, not the micro one: it is the first
 * thing the eye lands on in the row, and a 11 px word in a 4-column table is a
 * whisper. */
.agents-presence__state {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--type-small-size);
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--muted);
}

.agents-presence__state[data-live="true"] {
  color: var(--pos);
}

/* «Не подтверждено» is a badge, not a status word: a hairline pill at the micro
 * step, in the muted ink, so it reads as a mark on the row rather than as one
 * more value in the column. No fill, no green - nothing on an unconfirmed row
 * may look alive (R4.3). */
.agents-presence__badge {
  display: inline-block;
  padding: 0 var(--space-2);
  border: 1px solid var(--line-2);
  border-radius: var(--r-pill);
  color: var(--muted);
  font-size: var(--type-micro-size);
  font-weight: 600;
  line-height: 18px;
  letter-spacing: 0.02em;
  vertical-align: 1px;
}

/* The dispatch, when the journal confirmed it: a link into its trace. It sits
 * quiet inside the dim detail line - the row's identity is the title above -
 * and the accent underline is what says it is a way out. */
.agents-presence__dispatch {
  color: var(--muted);
  text-decoration-color: var(--accent);
}

@media (hover: hover) and (pointer: fine) {
  .agents-presence__dispatch:hover {
    color: var(--text);
  }
}

.agents-presence__dispatch:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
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

/* ---------- the narrow terminal table ---------- */

/* A phone has no room for four terminal columns: the state pill needs ~8 rem and
 * the labelled age another ~8, and what is left of a 390 px table for a title is
 * five characters. So the row folds into two lines - the title leads and keeps
 * its agent name, the age sits at the far right, the state and the detail line
 * share the second line - and the source column is dropped with its header: it
 * is the same sender on every row of a normal snapshot, unlike the sessions
 * table's project name, which keeps its four columns and its sideways scroll.
 * The row is still 52 px, so the virtual window's arithmetic is untouched. */
@container (max-width: 35rem) {
  .agents-presence[data-presence-mode="terminals"] .agents-presence__inner {
    min-width: 0;
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__columns {
    display: none;
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__row {
    grid-template-columns: auto minmax(0, 1fr) auto;
    grid-template-areas:
      "agent agent age"
      "state meta meta";
    column-gap: var(--space-2);
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__agent {
    grid-area: agent;
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__age {
    grid-area: age;
    font-size: var(--type-micro-size);
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__state {
    grid-area: state;
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__meta {
    grid-area: meta;
  }

  .agents-presence[data-presence-mode="terminals"] .agents-presence__row .agents-presence__repo {
    display: none;
  }

  /* The table now fits, so the sideways-scroll hint would be a lie. */
  .agents-presence[data-presence-mode="terminals"] .agents-presence__hint {
    display: none;
  }
}

@container (max-width: 35rem) {
  .agents-presence__hint {
    display: block;
  }
}
</style>
