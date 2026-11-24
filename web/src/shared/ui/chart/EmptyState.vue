<!--
  What a chart renders when it has nothing to draw.

  A pair of empty axes reads as "the query returned zero", which may be true or
  may be a broken source - the component cannot tell, so it does not draw a
  chart at all. The text is the caller's (`emptyText` / `unavailableText` on
  `BaseChart`), because "no data for this day" and "the ledger is unreachable"
  are different sentences for different pages.

  Unstyled beyond a container: the design pass owns how this looks.
-->
<template>
  <div class="empty-state" :class="`empty-state--${kind}`" role="status">
    <p class="empty-state__text">{{ text }}</p>
  </div>
</template>

<script setup lang="ts">
export interface EmptyStateProps {
  /** The reason, in the page's own words. */
  text: string;
  /**
   * `empty` = there is nothing; `unavailable` = the source could not answer;
   * `loading` = the answer has not arrived yet.
   */
  kind?: "empty" | "unavailable" | "loading";
}

withDefaults(defineProps<EmptyStateProps>(), { kind: "empty" });
</script>
