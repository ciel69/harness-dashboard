<script setup lang="ts">
// The status word of a severity, as a pill.
//
// The mapping is total and lives in `tones.ts`:
//
//   red     -> red     "over limit"
//   yellow  -> yellow  "near limit"
//   green   -> green   "within limit"
//   sparse  -> gray    "few samples"      (new in this foundation)
//   unknown -> gray    "no data"
//   neutral -> gray    "no limit"
//
// A key outside the six reads as `unknown`, so a board that one day sends a
// seventh word degrades to a readable chip instead of an empty one.
//
// **The default slot replaces the caption, it does not join it.** The chip
// prints exactly one word, chosen in this order:
//
//   1. the slot, when the caller passed one - the caller's own word, for a chip
//      that says something other than its status ("none" for a zero count);
//   2. otherwise the catalogue's `status.<key>`, unless `label: false` asks for
//      a chip with no word at all (a figure inside a pill).
//
// The slot wins over `label`, so `label` never has to be switched off by a
// caller that supplies its own text. The reason the two never print together:
// the natural mistake is passing the caption back into the slot, and that
// rendered "few samplesfew samples".

import { computed, useSlots } from "vue";

import { t } from "@/shared/i18n";

import { STATUS_KEYS, type StatusKey } from "./status-keys";
import { TONE_OF } from "./tones";

const props = withDefaults(
  defineProps<{
    /** The severity value; anything outside the six reads as `unknown`. */
    status?: string;
    /** Print the caption; off for a chip that only carries a figure. */
    label?: boolean;
  }>(),
  { status: "unknown", label: true },
);

const key = computed<StatusKey>(() =>
  (STATUS_KEYS as readonly string[]).includes(props.status) ? (props.status as StatusKey) : "unknown",
);
const tone = computed(() => TONE_OF[key.value]);
const caption = computed(() => t(`status.${key.value}`));

/** Whether the pill prints a word: its own caption, or the caller's slot. */
const hasSlot = computed(() => Boolean(useSlots().default));
</script>

<template>
  <span class="chip" :data-tone="tone" :data-status="key">
    <span v-if="hasSlot" class="chip__slot"><slot /></span>
    <span v-else-if="label" class="chip__text">{{ caption }}</span>
  </span>
</template>
