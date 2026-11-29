<script setup lang="ts">
// The application shell: the chrome every view shares, and nothing else.
//
// **The grid.** Two columns - the rail and everything else - with the header,
// the status strip and the page stacked in the right column (design.md
// "Каркас и сетка"). Below 1080 px the rail is replaced by a horizontal strip
// inside that column, and the grid collapses to one column; both navigations
// are always mounted and CSS decides which one is visible, which is what lets
// the owner test see both without emulating a media query.
//
// **What the shell knows about the board** is exactly what its own chrome needs:
//
//   * the data's freshness - three states of the transport, one word each, in
//     the header indicator (requirement 3; the rule is `entities/app-state`'s
//     `freshnessState`, the sampling is `useFreshness`);
//   * the source warnings - the union of the subscribed blocks' own, level
//     `warn` (requirement 2.2), first four spelled out and a count for the
//     rest;
//   * the build - `summary.build.status !== 'ok'` names the command that fixes
//     it, at level `error` (requirement 2.2).
//
// An informational message never enters the strip: the boot-stale case moved
// into the indicator's own hook (requirement 2.1), and the strip is absent, not
// empty, when it has nothing to say (requirement 2.3).
//
// **Every page's data comes from `/api/live`.** A page slice declares the block
// ids it draws from in `route.blocks`; this shell subscribes `meta.shell` plus
// those ids through `useLiveBlocks`, and the route's frames reach the store.
// `blocks: []` is a page whose data is `/api/otel/*`: `meta.shell` only.
//
// **The page's name** is an `h2[data-view-title]` drawn here, above the view
// (requirement 1.3). There is no `h1` in the markup: the application's name
// lives in `document.title` and in the header's `aria-label`.

import { computed, onMounted, toRef, watch } from "vue";
import { useRoute } from "vue-router";

import {
  bootStale,
  freshnessState,
  momentStamp,
  useAppState,
} from "@/entities/app-state";
import { LangSwitch } from "@/features/lang-switch";
import { liveIdsFor, useLiveBlocks } from "@/features/live";
import { t } from "@/shared/i18n";
import { NavRail, NavStrip } from "@/shared/ui/nav";
import { StatusStrip, type StatusMessage } from "@/shared/ui/status";
import { TopBar, useFreshness } from "@/shared/ui/top-bar";

import { collectTabs, NAV_GROUPS, pageModules, type PageModules } from "./router";

/** The page slices, collected once per mount from the modules on disk. */
const pages: PageModules = pageModules();

/**
 * The tabs the navigation draws: collected, filtered and grouped by name.
 * `NavEntry.group` is a string on purpose - the navigation is a `shared`
 * component and may not import `PageRoute` from the app layer above it.
 */
const navTabs = collectTabs(pages).map((tab) => ({
  name: tab.name,
  path: tab.path,
  labelKey: tab.labelKey,
  ...(tab.group === undefined ? {} : { group: tab.group }),
}));

/** The one panel the routed view owns; the navigation addresses it. */
const VIEW_ID = "app-view";

const board = useAppState();
const route = useRoute();

/**
 * The open route's own declaration. A route the slices do not know - the
 * catch-all before it resolves - has no name, no caption and no blocks.
 */
function pageOf(name: unknown): { name: string; labelKey: string; blocks: string[] } | null {
  if (typeof name !== "string") return null;
  for (const page of Object.values(pages)) {
    if (page.route.name === name) {
      return { name: page.route.name, labelKey: page.route.labelKey, blocks: page.route.blocks ?? [] };
    }
  }
  return null;
}

const openPage = computed(() => pageOf(route.name));

/** The full id set the open route wants: `meta.shell` plus its own blocks. */
const ids = computed(() => liveIdsFor(openPage.value?.blocks ?? []));

// The socket is created on the first `sync()`, never in setup: no `new
// WebSocket` and no `fetch` happens before the first render commit.
const live = useLiveBlocks(() => ids.value, { immediate: false });

/**
 * The header's indicator. The rule is the entity's; this module supplies the
 * three questions `useFreshness` asks - the socket's answer, the state, the
 * moment's stamp - plus the boot-stale flag the hook carries, each read at the
 * moment of asking, so a frame that just landed is already visible.
 *
 * The state is the transport's and nothing else: an open socket is `live` even
 * while the values on screen are still the boot document's, and `bootStale`
 * marks those values without renaming the connection.
 */
const freshness = useFreshness({
  isOpen: () => live.isOpen(),
  resolve: (socketOpen, elapsedMs) => freshnessState(socketOpen, elapsedMs),
  moment: () => momentStamp(board.boot, board.blockStates, ids.value),
  stale: () => bootStale(board.boot, board.blockStates, ids.value, Date.now()),
});

/** The page's name for the header: the open route's own caption. */
const titleKey = computed(() => openPage.value?.labelKey ?? "app.title");

/** The warnings the chrome lists: the subscribed blocks' own, deduplicated. */
const warningList = computed<unknown[]>(() => board.warnings(ids.value));

/**
 * The payload's own warnings, as the legacy warn banner spelled them: the
 * union of the subscribed blocks' warnings, counted once each, the first four
 * spelled out and the rest as a `... N more` line.
 */
const warningsLine = computed<string | null>(() => {
  const list = warningList.value;
  if (list.length === 0) return null;
  const head = list.slice(0, 4).map((item) => String(item)).join("\n");
  const more = list.length > 4 ? `\n${t("app.more", { n: list.length - 4 })}` : "";
  return t("app.warnBanner", { n: list.length, head, more });
});

/** `summary.build` as a record, or `null` when the board names no build. */
function buildOf(payload: Record<string, unknown> | null): Record<string, unknown> | null {
  if (payload === null) return null;
  const summary = payload["summary"];
  if (summary === null || typeof summary !== "object") return null;
  const build = (summary as Record<string, unknown>)["build"];
  if (build === null || typeof build !== "object") return null;
  return build as Record<string, unknown>;
}

/**
 * The build message, or `null` when the build is `ok`. The legacy rules, kept
 * sentence by sentence: a board that names no build says `missing`, a `stale`
 * build counts its own `changed` files, and before the first block arrives
 * nothing is reported at all.
 */
const buildLine = computed<string | null>(() => {
  const build = buildOf(board.data);
  if (build === null) {
    if (board.data === null) return null;
    return t("build.missing");
  }
  const status = build["status"];
  if (status === "ok") return null;
  if (status === "stale") return t("build.stale", { n: board.asArray(build["changed"]).length });
  return t("build.missing");
});

/**
 * What the strip shows: the build first (an `error`, and it explains why the
 * page is behind), then the warnings. `StatusStrip` keeps that order.
 */
const statusMessages = computed<StatusMessage[]>(() => {
  const messages: StatusMessage[] = [];
  if (buildLine.value !== null) messages.push({ level: "error", text: buildLine.value });
  if (warningsLine.value !== null) messages.push({ level: "warn", text: warningsLine.value });
  return messages;
});

/** The id of the tab that names the current view, for the panel's label. */
const panelLabelledBy = computed(() =>
  route.name === undefined ? undefined : `tab-${String(route.name)}`,
);

/**
 * What the open route does now: subscribe its id set (a no-op difference for
 * the blocks two routes share).
 */
function followRoute(): void {
  if (route.name === undefined) return;
  live.sync();
  // A navigation changes the id set, and so the moment the indicator prints:
  // sample the socket now rather than on the next tick of the clock.
  freshness.refresh();
}

// A navigation is a new id set: the difference is subscribed, the dropped ids
// are unsubscribed. `flush: "post"` is the contract with the first paint; the
// first run is left to `onMounted`, so nothing is asked for before it.
watch(() => route.name, followRoute, { flush: "post" });

// A new value is a new moment: the indicator re-samples as frames land, which
// is what takes `[data-boot-stale]` down on the very first live frame.
watch(toRef(board, "blockStates"), () => freshness.refresh(), { flush: "post" });

onMounted(() => {
  followRoute();
});
</script>

<template>
  <div class="shell" :aria-label="t('app.title')">
    <NavRail :tabs="navTabs" :groups="NAV_GROUPS" :active="String(route.name ?? '')" :controls="VIEW_ID" />

    <div class="shell__main">
      <TopBar :label-key="titleKey" :freshness="freshness.view.value">
        <template #actions>
          <LangSwitch />
        </template>
      </TopBar>

      <NavStrip :tabs="navTabs" :groups="NAV_GROUPS" :active="String(route.name ?? '')" :controls="VIEW_ID" />

      <StatusStrip :messages="statusMessages" />

      <main class="shell__content">
        <RouterView v-slot="{ Component, route: view }">
          <!-- The key is the **page**, not the address. Keying by `view.path`
               re-created this element on every parameter change - selecting a
               task (`/tasks` -> `/tasks/<key>`) tore the whole page down and
               mounted it again, replaying the entrance fade over 498 rows: that
               is the flash a reader sees when opening the detail drawer
               (measured 2026-11-29). A page that must react to its own
               parameters reads them from `useRoute()` (both `tasks` and
               `session` do), so the component can stay. -->
          <div
            :key="String(view.name ?? view.path)"
            :id="VIEW_ID"
            class="view"
            data-enter
            role="tabpanel"
            :aria-labelledby="panelLabelledBy"
          >
            <component :is="Component" v-if="Component" />
          </div>
        </RouterView>
      </main>
    </div>
  </div>
</template>
