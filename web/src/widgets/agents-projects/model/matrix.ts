// The agent x project matrix, arranged for print and not recomputed.
//
// `summary.presence.matrix[]` arrives already counted: one cell per
// `(agent, repo)` pair, with `sessions` and the block's own `live` (the number
// of that pair's sessions the ten-minute rule called active). This module only
// **pivots** those cells into rows and columns - it adds no number, joins no
// pair and derives no count, because the matrix and the list above it must stay
// one reading of one table (R5.2, R5.3).
//
// Row and column order is first-seen order, which is the block's own sorted
// order (`views/presence.py:_matrix` sorts by `(agent, repo)`), so two builds
// over unchanged sessions print the same grid. The `(catalog)` repo is a
// named column like any other (R5.1).
//
// A pair the block did not name has no cell: the table prints the formatter's
// dash, not a zero. A zero would claim that a pair was measured and found
// empty, while the block simply has no row for it.

import { asArray, asNumber } from "@/entities/app-state";

/** One printed cell: the pair's session count and how many of them are alive. */
export interface MatrixCellView {
  sessions: number | null;
  live: number | null;
}

/** One agent's row: a cell per repo column, or `null` where no pair exists. */
export interface MatrixRowView {
  /** The agent's name; `null` when the journal never recorded one. */
  agent: string | null;
  cells: Array<MatrixCellView | null>;
}

/** The whole grid: the column names and the rows aligned to them. */
export interface MatrixView {
  repos: string[];
  rows: MatrixRowView[];
}

/** A non-empty trimmed string, or `null`. */
function textOf(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  return text === "" ? null : text;
}

/** A record, or `null` for every other shape. */
function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The map key of an agent: a null agent is its own row, not the empty name. */
function agentKeyOf(agent: string | null): string {
  return agent === null ? "\u0000" : agent;
}

/** `summary.presence.matrix` as the table lays it out. */
export function matrixViewOf(raw: unknown): MatrixView {
  const entries = asArray(raw).flatMap((item) => {
    const row = recordOf(item);
    if (row === null) return [];
    const agent = textOf(row["agent"]);
    return [
      {
        agent,
        repo: textOf(row["repo"]) ?? "",
        cell: { sessions: asNumber(row["sessions"]), live: asNumber(row["live"]) },
      },
    ];
  });

  const repos: string[] = [];
  const agents: Array<string | null> = [];
  const seenAgents = new Set<string>();
  for (const entry of entries) {
    if (!repos.includes(entry.repo)) repos.push(entry.repo);
    const key = agentKeyOf(entry.agent);
    if (!seenAgents.has(key)) {
      seenAgents.add(key);
      agents.push(entry.agent);
    }
  }

  const rows = agents.map((agent): MatrixRowView => ({
    agent,
    cells: repos.map((repo) => {
      const found = entries.find(
        (entry) => agentKeyOf(entry.agent) === agentKeyOf(agent) && entry.repo === repo,
      );
      return found === undefined ? null : found.cell;
    }),
  }));

  return { repos, rows };
}
