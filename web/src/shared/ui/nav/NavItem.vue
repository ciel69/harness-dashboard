<script setup lang="ts">
// One navigation link: the only place a tab's look is decided.
//
// The component knows nothing about the router: it is handed a `path`, a
// `labelKey` and whether it is the open page, and renders an anchor. That is
// what lets the rail and the strip share it, and it is why the owner test can
// mount it over a made-up list without a router at all.
//
// Two rules live here and nowhere else in the navigation:
//
//   * the label is the catalogue's sentence for `labelKey`, printed as-is;
//   * on the narrow rail (`iconOnly`) the label is still rendered for assistive
//     technology, but visually hidden and repeated on the anchor's `title` - a
//     link that shows only a glyph must still say where it goes.
//
// The icon slot is optional: a page without one keeps its initial, so a new
// page slice never has to ship a glyph to appear in the rail.

import { computed } from "vue";

import { t } from "@/shared/i18n";
const props = withDefaults(
  defineProps<{
    /** The link target: the tab's path, params already dropped. */
    path: string;
    /** The i18n key of the label. */
    labelKey: string;
    /** Whether this item is the open page. */
    active?: boolean;
    /** Whether the rail is showing icons only (1080-1279 px). */
    iconOnly?: boolean;
    /** The panel an item controls, for the tab role. */
    controls?: string;
    /** The item's id, so the panel can name its label. */
    itemId?: string;
  }>(),
  { active: false, iconOnly: false, controls: undefined, itemId: undefined },
);

const label = computed(() => t(props.labelKey));
/** The initial, for a page that ships no icon: never an empty box. */
const initial = computed(() => label.value.trim().charAt(0).toLocaleUpperCase());
</script>

<template>
  <a
    class="nav-item"
    :href="`#${path}`"
    :id="itemId"
    role="tab"
    :aria-selected="active ? 'true' : 'false'"
    :aria-controls="controls"
    :title="iconOnly ? label : undefined"
    :data-icon-only="iconOnly ? 'true' : undefined"
  >
    <span class="nav-item__icon" aria-hidden="true">
      <slot name="icon">{{ initial }}</slot>
    </span>
    <span class="nav-item__label">{{ label }}</span>
  </a>
</template>
