<script setup lang="ts">
// The data-freshness indicator of the header.
//
// Four states, one word each, plus the moment the data carries. Colour is a
// second channel only: every state is spelled out in text, so a reader who
// cannot tell the dot's colour still knows which of the four it is
// (requirement 16.3).
//
// The `[data-boot-stale]` hook lives here and **only** in the `cache` state:
// the owner test that took it off the old banner now watches this element, and
// it must not appear while the socket is live or dead.

import { computed } from "vue";

import { t } from "@/shared/i18n";

import type { FreshnessView } from "./useFreshness";

const props = defineProps<{ view: FreshnessView }>();

const caption = computed(() => t(props.view.labelKey, { age: props.view.age }));
</script>

<template>
  <div
    class="freshness"
    :data-freshness="view.state"
    :data-boot-stale="view.bootStale ? '' : undefined"
    role="status"
    aria-live="polite"
    :title="caption"
  >
    <span class="freshness__dot" aria-hidden="true" />
    <span class="freshness__text">{{ caption }}</span>
    <span class="freshness__moment mono">{{ view.moment }}</span>
  </div>
</template>
