<!--
  The period control the observability page runs on (task 17, R8.6): one
  segmented window picker and the manual re-ask button.

  The component is deliberately presentational. The window itself - the
  `Ref<Range>` six views share - belongs to the page through
  `useMetricRange()`, because a control that owned the window privately would
  force the page to reach back into it for the thing every view needs. Here
  the page hands the pressed period in and receives two intents back:
  `select` (a period was picked) and `refresh` (the «Обновить» button).

  The controls are the page's own furniture, not a new control system: the
  segmented control is the same `.seg` the language switch and the sessions
  dimension switch use, and the button is the same `.btn` every panel's
  actions use - same motion tokens, same focus ring, nothing invented. The
  period labels are the one text this slice owns, and they are the shortest
  honest spelling of each window ("1 ч", not "последний час").
-->
<template>
  <div class="metric-range" role="group" :aria-label="labelText">
    <span class="metric-range__label" aria-hidden="true">{{ labelText }}</span>
    <div class="seg metric-range__seg">
      <button
        v-for="option in PERIODS"
        :key="option"
        type="button"
        class="metric-range__option"
        :aria-pressed="option === period ? 'true' : 'false'"
        :data-period="option"
        @click="emit('select', option)"
      >
        {{ t(`obs.range.period.${option}`) }}
      </button>
    </div>
    <button type="button" class="btn metric-range__refresh" data-refresh @click="emit('refresh')">
      {{ t("obs.range.refresh") }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { t } from "@/shared/i18n";

import { PERIODS, type MetricPeriod } from "./model/useMetricRange";

export interface MetricRangeProps {
  /** The active period; the pressed option mirrors it. */
  period: MetricPeriod;
}

const props = defineProps<MetricRangeProps>();

const emit = defineEmits<{
  select: [period: MetricPeriod];
  refresh: [];
}>();

const labelText = computed(() => t("obs.range.label"));
</script>

<style scoped>
.metric-range {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
}

/* The visible label is small and quiet: the pressed option already says the
   window, so the word "Период" orients, it does not compete. */
.metric-range__label {
  color: var(--muted);
  font-size: 11px;
}

.metric-range__refresh {
  /* Same control as every panel's action button; the slightly larger padding
     lines its height up with the segmented control beside it. */
  padding: 4px 12px;
}
</style>
