// Option builder for the "Violations by rule" chart (frontend-vue item 19):
// one horizontal bar per kind the summary counts, sorted the way the legacy
// chart sorted it - computable first, then registered, then by count - with
// the two shapes a kind can honestly have and must not confuse: counted
// (registered red, unregistered amber) and not computable at all (no bar, the
// n/a word in the tooltip, never a zero standing in for a rule the ledger
// cannot measure).

import type { EChartsOption } from "@/shared/ui/chart";

import { chartMotion } from "./spend";

/** The chart's drawing colors, as hex from the page tokens. */
const REGISTERED_COLOR = "#ff7b7b"; // var(--red)
const UNREGISTERED_COLOR = "#f5a524"; // var(--warn)
const AXIS_COLOR = "#93a4b8"; // var(--muted)
const GRID_COLOR = "#223142"; // var(--line)
const LINE_COLOR = "#31445a"; // var(--line-2)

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
    itemStyle: { color: entry.registered ? REGISTERED_COLOR : UNREGISTERED_COLOR },
  }));

  return {
    ...chartMotion(reducedMotion),
    tooltip: {
      trigger: "item",
      backgroundColor: "rgba(18, 28, 40, 0.96)",
      borderColor: LINE_COLOR,
      textStyle: { color: "#e8eef4", fontSize: 11 },
      formatter: (params: unknown): string => {
        const bar = (params as { dataIndex?: number }).dataIndex ?? 0;
        const entry = reversed[bar];
        if (entry === undefined) return "";
        const head = entry.computable ? String(entry.count ?? 0) : texts.nA;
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
      splitLine: { lineStyle: { color: GRID_COLOR, type: "dashed" } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5 },
    },
    yAxis: {
      type: "category",
      data: reversed.map((entry) => texts.kindLabel(entry.kind)),
      axisLine: { lineStyle: { color: LINE_COLOR } },
      axisLabel: { color: AXIS_COLOR, fontSize: 10.5, width: 132, overflow: "truncate" },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 12,
        data: bars,
      },
    ],
  };
}
