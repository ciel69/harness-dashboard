// Option builder for the "Violations by rule" chart (frontend-vue item 19):
// one horizontal bar per kind the summary counts, sorted the way the legacy
// chart sorted it - computable first, then registered, then by count - with
// the two shapes a kind can honestly have and must not confuse: counted
// (registered red, unregistered amber) and not computable at all (no bar, the
// n/a word in the tooltip, never a zero standing in for a rule the ledger
// cannot measure).
//
// Ink: this chart's subject *is* severity, so its values take the semantic
// inks (`--neg` for a breach of a registered rule, `--warn` for one the ledger
// cannot attribute) while the series declares the accent underneath. A count of
// violations is a value, and a value may carry a status - the same precedence
// rule the KPI dots follow (foundation, "Чернила графиков", пункт 3).

import { int } from "@/shared/lib";
import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion, INK, TOOLTIP_CSS } from "./spend";

/**
 * The rule-name column, in px.
 *
 * The names are the content of this chart, so none of them is allowed to end in
 * an ellipsis: "работали дольше 30 мин" and "работали дольше 90 мин" must be
 * tellable apart without hovering. The longest name is ~153 px at this size,
 * which a single line could carry at 1440 - but it would then take a third of
 * a 537 px panel from the bars, and at 390 (a 322 px panel) it leaves the plot
 * nothing. So the column is capped and the label **wraps** instead:
 *
 *   * `overflow: "break"` breaks at a space, and inside a word only when the
 *     word alone is wider than the column;
 *   * `lineOverflow: "truncate"` is the safety net for that sub-case - with it
 *     a pathologically long single word is cut, without it ECharts would paint
 *     it straight over the plot;
 *   * `lineHeight` keeps the two wrapped lines tight enough to stay inside the
 *     row the bar occupies.
 *
 * 132 px is measured rather than guessed: every name in the fixture wraps to
 * exactly two lines inside it (a narrower column pushes "тесты в эксперименте"
 * onto three), and the bars keep ~320 px of a 537 px panel at 1440 and ~150 px
 * of 322 at 390.
 */
const LABEL_COLUMN_PX = 132;

const yAxisLabel = {
  color: INK.axisLabel,
  fontSize: 10.5,
  width: LABEL_COLUMN_PX,
  overflow: "break" as const,
  lineOverflow: "truncate" as const,
  lineHeight: 12,
  ellipsis: "\u2026",
};

/** One kind of `summary.violations.byKind`. */
export interface ViolationKind {
  kind: string;
  count: number | null;
  computable: boolean;
  registered: boolean;
  ruleIds: string[];
}

/** The sentences and the labeler the chart prints, resolved by the component. */
export interface ViolationsTexts {
  /** The kind's display name, the catalogue's `kind.<kind>` with its fallback. */
  kindLabel: (kind: string) => string;
  colRule: string;
  ownerNone: string;
  nA: string;
}

/** The block as the page reads it: the kinds in the chart's own order. */
export interface ViolationsView {
  entries: ViolationKind[];
  total: number | null;
}

/**
 * Reads `summary.violations`: the by-kind entries in the legacy sort, and the
 * block's own total (never a client-side sum - the server totals what it
 * counted, and a sum over kinds would contradict it on a payload that counts
 * one row under two kinds).
 *
 * Returns `null` for a block without a `byKind` array: an absent block is the
 * empty chart state, not a zero registry (Requirement 4.5).
 */
export function violationsViewOf(summary: unknown): ViolationsView | null {
  if (summary === null || typeof summary !== "object") return null;
  const block = summary as Record<string, unknown>;
  const violations = block["violations"];
  if (violations === null || typeof violations !== "object") return null;
  const view = violations as Record<string, unknown>;
  if (!Array.isArray(view["byKind"])) return null;

  const entries = (view["byKind"] as unknown[])
    .filter((entry): entry is Record<string, unknown> => !!entry && typeof entry === "object")
    .map((entry) => ({
      kind: String(entry["kind"] ?? ""),
      count: entry["count"] === undefined ? null : Number(entry["count"]),
      computable: entry["computable"] === true,
      registered: entry["registered"] === true,
      ruleIds: Array.isArray(entry["ruleIds"]) ? entry["ruleIds"].map((id) => String(id)) : [],
    }))
    .filter((entry) => entry.kind !== "");

  entries.sort((left, right) => {
    if (left.computable !== right.computable) return left.computable ? -1 : 1;
    if (left.registered !== right.registered) return left.registered ? -1 : 1;
    return (right.count ?? 0) - (left.count ?? 0);
  });

  const total = view["total"] === undefined || view["total"] === null ? null : Number(view["total"]);
  return { entries, total };
}

/**
 * The horizontal-bars option over the sorted kinds.
 *
 * Returns `null` when no kind exists at all, so the caller shows the
 * "no rules loaded" sentence the legacy chart showed.
 */
export function toViolationsOption(
  entries: readonly ViolationKind[],
  texts: ViolationsTexts,
  reducedMotion = false,
): EChartsOption | null {
  if (entries.length === 0) return null;

  const maxCount = Math.max(1, ...entries.map((entry) => (entry.computable ? (entry.count ?? 0) : 0)));

  /** The axis reads top-down with the heaviest kind first, so the chart's own
   * arrays run reversed; the tooltip and the series share this one order. */
  const reversed = [...entries].reverse();
  const bars = reversed.map((entry) => ({
    // A kind the ledger cannot compute carries no bar: null, not zero - the
    // n/a word in the tooltip is the whole truth about it.
    value: entry.computable ? (entry.count ?? 0) : null,
    kind: entry.kind,
    itemStyle: { color: entry.registered ? INK.neg : INK.warn },
  }));

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "item",
      backgroundColor: INK.tooltipBg,
      borderColor: INK.tooltipBorder,
      borderWidth: 1,
      textStyle: { color: INK.tooltipInk, fontSize: 11 },
      extraCssText: TOOLTIP_CSS,
      formatter: (params: unknown): string => {
        const bar = (params as { dataIndex?: number }).dataIndex ?? 0;
        const entry = reversed[bar];
        if (entry === undefined) return "";
        const head = entry.computable ? int(entry.count ?? 0) : texts.nA;
        const rules = entry.ruleIds.length > 0 ? entry.ruleIds.join(", ") : texts.ownerNone;
        const row = (label: string, value: string) =>
          `<div><dt style="opacity:.75">${label}</dt><dd>${value}</dd></div>`;
        return `<div style="display:flex;justify-content:space-between;gap:14px;font-weight:600">${texts.kindLabel(
          entry.kind,
        )}<span>${head}</span></div><div style="display:grid;grid-template-columns:auto auto;gap:2px 10px;font-size:11px">${row(
          texts.colRule,
          rules,
        )}</div>`;
      },
    },
    grid: { left: 8, right: 40, top: 8, bottom: 8, containLabel: true },
    xAxis: {
      type: "value",
      max: maxCount,
      minInterval: 1,
      splitLine: { lineStyle: { color: INK.splitLine, type: "dashed" } },
      axisLabel: { color: INK.axisLabel, fontSize: 10.5, formatter: (value: number) => int(value) },
    },
    yAxis: {
      type: "category",
      data: reversed.map((entry) => texts.kindLabel(entry.kind)),
      axisLine: { lineStyle: { color: INK.axisLine } },
      axisLabel: yAxisLabel,
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 12,
        // The series ink is the accent; every value repaints itself with the
        // status it carries (see the header). Declared so a payload that names
        // no status at all still draws in the chart's own colour.
        itemStyle: { color: INK.accent },
        data: bars,
      },
    ],
  };
}
