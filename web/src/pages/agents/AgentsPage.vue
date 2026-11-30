<!--
  The «Агенты» page (`agents-page` R1-R6): four sections, two blocks, three tabs,
  no arithmetic of its own.

  The sections and the order are the design's and fixed:

    1. «Сейчас работают»    - `agents.presence` → `summary.presence.rows[]`;
    2. «Продуктивность»     - `agents.summary`  → `summary.agents.roles[]`;
    3. «Профили и модели»   - the same roles, the declared model beside the one
                              last used, the profile paths and skills;
    4. «Карта проектов»     - `agents.presence` → `summary.presence.matrix[]`.

  **Three tabs (owner order 2026-11-30).** The four sections used to be one
  column: an ~80-row productivity table with two more blocks under it, and the
  owner could not physically scroll to them. The strip splits the column into
  «Сейчас работают» / «Продуктивность» / «Проекты», one visible at a time, and
  the productivity and project tables now scroll inside their own 60 vh box
  instead of pushing the next block past the fold.

  Three decisions are deliberate:

    * **all three panels stay mounted**, and an inactive one carries the
      `hidden` attribute (the ARIA tabpanel contract: `role="tabpanel"` +
      `aria-labelledby` + `hidden`). Mounting only the active one would re-mount
      a table on every switch and lose its scroll position, and it would make
      the page's own section assertions depend on which tab happened to be
      open. `hidden` is `display: none !important` in `base.css`, so a hidden
      panel is out of the accessibility tree and out of the layout;
    * **the active tab is a URL value** (`#/agents?tab=projects`), read back
      through the router, so a reload and a deep link keep it and back/forward
      move between tabs. The default tab is spelled by *absence* - `#/agents`
      is «Сейчас работают» - so the first tab never doubles the address;
    * **the router is optional.** `useRoute()`/`useRouter()` answer `undefined`
      when nothing provided them, and the page is mounted without a router by
      its own owner test and by any harness that renders a slice alone. There
      the tab state still works; it simply has no URL to live in.

  Keyboard: one tab stop for the strip, arrow keys / Home / End move the
  selection *and* the focus (automatic activation, the WAI-ARIA tabs pattern
  for a three-tab strip of same-page panels), `aria-selected` follows, and the
  focus ring is the design's `--accent` outline, inset so the strip's own
  horizontal scroll cannot clip it.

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

  The page owns the tab composition only; each section owns its sentences, its
  empty state, its number handling and the scrolling of its own table
  (`widgets/agents-presence`, `widgets/agents-productivity`,
  `widgets/agents-projects`).

  Motion: the shell's one page entrance (`.view[data-enter]`, 200 ms ease-out)
  and the tab's own 150 ms colour transition - feedback on the control the
  reader just pressed. The panels themselves do not animate: they are data a
  reader came for, and a section that fades in on every `agents.presence` frame
  would fight the reading of the one row that changed (`design.md`, «данные не
  анимируются»).
-->
<template>
  <div v-if="pending" class="empty-state" data-agents-pending>
    <p>{{ t("agents.page.pending") }}</p>
  </div>

  <div v-else class="agents-page" data-agents-page>
    <div
      ref="tablist"
      class="agents-tabs"
      role="tablist"
      :aria-label="t('agents.page.tabsLabel')"
      data-agents-tabs
      @keydown="onTabKeydown"
    >
      <button
        v-for="tab in TABS"
        :id="`agents-tab-${tab.id}`"
        :key="tab.id"
        type="button"
        role="tab"
        class="agents-tabs__tab"
        :data-tab="tab.id"
        :aria-selected="activeTab === tab.id"
        :aria-controls="`agents-panel-${tab.id}`"
        :tabindex="activeTab === tab.id ? 0 : -1"
        @click="selectTab(tab.id)"
      >
        {{ t(tab.labelKey) }}
      </button>
    </div>

    <div
      id="agents-panel-presence"
      class="agents-tabpanel"
      role="tabpanel"
      aria-labelledby="agents-tab-presence"
      data-agents-panel="presence"
      :hidden="activeTab !== 'presence'"
    >
      <AgentsPresence
        :presence="presenceRaw"
        :state="presenceStatus.phase"
        :error-code="presenceStatus.error?.code ?? null"
      />
    </div>

    <div
      id="agents-panel-productivity"
      class="agents-tabpanel"
      role="tabpanel"
      aria-labelledby="agents-tab-productivity"
      data-agents-panel="productivity"
      :hidden="activeTab !== 'productivity'"
    >
      <AgentsProductivity
        :agents="agentsRaw"
        :state="agentsStatus.phase"
        :error-code="agentsStatus.error?.code ?? null"
      />
    </div>

    <div
      id="agents-panel-projects"
      class="agents-tabpanel"
      role="tabpanel"
      aria-labelledby="agents-tab-projects"
      data-agents-panel="projects"
      :hidden="activeTab !== 'projects'"
    >
      <AgentsProjects
        :matrix="matrixRaw"
        :state="presenceStatus.phase"
        :error-code="presenceStatus.error?.code ?? null"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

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

/** The page's tabs, in the order the strip shows them. */
type AgentTabId = "presence" | "productivity" | "projects";

/** One tab: its identity, and the i18n key of its label. */
interface AgentTab {
  readonly id: AgentTabId;
  readonly labelKey: string;
}

const TABS: readonly AgentTab[] = [
  { id: "presence", labelKey: "agents.page.tab.presence" },
  { id: "productivity", labelKey: "agents.page.tab.productivity" },
  { id: "projects", labelKey: "agents.page.tab.projects" },
] as const;

/** The tab `#/agents` opens, and the one the address omits. */
const DEFAULT_TAB: AgentTabId = "presence";

/** The query parameter the active tab lives in: `#/agents?tab=projects`. */
const TAB_PARAM = "tab";

/** Whether a value is one of the page's tab ids. */
function isTabId(value: unknown): value is AgentTabId {
  return typeof value === "string" && TABS.some((tab) => tab.id === value);
}

/**
 * The tab a `?tab=` value names, or `null` for anything else.
 *
 * A repeated parameter (`?tab=a&tab=b`) reads its first value, the way the
 * router's own `query` normalises it; an unknown id is not a tab, so the page
 * falls back to the default rather than inventing a fourth panel.
 */
function tabFromQuery(value: unknown): AgentTabId | null {
  const raw = Array.isArray(value) ? value[0] : value;
  if (typeof raw !== "string") return null;
  const id = raw.trim().toLowerCase();
  return isTabId(id) ? id : null;
}

/**
 * The router, or `undefined` when the page is mounted without one (the owner
 * test, a slice harness). Both are `inject()`ed values, and `inject` answers
 * `undefined` for a missing provider - the cast is what makes that honest to
 * the type checker, which knows only the provided shape.
 */
const route = useRoute() as ReturnType<typeof useRoute> | undefined;
const router = useRouter() as ReturnType<typeof useRouter> | undefined;

/** The tab the address names, or `null` when it names none. */
const urlTab = computed<AgentTabId | null>(() => tabFromQuery(route?.query[TAB_PARAM]));

/** The tab on screen. The address is the source; this is the local reading of it. */
const activeTab = ref<AgentTabId>(urlTab.value ?? DEFAULT_TAB);

// Back/forward and any other address change move the selection with the URL.
watch(urlTab, (id) => {
  activeTab.value = id ?? DEFAULT_TAB;
});

/** The strip, for the arrow keys' focus move. */
const tablist = ref<HTMLElement | null>(null);

/**
 * Select a tab and put it in the address.
 *
 * `push`, not `replace`: the requirement is that back/forward work, which means
 * a tab the reader visited has to be a history entry. The default tab is
 * written as *absence*, so the strip's first cell never adds `?tab=presence`
 * to a URL that already means it.
 */
function selectTab(id: AgentTabId): void {
  if (activeTab.value === id) return;
  activeTab.value = id;
  if (router === undefined || route === undefined) return;
  const query = { ...route.query };
  if (id === DEFAULT_TAB) delete query[TAB_PARAM];
  else query[TAB_PARAM] = id;
  void router.push({ query });
}

/** Move the focus with the selection (automatic activation). */
function focusTab(id: AgentTabId): void {
  tablist.value?.querySelector<HTMLElement>(`[data-tab="${id}"]`)?.focus();
}

/**
 * Arrow keys, Home and End: the strip's whole keyboard contract.
 *
 * The keys are handled on the tablist rather than on each tab because the
 * roving `tabindex` leaves exactly one tab focusable; a handler per tab would
 * stop firing the moment focus sat on a `tabindex="-1"` cell.
 */
function onTabKeydown(event: KeyboardEvent): void {
  const at = TABS.findIndex((tab) => tab.id === activeTab.value);
  let next: number;
  switch (event.key) {
    case "ArrowRight":
      next = (at + 1) % TABS.length;
      break;
    case "ArrowLeft":
      next = (at - 1 + TABS.length) % TABS.length;
      break;
    case "Home":
      next = 0;
      break;
    case "End":
      next = TABS.length - 1;
      break;
    default:
      return;
  }
  event.preventDefault();
  const id = TABS[next].id;
  selectTab(id);
  focusTab(id);
}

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

/* ---------- the tab strip ---------- */

/* One rule on the field, three cells on it: the same vocabulary as the
 * navigation (`nav.css`) - `--raised` for the selected cell and the one
 * `--accent` bar for the page's single active stop. The strip scrolls sideways
 * rather than shrinking a label to two letters on a 390 px screen. */
.agents-tabs {
  display: flex;
  gap: var(--space-1);
  margin: 0 0 var(--space-4);
  border-bottom: 1px solid var(--line);
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: thin;
  overscroll-behavior-x: contain;
}

.agents-tabs__tab {
  position: relative;
  flex: 0 0 auto;
  height: 36px;
  padding: 0 var(--space-3);
  border: 0;
  border-radius: var(--r-sm) var(--r-sm) 0 0;
  background: transparent;
  color: var(--muted);
  font: 500 13.5px / 1 var(--sans);
  white-space: nowrap;
  cursor: pointer;
  transition:
    color var(--dur-fast) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .agents-tabs__tab:hover {
    color: var(--ink);
    background: rgba(255, 255, 255, 0.03);
  }
}

.agents-tabs__tab[aria-selected="true"] {
  color: var(--ink);
  background: var(--raised);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.05);
}

/* The bar sits on the strip's own rule, one pixel below the cell's box, so the
 * selected tab reads as part of the line rather than floating above it. */
.agents-tabs__tab[aria-selected="true"]::after {
  content: "";
  position: absolute;
  right: 0;
  bottom: -1px;
  left: 0;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: var(--accent);
}

/* Inset, because the strip is an `overflow-x` box: an outset ring would be
 * clipped at the first and the last cell. */
.agents-tabs__tab:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}

.agents-tabpanel {
  min-width: 0;
}

@media (prefers-reduced-motion: reduce) {
  .agents-tabs__tab {
    transition: none;
  }
}
</style>
