<script setup lang="ts">
// The shared empty state: a section that has no rows says why, and never prints
// a zero where a measurement belongs (requirement 17.1).
//
// The three kinds are the three states a block can be in, before the section
// looks at its rows (`blockState.ts`):
//
//   * `empty`       - the block arrived, the filter or the window left nothing;
//   * `unavailable` - the server answered with an error frame;
//   * `loading`     - the block has not arrived yet.
//
// The component owns no sentences: the title, the body and the action all come
// through slots, because the one thing this file must not do is grow a second
// catalogue of "nothing here" phrases beside the pages'. `data-empty-for` names
// the block or the section, so a page test can address one state by id.

import { computed } from "vue";

import type { EmptyKind } from "./kinds";

const props = withDefaults(
  defineProps<{
    /** Which of the three states this is. */
    kind?: EmptyKind;
    /** The block id or the section's name: the test hook. */
    for?: string | undefined;
  }>(),
  { kind: "empty", for: undefined },
);

const kindClass = computed(() => `empty-state--${props.kind}`);
</script>

<template>
  <div class="empty-state" :class="kindClass" :data-empty-for="for" :data-empty-kind="kind">
    <span class="empty-state__dot" :data-kind="kind" aria-hidden="true" />
    <h3 v-if="$slots.title" class="empty-state__title"><slot name="title" /></h3>
    <p v-if="$slots.body" class="empty-state__body"><slot name="body" /></p>
    <div v-if="$slots.action" class="empty-state__action"><slot name="action" /></div>
  </div>
</template>
