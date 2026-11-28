<script setup lang="ts">
// The strip of `warn` / `error` messages under the header.
//
// Rules, from requirement 2: an informational message does not belong here at
// all (the header's indicator owns it), the strip is absent rather than empty
// when there is nothing to say, and the order is "what is broken first" -
// the build, then the sources - so a broken build is not hidden under four
// lines of quiet warnings.
//
// The component takes a list and renders it; it never builds a sentence. The
// shell hands the texts over already spelled from the catalogue, because the
// sentences belong to the shell's contract (and to its owner tests).

import { computed } from "vue";

import StatusBanner from "./StatusBanner.vue";
import type { StatusMessage } from "./messages";

const props = defineProps<{ messages: StatusMessage[] }>();

/** Errors before warnings; the shell's order inside a level is preserved. */
const ordered = computed(() => [
  ...props.messages.filter((message) => message.level === "error"),
  ...props.messages.filter((message) => message.level === "warn"),
]);
</script>

<template>
  <div v-if="ordered.length > 0" class="status-strip">
    <StatusBanner v-for="(message, index) in ordered" :key="index" :level="message.level">
      {{ message.text }}
    </StatusBanner>
  </div>
</template>
