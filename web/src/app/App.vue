<script setup lang="ts">
// The application shell: the chrome every view shares, and nothing else.
//
// The page it replaces had a fixed skeleton (`index.html`): the top bar, the
// banners, the tab strip, and the view underneath. The Vue client owns those
// bones here, and each view is a page slice rendered through the router -
// `pages/<name>/index.ts` declares itself, `router.ts` collects it, and this
// component never names a page.
//
// What the shell knows about the board is exactly what its own chrome needs:
//
//   * the boot-stale banner - the page was painted from the inlined boot block
//     and the live frames have not caught up yet (`app.bootStale`, with the
//     age); it blocks nothing and comes down on the first live frame of every
//     block the page subscribed to (requirement 4.6);
//   * the build banner - `summary.build.status !== 'ok'` names the command
//     that fixes it (`build.stale` / `build.missing`), and never blocks the
//     pages: the `<RouterView>` renders whatever the board says;
//   * the source-warnings line - the union of the subscribed blocks' own
//     warnings (requirement 5.4), first four spelled out and a count for the
//     rest, the legacy sentence as is.
//
// **Every page's data comes from `/api/live`.** A page slice declares the block
// ids it draws from in `route.blocks` (requirement 5.1); this shell subscribes
// `meta.shell` plus those ids through `useLiveBlocks`, and the route's frames
// reach the store. `blocks: []` is a page whose data is `/api/otel/*`:
// `meta.shell` only (requirement 5.7). There is no snapshot read and no second
// channel: one socket, the open route's id set, nothing else.
//
// Every read of the board goes through the store's guards, so a golden
// payload whose blocks are the `<volatile>` sentinel - or absent, or of the
// wrong type - renders a quiet chrome instead of throwing (Requirement 4.5).
// The status dot, the generated-at stamp and the freshness lines belong to
// the views that own those numbers; the shell does not half-draw them.

import { computed, onMounted, watch } from "vue";
import { useRoute } from "vue-router";

import { bootAgeMs, bootStale, useAppState } from "@/entities/app-state";
import { LangSwitch } from "@/features/lang-switch";
import { liveIdsFor, useLiveBlocks } from "@/features/live";
import { t } from "@/shared/i18n";

import { collectTabs, pageModules, type PageModules } from "./router";

/** The tab strip, collected once per mount from the page slices on disk. */
const pages: PageModules = pageModules();
const tabs = collectTabs(pages);

/** The one tab panel the routed view owns; the tabs address it. */
const VIEW_ID = "app-view";

const board = useAppState();
const route = useRoute();

/**
 * The blocks the open route declares: `route.blocks` is the page slice's own
 * statement (requirement 5.1), carried on the route record nothing else reads.
 * A page that declares none draws no board data - it is treated as `[]`, the
 * same as a `/api/otel/*` page.
 */
function blocksOf(name: unknown): string[] {
  if (typeof name !== "string") return [];
  for (const page of Object.values(pages)) {
    if (page.route.name === name) return page.route.blocks ?? [];
  }
  return [];
}

const routeBlocks = computed(() => blocksOf(route.name));
/** The full id set the open route wants: `meta.shell` plus its own blocks. */
const ids = computed(() => liveIdsFor(routeBlocks.value));

// The socket is created on the first `sync()`, never in setup: the contract is
// that no `new WebSocket` - and no `fetch` - happens before the first render
// commit (requirement 4.5). `immediate: false` holds it back; `onMounted` below
// is where the first commit has happened (`main.ts` mounts after the boot).
const live = useLiveBlocks(() => ids.value, { immediate: false });

/** The warnings the chrome lists: the subscribed blocks' own, deduplicated. */
const warningList = computed<unknown[]>(() => board.warnings(ids.value));

/**
 * The payload's own warnings, as the legacy warn banner spelled them
 * (requirement 5.4): the union of the subscribed blocks' warnings, counted
 * once each, the first four spelled out and the rest as a `… N more` line.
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
 * The build banner: the command that fixes it, or `null` when the build is
 * `ok`. The legacy rules, kept sentence by sentence - a board that names no
 * build says `missing`, a `stale` build counts its own `changed` files (a
 * `changed` that is not a list counts nothing), and before the first block
 * arrives nothing is reported at all.
 */
const buildBanner = computed<string | null>(() => {
  const build = buildOf(board.data);
  if (build === null) {
    // No payload yet: keep the banner hidden, as the legacy page did before
    // its first read. A payload with no build block is a `missing` build.
    if (board.data === null) return null;
    return t("build.missing");
  }
  const status = build["status"];
  if (status === "ok") return null;
  if (status === "stale") return t("build.stale", { n: board.asArray(build["changed"]).length });
  return t("build.missing");
});

/**
 * The boot-stale line: shown while the inlined boot block is older than the
 * server's own 300 s mark, or while a block the page subscribed to is still the
 * boot version the server flagged stale (requirement 4.6). It blocks nothing -
 * the pages draw from whatever the store holds - and it comes down as the live
 * frames replace each block.
 */
const bootStaleLine = computed<string | null>(() => {
  const boot = board.boot;
  const states = board.blockStates;
  const order = ids.value;
  const now = Date.now();
  if (!bootStale(boot, states, order, now)) return null;
  const seconds = Math.round(bootAgeMs(boot?.builtAt ?? "", now) / 1000);
  return t("app.bootStale", { age: Number.isFinite(seconds) ? seconds : 0 });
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
  // The router resolves its first route asynchronously (`main.ts` mounts after
  // `isReady`), so an unresolved name has no id set yet - nothing is
  // subscribed on a guess.
  if (route.name === undefined) return;
  live.sync();
}

// A navigation is a new id set: the difference is subscribed, the dropped ids
// are unsubscribed. `flush: "post"` is the contract with the first paint: the
// route's frames are asked for only after its render has committed
// (requirement 4.5 - no socket before paint). The first run is left to
// `onMounted`, so no request or socket precedes it.
watch(() => route.name, followRoute, { flush: "post" });

onMounted(() => {
  // The first commit has happened (the boot block was applied before mount):
  // only now does the page's data start arriving.
  followRoute();
});
</script>

<template>
  <header class="topbar">
    <div class="brand">
      <h1>{{ t("app.title") }}</h1>
    </div>
    <div class="top-actions">
      <LangSwitch />
    </div>
  </header>

  <div v-if="bootStaleLine" class="banner banner-warn" data-boot-stale>{{ bootStaleLine }}</div>
  <div v-if="warningsLine" class="banner banner-warn">{{ warningsLine }}</div>
  <div v-if="buildBanner" class="banner banner-warn">{{ buildBanner }}</div>

  <nav v-if="tabs.length" class="tabs" role="tablist" :aria-label="t('app.views')">
    <RouterLink
      v-for="tab in tabs"
      :id="`tab-${tab.name}`"
      :key="tab.name"
      :to="tab.path"
      role="tab"
      :aria-selected="route.name === tab.name ? 'true' : 'false'"
      :aria-controls="VIEW_ID"
    >
      {{ t(tab.labelKey) }}
    </RouterLink>
  </nav>

  <main>
    <RouterView v-slot="{ Component, route: view }">
      <div :key="view.path" :id="VIEW_ID" class="view" role="tabpanel" :aria-labelledby="panelLabelledBy">
        <component :is="Component" v-if="Component" />
      </div>
    </RouterView>
  </main>
</template>
