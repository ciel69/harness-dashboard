<script setup lang="ts">
// The navigation below 1080 px: the same items, in the same order, as one
// horizontally scrolling strip.
//
// Groups survive as separators, not captions (design.md "Навигация"): four
// captions on a 40 px strip would cost more height than they explain. The
// separator is decorative (`aria-hidden`), so the reading order of the links
// is exactly the rail's; the `title` on each link names the group when the
// strip is read by a mouse.

import { computed } from "vue";

import { t } from "@/shared/i18n";

import NavItem from "./NavItem.vue";
import type { NavEntry, NavGroupSpec } from "./types";

const props = withDefaults(
  defineProps<{
    tabs: NavEntry[];
    groups: readonly NavGroupSpec[];
    active?: string | undefined;
    controls?: string;
    label?: string;
  }>(),
  { active: undefined, controls: undefined, label: undefined },
);

/** The tabs in order, each carrying the group it belongs to (for the title). */
const items = computed(() =>
  props.tabs.map((tab, index) => ({
    tab,
    /** A separator is drawn before every item that opens a new group. */
    startsGroup: index === 0 || props.tabs[index - 1].group !== tab.group,
  })),
);

/** The group's caption, when the item has one: the strip's `title`. */
function groupCaption(group: string | undefined): string | undefined {
  if (group === undefined) return undefined;
  const found = props.groups.find((candidate) => candidate.key === group);
  return found === undefined ? undefined : t(found.labelKey);
}

const caption = computed(() => props.label ?? t("nav.menu"));
</script>

<template>
  <nav class="nav-strip" role="tablist" :aria-label="caption" aria-orientation="horizontal">
    <template v-for="{ tab, startsGroup } in items" :key="tab.name">
      <span v-if="startsGroup && items.length > 1" class="nav-strip__sep" aria-hidden="true" />
      <span class="nav-strip__slot" :title="groupCaption(tab.group)">
        <NavItem
          :path="tab.path"
          :label-key="tab.labelKey"
          :active="active === tab.name"
          :controls="controls"
          :item-id="`tab-${tab.name}`"
        />
      </span>
    </template>
  </nav>
</template>
