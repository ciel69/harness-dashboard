// Fixture (negative: ECHARTS-HOME). A widget importing `echarts` directly. The
// package is allowed only inside `shared/ui/chart/`; this file is a widget.
// Two findings are expected here - one for each echarts import below.
import * as echarts from "echarts/core";
import type { EChartsOption } from "echarts/types/dist/shared";

export const widget = { echarts, option: null as EChartsOption | null };
