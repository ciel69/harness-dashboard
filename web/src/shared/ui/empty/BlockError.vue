<script setup lang="ts">
// The failure line under a section: which block failed, and with which code.
//
// It sits beside the empty state, never instead of it (design.md "Пустая секция
// и ошибка блока"): the empty state says "there is nothing here", this line says
// why the client believes the server. `data-block-error` carries the code, which
// is the contract a page test binds to.
//
// The sentence is the caller's: `blockError`-style keys belong to the pages,
// and this component only supplies the frame.

defineProps<{
  /** The error frame's code, verbatim: what `data-block-error` holds. */
  code: string;
}>();
</script>

<template>
  <p class="block-error" :data-block-error="code">
    <slot>{{ code }}</slot>
  </p>
</template>
