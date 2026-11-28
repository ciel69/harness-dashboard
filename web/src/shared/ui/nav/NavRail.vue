<script setup lang="ts">
// The side navigation: four labelled groups, in the order `NAV_GROUPS` gives.
//
// The composition is computed from `tabs` and nothing else - the caller has
// already dropped the hidden and redirected pages (`collectTabs`), so this
// component never asks the router a question. Two shapes come out of the same
// list:
//
//   * a tab whose `group` names a known group goes inside that group;
//   * a tab without a group (an old slice that never declared one) is drawn
//     after the groups, on its own - legal, just not filed.
//
// At 1080-1279 px the rail stays but narrows to 56 px. The label is CSS-hidden
// there (`data-icon-only` on the anchor); the anchor keeps its `title`, so the
// glyph is never the only thing naming the page.

import { computed } from "vue";

import { t } from "@/shared/i18n";

import NavGroup from "./NavGroup.vue";
import NavItem from "./NavItem.vue";
import type { NavEntry, NavGroupSpec } from "./types";

const props = withDefaults(
  defineProps<{
    /** The tabs to draw, already filtered by `collectTabs`. */
    tabs: NavEntry[];
    /** The groups, in order; `NAV_GROUPS` from the app layer. */
    groups: readonly NavGroupSpec[];
    /** The open page's name, or `undefined` before the first route resolves. */
    active?: string | undefined;
    /** The panel the items address. */
    controls?: string;
    /** The navigation's own accessible name. */
    label?: string;
  }>(),
  { active: undefined, controls: undefined, label: undefined },
);

interface Drawer {
  group: NavGroupSpec | null;
  items: NavEntry[];
}

/**
 * The groups, then one drawer per ungrouped run. An ungrouped tab opens its
 * own drawer adjacent to the previous ungrouped one, so the tail stays one
 * block rather than one section per item.
 */
const drawers = computed<Drawer[]>(() => {
  const known = new Set(props.groups.map((group) => group.key));
  const out: Drawer[] = props.groups.map((group) => ({ group, items: [] }));
  const byKey = new Map(out.map((drawer) => [drawer.group?.key, drawer]));
  let loose: Drawer | null = null;
  for (const tab of props.tabs) {
    const placed = tab.group === undefined ? undefined : byKey.get(tab.group);
    if (placed !== undefined && tab.group !== undefined && known.has(tab.group)) {
      placed.items.push(tab);
      continue;
    }
    if (loose === null) {
      loose = { group: null, items: [] };
      out.push(loose);
    }
    loose.items.push(tab);
  }
  // An empty group draws nothing at all: a caption over no links is noise.
  return out.filter((drawer) => drawer.items.length > 0);
});

const caption = computed(() => props.label ?? t("nav.menu"));
</script>

<template>
  <aside class="nav-rail" :aria-label="caption">
    <nav class="nav-rail__inner" role="tablist" :aria-label="caption" aria-orientation="vertical">
      <NavGroup v-for="(drawer, index) in drawers" :key="drawer.group?.key ?? `loose-${index}`" :label-key="drawer.group?.labelKey">
        <NavItem
          v-for="tab in drawer.items"
          :key="tab.name"
          :path="tab.path"
          :label-key="tab.labelKey"
          :active="active === tab.name"
          :controls="controls"
          :item-id="`tab-${tab.name}`"
          icon-only
        />
      </NavGroup>
    </nav>
  </aside>
</template>
