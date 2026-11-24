// The chart contract, as `design.md` names it under "Components and
// Interfaces".

// It lives beside the component rather than inside its `<script setup>` because
// an SFC's setup block cannot carry ES module exports, and the types are the
// thing a page imports: `import type { BaseChartProps } from "@/shared/ui/chart"`.
// `echarts` is named here and reached from this folder only, which is the same
// rule the rest of the layer follows.

import type { SetOptionOpts } from "echarts/core";
// `EChartsOption` is the full union and `echarts/core` exports only the
// narrowed `EChartsCoreOption`; this type-only entry carries the exact name the
// design's contract uses, and being `import type` it is erased at compile time
// so the full build never reaches the bundle.
import type { EChartsOption } from "echarts/types/dist/echarts";

/** The four answers a caller can have: a chart, or why there is none. */
export type ChartState = "ok" | "empty" | "unavailable" | "loading";

/** Fixed dimensions for a test; `undefined` means "follow the layout". */
export interface ChartSize {
  width: number;
  height: number;
}

/** `shared/ui/chart/BaseChart.vue` - the single road to an ECharts instance. */
export interface BaseChartProps {
  /** The full option. `null` renders a state block and creates no chart. */
  option: EChartsOption | null;
  /** `ok` mounts a chart; `empty`, `unavailable` and `loading` render a block. */
  state?: ChartState;
  /** What `state: 'empty'` says. */
  emptyText?: string;
  /** What `state: 'unavailable'` says. */
  unavailableText?: string;
  /** What `state: 'loading'` says. */
  loadingText?: string;
  /** A high-level count drawn above the chart, from the same component. */
  informer?: string | number | null;
  /** Charts sharing a group share axis pointers and dataZoom (echarts.connect). */
  group?: string;
  /** Fixed box for tests. In production the component keeps its ResizeObserver. */
  size?: ChartSize;
  /** Overrides the merge semantics; see `DEFAULT_UPDATE_OPTIONS`. */
  updateOptions?: SetOptionOpts;
}

/**
 * The contract's merge semantics, named once so the component and its test
 * quote the same object instead of restating it.
 *
 * A new reference replaces the series set (two series going to one leaves one)
 * and merges everything else into what is already there.
 */
export const DEFAULT_UPDATE_OPTIONS: SetOptionOpts = {
  notMerge: false,
  replaceMerge: ["series"],
};
