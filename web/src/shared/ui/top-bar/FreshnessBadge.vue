<script setup lang="ts">
// The data-freshness indicator of the header.
//
// Three states, one word each, plus the moment the data carries. Colour is a
// second channel only: every state is spelled out in text, so a reader who
// cannot tell the dot's colour still knows which of the three it is
// (requirement 16.3).
//
// **The state is the transport; the moment is the data.** A socket that is open
// says «живые данные» even when the newest value is the one the page was built
// with - the clock after it says how old that value is, and no word calls a
// healthy connection a cache. When the socket is closed the moment is a
// snapshot, and the caption says so («нет соединения · снимок от 15:24»).
//
// The `[data-boot-stale]` hook marks a boot-derived value on screen. It is a
// test and inspection hook, not a colour: the state's colour belongs to the
// transport.

import { computed } from "vue";

import { t } from "@/shared/i18n";

import type { FreshnessView } from "./useFreshness";

const props = defineProps<{ view: FreshnessView }>();

const caption = computed(() => t(props.view.labelKey));

/**
 * The moment with the words that say what it is: a clock time while the socket
 * is open, a named snapshot once it is closed. Empty when no source can vouch
 * for a moment - nothing is drawn, rather than a dash after a word.
 */
const moment = computed(() => {
  if (props.view.moment === "") return "";
  return props.view.state === "offline"
    ? t("freshness.moment.offline", { time: props.view.moment })
    : t("freshness.moment", { time: props.view.moment });
});

/** The whole phrase, for the tooltip a truncated header line cannot show. */
const title = computed(() => `${caption.value}${moment.value}`);
</script>

<template>
  <div
    class="freshness"
    :data-freshness="view.state"
    :data-boot-stale="view.bootStale ? '' : undefined"
    role="status"
    aria-live="polite"
    :title="title"
  >
    <span class="freshness__dot" aria-hidden="true" />
    <span class="freshness__text">{{ caption }}</span>
    <span v-if="moment" class="freshness__moment mono">{{ moment }}</span>
  </div>
</template>
