<script setup lang="ts">
// The mark: «Волна» - three ascending steps, the top one in the accent.
//
// The idea is the product's own unit: work moves through the task graph in
// waves, so the steps are a reading, not decoration. The top run carries the
// accent because it is the wave still running.
//
// The drawing is the style board's, copied rather than reinvented: two
// subpaths on a 32-unit grid, `stroke-width` 3 (3/32 of the box, 1.5 px at
// 16), one radius equal to half the stroke, round caps and joins. The stroke's
// bbox - endpoints grown by half the stroke - is x 4..28, y 5.5..26.5, centred
// on (16, 16), so the mark is centred on its ink and not on its box.
//
// It is decoration and it is hidden from assistive technology: the header
// already carries the application's name in its own `aria-label`, and a second
// copy of the same word would only be read twice.
//
// No colour literals here on purpose. The two lower runs take `currentColor`
// (the header's `--ink`) and the top run takes `--accent` in the stylesheet
// (`app/styles/top-bar.css`), so the mark follows the tokens rather than
// carrying a second copy of the palette.
</script>

<template>
  <svg class="brand-mark" viewBox="0 0 32 32" width="20" height="20" aria-hidden="true" focusable="false">
    <g fill="none" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
      <path class="brand-mark__ink" d="M5.5 25H12.5V16H19.5" />
      <path class="brand-mark__hot" d="M19.5 16V7h7" />
    </g>
  </svg>
</template>
