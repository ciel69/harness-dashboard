// The chart ink system of the redesign foundation ("Чернила графиков"), in one
// module because every chart on the board draws from the same five roles and a
// second copy of these values in a slice is how a page ends up with an island
// of the old palette.
//
// The roles, not the colours, are the contract:
//
//   * `accent` - the one primary series of a chart: the data the chart is about;
//   * `series2` - the comparison series, a second metric on the same canvas,
//     drawn at 75 % so it reads as the quieter of the two;
//   * `gray` - a reference line (median, target, limit), always dashed and
//     always neutral;
//   * `pos` / `warn` / `neg` - a value's status, never a series;
//   * the chrome (`axisLabel`, `axisLine`, `splitLine`, `tooltip*`, `panel`) is
//     the panel's own scale, so a chart sits in a card instead of on top of it.
//
// `RAMP` is the ordered family a stack of one total uses: lime -> mint -> teal
// -> steel blue. The order is by role and never re-sorted per day, so a colour
// means the same part on every bucket.
//
// A chart option is drawn by ECharts, not styled by the page's custom
// properties, so these values are literals here - this file is the one place a
// chart hex is allowed, and every widget imports from it instead of pasting.
//
// Geometry is part of the same contract: nothing on this board is square. A bar
// is rounded on the end that carries its value, a stack is rounded only at its
// outermost drawn segment (a radius on every segment would read as a chain of
// pills), a line keeps round caps and joins, and a legend swatch is a dot.

import type { EChartsOption } from "./echarts-setup";

export const INK = {
  accent: "#cdf564", // var(--accent) at full strength
  series2: "rgba(124, 196, 255, 0.75)", // var(--series-2): #7CC4FF at 75 %
  gray: "#9ba1a8", // var(--gray): every reference line (median, target, limit)
  pos: "#5be49b", // var(--pos)
  warn: "#ff9f45", // var(--warn)
  neg: "#ff6b6b", // var(--neg)
  axisLabel: "#9aa1a6", // var(--muted)
  /** The field's darkest colour: the last point's plate text sits on the accent. */
  bg: "#08080a", // var(--bg)
  splitLine: "rgba(255, 255, 255, 0.07)",
  axisLine: "rgba(255, 255, 255, 0.14)",
  /** The cross-hair the cursor draws: the accent at 45 %, never a fill. */
  pointer: "rgba(205, 245, 100, 0.45)",
  /** The glow a primary line carries: `shadowBlur` plus this colour. */
  glow: "rgba(205, 245, 100, 0.45)",
  tooltipBg: "#1c1e23", // var(--raised), level 2
  tooltipBorder: "rgba(255, 255, 255, 0.14)",
  tooltipInk: "#f2f3ee", // var(--ink)
  /** The panel's own fill, for the 1 px gap a stack draws between its parts. */
  panel: "#131418", // var(--panel)
} as const;

/** The tooltip's level-2 box: the shadow and the radius its CSS cannot take. */
export const TOOLTIP_CSS =
  "box-shadow: 0 24px 48px -20px #000; border-radius: var(--r-md, 12px);";

/**
 * The parts-of-a-total ramp, in its fixed order: lime -> mint -> teal -> steel
 * blue. The steps are spaced in lightness so each boundary is visible without a
 * stroke (neighbour pairs are at least 1.39 : 1 against the panel), and a stack
 * still draws a 1 px separator of panel colour between parts.
 *
 * A colour must mean one part on every bucket: this order is never re-sorted
 * per day, and the fourth step only appears when a stack really has four parts.
 */
export const RAMP = ["#cdf564", "#58dd8f", "#2fb3a6", "#4b82b4"] as const;

/**
 * The colour of the n-th part of a stack - and the end of the ramp.
 *
 * `RAMP[0]` *is* `accent`, so the obvious `RAMP[index % RAMP.length]` paints a
 * second lime the moment a stack has five parts, with a second lime swatch in
 * the legend beside it. That is not a hypothetical: the catalogue declares six
 * runtimes and `runtime` is a dimension of the sessions chart, so the wrap is
 * one busy window away.
 *
 * The rule here: the ramp keeps its four steps and is never wrapped. The fifth
 * part and everything after it take the neutral (`gray`) - the ink that already
 * means "not one of the named colours" - so the tail is visibly "the rest"
 * rather than a second identity in a colour the chart does not have. The legend
 * still names every part, and the 1 px panel border still separates two greys
 * that meet inside a bucket.
 */
export function rampStep(index: number): string {
  return index < RAMP.length ? RAMP[index] : INK.gray;
}

/**
 * The same ink at `alpha`, as an `rgba()` string.
 *
 * A cell fill is a tint of the ink that owns its state, not a colour of its
 * own: spelling the channels by hand (`rgba(205, 245, 100, .18)`) is how a
 * slice quietly keeps a second copy of the palette, and it drifts the day the
 * ink moves. `ink` may be a hex (`#cdf564`) or an `rgb()`/`rgba()` string,
 * because `INK` carries both.
 */
export function inkAlpha(ink: string, alpha: number): string {
  const hex = /^#([0-9a-f]{6})$/i.exec(ink.trim());
  if (hex !== null) {
    const n = Number.parseInt(hex[1], 16);
    return `rgba(${(n >> 16) & 0xff}, ${(n >> 8) & 0xff}, ${n & 0xff}, ${alpha})`;
  }
  const parts = /^rgba?\(([^)]+)\)$/i.exec(ink.trim());
  if (parts !== null) {
    const [r, g, b] = parts[1].split(",").map((channel) => Number(channel.trim()));
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }
  // An ink this function cannot read is a caller's mistake, and a transparent
  // fill is the one failure a chart survives visibly: the cell keeps its
  // border and its sentence.
  return `rgba(0, 0, 0, ${alpha})`;
}

/** The radius of a vertical bar's value end, as ECharts takes it. */
export const BAR_TOP_RADIUS: number[] = [4, 4, 0, 0];

/** The radius of a horizontal bar's value end. */
export const BAR_END_RADIUS: number[] = [0, 4, 4, 0];

/** The radius of a round legend swatch or a chart marker, in px. */
export const DOT = 5;

/**
 * ECharts timing shared by every chart of the board.
 *
 * Frequency: the board refreshes occasionally, so a chart entry is a standard
 * 250 ms ease-out and a re-feed a 200 ms one - short enough that a reader in a
 * dashboard never waits on choreography. Reduced motion turns the growth off
 * entirely; the CSS transitions in the components carry their own media query.
 */
export function chartMotion(reducedMotion: boolean): EChartsOption {
  if (reducedMotion) {
    return {
      animation: false,
    };
  }
  return {
    animationDuration: 250,
    animationEasing: "cubicOut",
    animationDurationUpdate: 200,
    animationEasingUpdate: "cubicOut",
  };
}
