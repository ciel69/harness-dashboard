<script setup lang="ts">
// The header: the page's own name, the data's state, and the controls.
//
// Three zones, one grid row (`minmax(0, 1fr) auto auto`), 64 px tall and
// sticky. The title zone is the only one that flexes: a long page name is
// truncated rather than allowed to push the indicator off the right edge.
//
// The title zone opens with the product's mark, then the page's name on the
// mark's baseline (`BrandMark`); the 1 px accent rule under both is the name's
// own `::after`, so the mark sits inside the block that rule belongs to and the
// bar's three zones stay exactly as they were.
//
// The name is an `h2[data-view-title]` and not a heading of the document: the
// document's `h1` left the markup entirely (the application's name lives in
// `document.title` and in the shell's `aria-label`), and the page name is the
// only heading the reader needs on every route.

import { computed } from "vue";

import { t } from "@/shared/i18n";

import BrandMark from "./BrandMark.vue";
import FreshnessBadge from "./FreshnessBadge.vue";
import type { FreshnessView } from "./useFreshness";

const props = withDefaults(
  defineProps<{
    /** The i18n key of the open page's caption. */
    labelKey: string;
    /** The indicator's content, or `null` while it has nothing to say. */
    freshness?: FreshnessView | null;
    /** The header's own accessible name (the application's title). */
    label?: string;
  }>(),
  { freshness: null, label: undefined },
);

const pageTitle = computed(() => t(props.labelKey));
const caption = computed(() => props.label ?? t("app.title"));
</script>

<template>
  <header class="top-bar" :aria-label="caption">
    <div class="top-bar__title">
      <div class="top-bar__brand">
        <BrandMark />
        <h2 class="top-bar__name" data-view-title>{{ pageTitle }}</h2>
      </div>
    </div>
    <div class="top-bar__state">
      <FreshnessBadge v-if="freshness" :view="freshness" />
    </div>
    <div class="top-bar__actions">
      <slot name="actions" />
    </div>
  </header>
</template>
