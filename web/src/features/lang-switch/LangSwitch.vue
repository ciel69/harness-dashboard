<script setup lang="ts">
// The interface language control, ported from the legacy top bar.
//
// What it does is exactly what `#lang-switch` did (`src/main.js`): one button
// per language, the current one marked `aria-pressed`, a click switches - and
// `setLanguage` owns the rest (the reactive value, the legacy `localStorage`
// key, the document's own `lang`). The order is `LANGUAGES` from
// `shared/config`: that declaration is the order the switcher shows, and it
// is imported rather than re-listed so the two can never disagree.
//
// It is the same segmented control every other toggle on the page uses
// (`.seg`), carrying the `.lang` air the legacy stylesheet gives it - the
// stylesheet's own comment calls it "the same control". Labels are the
// language codes, upper-cased the way the legacy buttons spelled them; the
// `lang` attribute on each button lets a screen reader pronounce its own name
// in its own language.

import { computed } from "vue";

import { LANGUAGES, type Language } from "@/shared/config";
import { lang, setLanguage, t } from "@/shared/i18n";

const label = computed(() => t("app.lang"));
const current = computed(() => lang.value);

function pick(next: Language): void {
  setLanguage(next);
}
</script>

<template>
  <div class="seg lang" role="group" :aria-label="label">
    <button
      v-for="code in LANGUAGES"
      :key="code"
      type="button"
      :lang="code"
      :aria-pressed="current === code ? 'true' : 'false'"
      @click="pick(code)"
    >
      {{ code.toUpperCase() }}
    </button>
  </div>
</template>
