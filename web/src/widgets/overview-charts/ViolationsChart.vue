<!--
  The "Violations by rule" panel (frontend-vue item 19): one horizontal bar
  per kind the summary counts, in the legacy order, with the block's own total
  as the informer above the chart. The caption is the legacy sentence that
  says where the counts come from - the ledger, not the review file.
-->
<template>
  <section class="panel violations" data-widget="violations">
    <header class="panel-head">
      <h2>{{ t("viol.title") }}</h2>
      <span class="muted mono">{{ totalText }}</span>
    </header>
    <BaseChart :option="chartOption" :empty-text="emptyText" :size="size" />
    <p class="caption violations__caption">{{ t("viol.caption") }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { int } from "@/shared/lib";
import { t } from "@/shared/i18n";
import { BaseChart, type ChartSize } from "@/shared/ui/chart";

import { toViolationsOption, violationsViewOf, type ViolationsTexts } from "./model/violations";

/** Fixed chart dimensions for jsdom tests; production follows the layout. */
export interface ViolationsChartProps {
  size?: ChartSize;
}

const props = defineProps<ViolationsChartProps>();

const store = useAppState();

/** The block that carries the violation counts (requirement 5.9). */
const VIOLATIONS_BLOCK = "overview.violations";

/** The `summary` block as a record, or null. */
function summaryOf(): Record<string, unknown> | null {
  if (!store.has([VIOLATIONS_BLOCK])) return null;
  const summary = store.data?.["summary"];
  return summary !== null && typeof summary === "object" ? (summary as Record<string, unknown>) : null;
}

/** True when the visitor asked for fewer animations; read per option build. */
function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

const view = computed(() => violationsViewOf(summaryOf()));

/** The kind's display name: the catalogue's `kind.<kind>`, the raw id as fallback. */
function kindLabel(kind: string): string {
  const named = t(`kind.${kind}`);
  return named === `kind.${kind}` ? kind : named;
}

const texts = computed<ViolationsTexts>(() => ({
  kindLabel,
  colRule: t("viol.colRule"),
  ownerNone: t("viol.ownerNone"),
  nA: t("viol.nA"),
}));

const chartOption = computed(() => toViolationsOption(view.value?.entries ?? [], texts.value, reducedMotion()));

/** The block's own total, never a sum over the kinds. */
const totalText = computed(() => t("viol.total", { n: int(view.value?.total ?? null) }));

const emptyText = computed(() => t("viol.noRegistry"));
</script>

<style scoped>
.violations {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.violations__caption {
  margin: 0;
}
</style>
