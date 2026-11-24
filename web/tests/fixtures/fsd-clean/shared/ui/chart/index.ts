// Fixture (clean): `echarts` lives exactly here and nowhere else. The import is
// the only place in the tree allowed to name the package.
import * as echarts from "echarts/core";

export const chartInstance = echarts;
