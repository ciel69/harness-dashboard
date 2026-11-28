<script setup lang="ts">
// One labelled group of navigation items.
//
// The caption is a `span`, not a heading: it names a run of links, and a
// document whose navigation were a list of headings would read as nine
// sections to a screen reader. The group is a `section` with an `aria-label`,
// so the region is still announced.

import { computed } from "vue";

import { t } from "@/shared/i18n";

const props = defineProps<{
  /** The i18n key of the caption; absent for an ungrouped run of items. */
  labelKey?: string;
}>();

const caption = computed(() => (props.labelKey === undefined ? "" : t(props.labelKey)));
</script>

<template>
  <section class="nav-group" :aria-label="labelKey === undefined ? undefined : caption">
    <span class="nav-group__label" aria-hidden="true">{{ caption }}</span>
    <slot />
  </section>
</template>
