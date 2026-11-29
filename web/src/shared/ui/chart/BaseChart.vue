<!--
  The one component that mounts an ECharts instance (`design.md`,
  "Components and Interfaces"). Nothing else in `web/src` renders a chart.

  The contract this file implements, verbatim from the design:

      interface BaseChartProps {
        option: EChartsOption | null;              // null -> a state block, no chart
        state?: 'ok' | 'empty' | 'unavailable' | 'loading';
        emptyText?: string; unavailableText?: string;
        group?: string;                            // echarts.connect
        size?: { width: number; height: number };  // tests only; autoresize in production
        updateOptions?: SetOptionOpts;             // default { notMerge: false, replaceMerge: ['series'] }
      }
      defineExpose({ getInstance(): ECharts | null })

  Two decisions the contract leaves to this file:

  * `option` is typed `EChartsOption`, so a page that hands over a malformed
    option is a type error at its own call site rather than a silent
    `setOption` failure. `echarts/core` exports the type, and only this folder
    may name the package.
  * `informer` is kept from item 7's acceptance (Requirement 3: a chart may
    draw a high-level count above itself). It is additive - every contract
    field keeps its contract meaning, and a caller that ignores the informer is
    unaffected.

  `state` decides whether there is a chart at all. `ok` with a non-null option
  mounts one; `loading`, `empty` and `unavailable` render a block instead
  (`loading` while there is no instance and no option - once a chart exists a
  refresh keeps drawing the previous data, which is what "same instance" means).
-->
<template>
  <div class="chart" :style="rootStyle" :data-chart-empty="blockKind ?? undefined">
    <p v-if="informer !== null" class="chart__informer">{{ informer }}</p>
    <!-- The host stays while a chart is live: a loading refresh must not pull
         the element out from under an instance that is meant to keep drawing
         the previous data. `v-show`, not `v-if`, for the same reason. -->
    <div
      v-show="showHost"
      ref="host"
      class="chart__host"
      data-chart-host
    />
    <EmptyState v-if="blockKind === 'empty'" :text="emptyText" kind="empty" />
    <EmptyState v-else-if="blockKind === 'unavailable'" :text="unavailableText" kind="unavailable" />
    <EmptyState v-else-if="blockKind === 'loading'" :text="loadingText" kind="loading" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { EChartsType, SetOptionOpts } from "echarts/core";
// `EChartsOption` is the full union, carried by the type-only entry (see
// `contract.ts`); this import is erased at compile time.
import type { EChartsOption } from "echarts/types/dist/echarts";

import EmptyState from "./EmptyState.vue";
import { DEFAULT_UPDATE_OPTIONS, type BaseChartProps } from "./contract";
import { disposeChart, ensureChart, replaceSeries, resizeChart } from "./echarts-setup";

const props = withDefaults(defineProps<BaseChartProps>(), {
  state: "ok",
  emptyText: "Нет данных",
  unavailableText: "Данные недоступны",
  loadingText: "Загрузка…",
  informer: null,
  group: undefined,
  size: undefined,
  updateOptions: undefined,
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

/* `size` is a test's box, not a style preference: it pins the host so a chart
 * can be laid out in jsdom, where there is no ClientRect. In the browser the
 * host needs a real height or ECharts has nothing to draw into: a chart box
 * with `height: 0` renders an empty panel, which is exactly how the whole
 * overview shipped once. 260 px is the one default; a page that needs another
 * height sets `--chart-height` on its own wrapper, which this component
 * inherits, so it never has to reach into a widget it does not own. */
const DEFAULT_HEIGHT_PX = 260;

/** The default box as the inline style spells it: the token above, plus `px`. */
const DEFAULT_HEIGHT = `${DEFAULT_HEIGHT_PX}px`;

/* `instance` is a plain binding, so whether a chart exists is mirrored in a ref:
 * the template has to re-render when the chart appears or is torn down. */
const live = ref(false);

/* The host is shown whenever there is (or may be) a chart: `ok` with an
 * option, and `loading` over a live instance - a refresh draws the previous
 * data rather than blanking the box. */
const showHost = computed(
  () => (props.state === "ok" && props.option !== null) || (props.state === "loading" && live.value),
);

/* Which state block, if any, takes the place of the chart. A null option is
 * "nothing to draw" even under `ok` - the design's "null -> a state block, no
 * chart" - so it falls through to the empty sentence. `loading` defers to a
 * live instance (see `showHost`). */
const blockKind = computed<"empty" | "unavailable" | "loading" | null>(() => {
  if (props.state === "ok") return props.option === null ? "empty" : null;
  if (props.state === "loading" && live.value) return null;
  return props.state;
});

/**
 * The box this component occupies.
 *
 * While there is a chart, its height is the promise of the plot: the default,
 * or whatever a page hands down as `--chart-height`. Once there is no chart
 * (`empty`, `unavailable`, `loading` with nothing to keep drawing), holding a
 * chart's worth of empty space leaves a void with one sentence floating in the
 * middle of it, and pushes every sibling below down by a height that means
 * nothing. So the root keeps its height only while `blockKind` is null and is
 * otherwise exactly as tall as its notice.
 *
 * `size` is a test's fixed box and always wins: a test asserts the box, not the
 * state. */
const rootStyle = computed(() => {
  if (props.size !== undefined) {
    return { width: `${props.size.width}px`, height: `${props.size.height}px` };
  }
  return {
    width: "100%",
    height: blockKind.value === null ? `var(--chart-height, ${DEFAULT_HEIGHT})` : "auto",
  };
});

function canMount(): boolean {
  return props.state === "ok" && props.option !== null && !failed.value;
}

/** The caller's options when given, the contract's defaults otherwise. */
function mergeOptions(): SetOptionOpts {
  return props.updateOptions ?? DEFAULT_UPDATE_OPTIONS;
}

function applyOption(next: EChartsOption) {
  if (!instance) return;
  // The contract's call: a new reference replaces the series set (so two
  // series going to one leaves one) and leaves the rest of the option alone
  // (`notMerge: false`), unless the caller said otherwise.
  replaceSeries(instance, next, mergeOptions());
}

function mountChart() {
  if (instance) return;
  const el = host.value;
  if (el && canMount()) {
    try {
      instance = ensureChart(el, props.group);
      live.value = true;
      if (props.option !== null) applyOption(props.option);
    } catch (error) {
      failed.value = true;
      // Visible in devtools; the page keeps its state block rather than a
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
    live.value = false;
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
 * down, coming back to `ok` builds it if a chart was not built yet. `loading`
 * with a live instance is a refresh in progress, so it keeps the instance. */
watch(
  () => props.state,
  (state) => {
    if (state === "ok") {
      mountChart();
    } else if (state !== "loading") {
      unmountChart();
    }
  },
);

/* A caller that swaps `updateOptions` wants the next feed to honour it; there
 * is no reason to wait for a data change to re-apply the same option. */
watch(
  () => props.updateOptions,
  () => {
    if (instance && props.option !== null) applyOption(props.option);
  },
);

/* The host div is `v-if`, so a chart torn down and revived gets a new node.
 * The flag is the element `mounted` already saw: a chart arriving on that node
 * later is built here instead of waiting for a remount that may never come. */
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

<style scoped>
/* A chart's height is a promise of a chart. `.chart` takes its box from
 * `rootStyle` (set inline); this rule is only the zero-state guarantee for an
 * element with neither. */
.chart {
  position: relative;
  width: 100%;
  min-width: 0;
}

/* The notice a chart shows instead of itself is a `:deep` target because it is
 * a child component's root: `.empty-state` in `shared/ui/empty` is 96 px tall
 * with 32 px of padding, sized for a whole section that says "nothing here".
 * Every chart panel on a page is a panel the page continues below, so inside
 * a chart the notice is one row. `EmptyState` itself keeps its roomy default
 * for the sections that do want a hole's worth of space to say it. */
.chart :deep(.empty-state) {
  min-height: 0;
  padding: var(--space-3) var(--space-4);
}

.chart__host {
  width: 100%;
  height: 100%;
}

.chart__informer {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--muted, #8aa0b4);
}
</style>
