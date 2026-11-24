// The one module that touches ECharts.
//
// Two rules are enforced by tests rather than by this comment: nothing under
// `web/src` outside `web/src/shared/ui/chart/` may import `echarts`, and
// `BaseChart.vue` is the only component that mounts an instance. That is what
// turns "which charts does this page draw" into one answer.
//
// The import is `echarts/core`, not `echarts`: the full build carries every
// chart type and renderer, and the acceptance for this item measures the
// bundle before and after. `use()` registers exactly the list the contract
// names - line, bar, heatmap, calendar, tooltip, legend, grid, dataZoom,
// markLine, SVGRenderer - and the owner test asserts that list, so adding a
// chart type is a deliberate edit here and a red test instead of a silent
// 200 KB.

import * as echarts from "echarts/core";
import { BarChart, HeatmapChart, LineChart } from "echarts/charts";
import {
  CalendarComponent,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import type { EChartsType, SetOptionOpts } from "echarts/core";
// `EChartsOption` lives on the type-only entry, not on `echarts/core`; see
// `contract.ts`. `import type` means the full build is not pulled in.
import type { EChartsOption } from "echarts/types/dist/echarts";

// The contract's two types plus the instance, all from `echarts/core`: a page
// that writes `const option: EChartsOption = …` imports the name from this
// folder and never from the package.
export type { EChartsOption, EChartsType, SetOptionOpts };

/* The registration list, in one place and in contract order. `use()` is called
 * with it below; the test reads this array and asserts it equals the contract's
 * list, so the array is the source of truth and the `use()` call cannot drift
 * from it.
 *
 * Each entry is the installer echarts exports plus the label the contract uses
 * for it. The label is not decoration: the installers are anonymous functions,
 * so the name is the only thing a test (or a reader) can assert the list
 * against, and it makes "line" in a diff mean "the line chart" rather than
 * "whichever import the reviewer assumes line 4 is". */
export const REGISTERED = [
  { name: "line", install: LineChart },
  { name: "bar", install: BarChart },
  { name: "heatmap", install: HeatmapChart },
  { name: "calendar", install: CalendarComponent },
  { name: "tooltip", install: TooltipComponent },
  { name: "legend", install: LegendComponent },
  { name: "grid", install: GridComponent },
  { name: "dataZoom", install: DataZoomComponent },
  { name: "markLine", install: MarkLineComponent },
  { name: "svg", install: SVGRenderer },
] as const;

/** The contract's list, as labels - the array the test compares against. */
export const REGISTERED_NAMES: readonly string[] = REGISTERED.map((entry) => entry.name);

echarts.use(REGISTERED.map((entry) => entry.install));

/** The instance attached to `el`, or `null` for an element that has none. */
export function instanceOf(el: HTMLElement): EChartsType | null {
  return echarts.getInstanceByDom(el) ?? null;
}

/**
 * The instance on `el`, creating one on first use.
 *
 * `renderer: "svg"` is not a preference: `SVGRenderer` is the only renderer
 * registered, and an instance asking for canvas would fail at its first
 * render. SSR mode is off - the client mounts into a built page.
 */
export function ensureChart(el: HTMLElement, group?: string): EChartsType {
  const existing = echarts.getInstanceByDom(el);
  const chart = existing ?? echarts.init(el, undefined, { renderer: "svg" });
  if (group && chart.group !== group) echarts.connect(group);
  if (group) chart.group = group;
  return chart;
}

/**
 * Feed a new option to `chart`. The default call is the contract's: series are
 * replaced wholesale so a shorter series list really is shorter, and
 * everything else merges into what is already there. `options` lets the caller
 * override that (the `updateOptions` prop); omitting it keeps the default.
 */
export function replaceSeries(
  chart: EChartsType,
  option: EChartsOption,
  options: SetOptionOpts = { notMerge: false, replaceMerge: ["series"] },
): void {
  chart.setOption(option, options);
}

/** Re-layout after a box change; a disposed chart is ignored, not resurrected. */
export function resizeChart(chart: EChartsType): void {
  if (!chart.isDisposed()) chart.resize();
}

/** Tear the instance down and free the DOM binding. Idempotent. */
export function disposeChart(chart: EChartsType): void {
  if (!chart.isDisposed()) chart.dispose();
}

/** The echarts namespace itself, for the rare consumer that must read state. */
export { echarts };
