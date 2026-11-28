<script setup lang="ts">
// One message of the status strip: a warning or an error, never an aside.
//
// The two class names are load-bearing and predate this component:
// `.banner-warn` is what the owner test looks for when the sources complain,
// and `.banner-error` is what the build failure carried. They stay, together
// with the `data-level` the styling actually reads, so a page that already
// styled a banner keeps its look and this component can add one.
//
// Colour is never the whole message: the level is in the text the caller
// passes (`build.missing` names the command, the warnings line names the
// sources), and the tone only groups messages of one level.

import { computed } from "vue";

const props = withDefaults(
  defineProps<{
    /** `warn` for sources that could not be read, `error` for a broken build. */
    level?: "warn" | "error";
  }>(),
  { level: "warn" },
);

const toneClass = computed(() => (props.level === "error" ? "banner-error" : "banner-warn"));
</script>

<template>
  <div class="status-banner banner" :class="toneClass" :data-level="level" role="status">
    <p class="status-banner__text"><slot /></p>
    <slot name="action" />
  </div>
</template>
