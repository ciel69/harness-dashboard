<!--
  The one component that mounts an ECharts instance.

  Nothing else in `web/src` renders a chart, and nothing else there imports
  `echarts` (the owner test asserts both: the import guard runs over the whole
  tree, and `check-fsd.mjs` keeps a page from reaching into `shared/ui/chart`).

  The option is watched by reference, not by value: the store hands out a fresh
  object when something changed and keeps the old one when nothing did, so a
  reference comparison is exactly the "did the data change" question. The same
  object therefore costs no `setOption` call - which is what keeps a Vue
  re-render from re-laying out a chart whose data never moved.

  `state` decides whether there is a chart at all. Only `ok` with a non-null
  option mounts one; `empty` and `unavailable` render `EmptyState` with the
  reason instead, so a chart with nothing to show says so instead of drawing an
  empty pair of axes.
-->
<template>
  <div class="chart">
    <p v-if="informer !== null" class="chart__informer">{{ informer }}</p>
    <EmptyState
      v-if="state !== 'ok' || option === null"
      :text="state === 'unavailable' ? unavailableText : emptyText"
      :kind="state === 'unavailable' ? 'unavailable' : 'empty'"
    />
    <div ref="host" v-else class="chart__host" data-chart-host />
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { EChartsType } from "echarts/core";

import EmptyState from "./EmptyState.vue";
import { disposeChart, ensureChart, replaceSeries, resizeChart } from "./echarts-setup";

/* The option is `unknown` because this component is the layer that makes it
 * an `EChartsOption`: a page hands over data, and the chart's exact option type
 * is the library's business. `| null` is the "no data yet" signal the contract
 * names - it is not the same as `state: 'empty'`, which is a decision. */
export interface BaseChartProps {
  /** The full option object. A new reference is a change; the same one is not. */
  option: unknown | null;
  /** `ok` mounts a chart, `empty` and `unavailable` render the reason instead. */
  state?: "ok" | "empty" | "unavailable";
  /** What `state: 'empty'` says. */
  emptyText?: string;
  /** What `state: 'unavailable'` says. */
  unavailableText?: string;
  /** A high-level count drawn above the chart, from the same component. */
  informer?: string | number | null;
  /** Charts sharing a group share axis pointers and dataZoom (echarts.connect). */
  group?: string;
}

const props = withDefaults(defineProps<BaseChartProps>(), {
  state: "ok",
  emptyText: "Нет данных",
  unavailableText: "Данные недоступны",
  informer: null,
  group: undefined,
});

/* The element the instance is bound to, and the one the observer watches. */
const host = ref<HTMLDivElement | null>(null);

let instance: EChartsType | null = null;

/* The node `onMounted` last ran on. See the `host` watch below for why a
 * chart can arrive on an element that is already mounted. */
let mountedEl: HTMLDivElement | null = null;

/* Set once the element has been observed, so a re-entrant `mounted` does not
 * create a second observer on the same node. */
let observedEl: HTMLDivElement | null = null;

let observer: ResizeObserver | null = null;

/* An element ECharts refused to build on is reported once and left alone: a
 * retry on every re-render would just repeat the same failure. */
const failed = ref(false);

function canMount(): boolean {
  return props.state === "ok" && props.option !== null && !failed.value;
}

function applyOption(next: unknown) {
  if (!instance || next === null) return;
  // The contract's exact call: a new reference replaces the series set (so
  // two series going to one leaves one) and leaves the rest of the option
  // alone (`notMerge: false`).
  replaceSeries(instance, next);
}

function mountChart() {
  if (instance) return;
  const el = host.value;
  if (el && canMount()) {
    try {
      instance = ensureChart(el, props.group);
      applyOption(props.option);
    } catch (error) {
      failed.value = true;
      // Visible in devtools; the page keeps its empty state rather than a
      // half-built axis. The error is not swallowed silently - it is logged.
      console.error("BaseChart: ECharts failed to mount", error);
    }
  }
  // The observer is about the element, not about the data: it is attached as
  // soon as there is an element to attach it to, so the first data point
  // arriving later still gets a chart that follows the layout.
  observeHost();
}

/* One observer per element ever observed. The signal moves the chart's canvas
 * with its box; a chart that is not there yet simply has nothing to resize. */
function observeHost() {
  const el = host.value;
  // `ResizeObserver` is absent in jsdom and older engines - guarded rather than
  // assumed: the chart renders, it just stops reacting to layout there.
  if (typeof ResizeObserver !== "function" || !el || el === observedEl) return;
  if (observer) observer.disconnect();
  observedEl = el;
  observer = new ResizeObserver(() => {
    if (instance) resizeChart(instance);
  });
  observer.observe(el);
}

function unmountChart() {
  if (instance) {
    disposeChart(instance);
    instance = null;
  }
}

/* The watch fires on a new reference only - Vue compares the value, which for
 * an object is its identity. `null` tears the chart down (the caller said
 * there is nothing to draw) and a non-null one either feeds the live instance
 * once or builds the first one. */
watch(
  () => props.option,
  (next) => {
    if (next !== null && props.state === "ok") {
      if (instance) applyOption(next);
      else mountChart();
    } else {
      unmountChart();
    }
  },
);

/* The state is the other half of "is there a chart": leaving `ok` tears it
 * down, coming back to `ok` builds it if a chart was not built yet. */
watch(
  () => props.state,
  (state) => {
    if (state !== "ok") unmountChart();
    else mountChart();
  },
);

/* The host div is `v-else` on the same tag at the same place, so Vue may keep
 * the node when a chart is torn down and a new option revives it. The flag is
 * the element `mounted` already saw: a chart arriving on that node later is
 * built here instead of waiting for a remount that may never come. */
watch(host, (el) => {
  if (el && el !== mountedEl) mountedEl = el;
  observeHost();
  if (instance) return;
  if (mountedEl === el && el && canMount()) mountChart();
});

onMounted(() => {
  mountedEl = host.value;
  mountChart();
  observeHost();
});

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect();
    observer = null;
  }
  unmountChart();
});

/* The contract's escape hatch: a page that must read or drive the instance
 * (export an image, dispatch an action) asks for it here; it cannot create one
 * of its own. */
defineExpose({
  getInstance: (): EChartsType | null => instance,
});
</script>