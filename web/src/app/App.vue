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
//   * the load-error banner - a failed read is reported over the last good
//     board, never instead of it (`app.loadError`);
//   * the build banner - `summary.build.status !== 'ok'` names the command
//     that fixes it (`build.stale` / `build.missing`), and never blocks the
//     pages: the `<RouterView>` renders whatever the board says;
//   * the source-warnings line - the payload's own `warnings[]`, first four
//     spelled out and a count for the rest, the legacy sentence as is.
//
// Every read of the board goes through the store's guards, so a golden
// payload whose blocks are the `<volatile>` sentinel - or absent, or of the
// wrong type - renders a quiet chrome instead of throwing (Requirement 4.5).
// The status dot, the generated-at stamp and the freshness lines belong to
// the views that own those numbers; the shell does not half-draw them.

import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";

import { useAppState } from "@/entities/app-state";
import { LangSwitch } from "@/features/lang-switch";
import { useRealtime } from "@/features/realtime";
import { t } from "@/shared/i18n";

import { collectTabs, pageModules } from "./router";

/** The tab strip, collected once per mount from the page slices on disk. */
const tabs = collectTabs(pageModules());

/** The one tab panel the routed view owns; the tabs address it. */
const VIEW_ID = "app-view";

const board = useAppState();
const route = useRoute();

/** `/api/state` could not be read: the server's own message, or its status line. */
const loadError = computed(() => board.error);

/** The payload's own warnings, as the legacy warn banner spelled them. */
const warningsLine = computed<string | null>(() => {
  const list = board.asArray(board.data?.warnings);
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
 * `changed` that is not a list counts nothing), and while the first read is
 * still in flight nothing is reported at all.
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

/** The id of the tab that names the current view, for the panel's label. */
const panelLabelledBy = computed(() =>
  route.name === undefined ? undefined : `tab-${String(route.name)}`,
);

// The live channel (`features/realtime` owns the frame-to-read mapping) is an
// enhancement, not a dependency: a host without `EventSource` - a test
// runner, a very old browser - still gets the full board, it just stops
// refreshing on its own. Where a channel exists, it is opened and will be
// closed by the scope's dispose, exactly as the feature's contract says.
if (typeof EventSource !== "undefined") {
  useRealtime(board);
}

onMounted(() => {
  // The shell reads the board once, for every view; the pages read the store.
  void board.loadAll();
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

  <div v-if="loadError" class="banner banner-error">{{ t("app.loadError", { msg: loadError }) }}</div>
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
