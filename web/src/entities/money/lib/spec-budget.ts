// `summary.specBudget` read as one figure: what a merged task costs once the
// whole price of the specs is counted - tasks, the parallel credit estimate and
// the conductor - not the task bill alone.
//
// Nothing is derived beyond the payload's own numbers: the per-merge figure is
// `totals.totalRub` over the sum of the items' `merged`, and only when every
// item's total is complete. A `null` part is unknown and stays `null`; it is
// never added as zero, and an incomplete total never becomes a rate.

import { finiteRub } from "./reconciliation";

export interface SpecBudgetView {
  /** `totals.totalRub / sum(merged)`, or `null` when it cannot be computed honestly. */
  perMergeRub: number | null;
  /** Merged tasks over all items; `null` when any item does not say. */
  merged: number | null;
  /** True when there is at least one item and every item's total is complete. */
  complete: boolean;
  tasksRub: number | null;
  creditsRub: number | null;
  conductorRub: number | null;
  totalRub: number | null;
  /** Where each part came from (`ledger`, `estimate`, ...); `null` when no item says. */
  tasksSource: string | null;
  creditsSource: string | null;
  conductorSource: string | null;
}

function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The distinct provenance labels of one part across items, in item order. */
function sourcesOf(items: Array<Record<string, unknown>>, part: string): string | null {
  const seen: string[] = [];
  for (const item of items) {
    const label = recordOf(item["provenance"])?.[part];
    if (typeof label === "string" && label !== "" && !seen.includes(label)) seen.push(label);
  }
  return seen.length > 0 ? seen.join(", ") : null;
}

/** The view over `summary.specBudget`; anything else reads as all-unknown. */
export function specBudgetView(block: unknown): SpecBudgetView {
  const root = recordOf(block);
  const items = (Array.isArray(root?.["items"]) ? (root!["items"] as unknown[]) : [])
    .map(recordOf)
    .filter((item): item is Record<string, unknown> => item !== null);
  const totals = recordOf(root?.["totals"]);

  const complete = items.length > 0 && items.every((item) => item["totalComplete"] === true);
  const counts = items.map((item) => finiteRub(item["merged"]));
  const merged = items.length > 0 && counts.every((n) => n !== null) ? counts.reduce<number>((sum, n) => sum + (n as number), 0) : null;
  const totalRub = finiteRub(totals?.["totalRub"]);

  return {
    perMergeRub: complete && merged !== null && merged > 0 && totalRub !== null ? totalRub / merged : null,
    merged,
    complete,
    tasksRub: finiteRub(totals?.["tasksRub"]),
    creditsRub: finiteRub(totals?.["tasksCreditsRub"]),
    conductorRub: finiteRub(totals?.["conductorRub"]),
    totalRub,
    tasksSource: sourcesOf(items, "tasks"),
    creditsSource: sourcesOf(items, "credits"),
    conductorSource: sourcesOf(items, "conductor"),
  };
}
