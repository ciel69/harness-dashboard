// Fixture (clean): a slice's internal model. It imports `shared` (below) and
// its own sibling module freely - both legal inside the slice.
import { escapeHtml } from "@/shared/lib";

export function costQuery(): string {
  return `sum(${escapeHtml ? "cost" : "cost"})`;
}
