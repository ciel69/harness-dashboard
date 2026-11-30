// The measured TTFT artifact, as the entity sees it.
//
// `ops/otel/ttft-measured.json` is written by `scripts/otel-ttft-probe.py`
// (one probe run: N newest assistant messages, `firstToken - created`) and read
// here the same way the catalog is read (`@ops/*`, `web/tsconfig.json:21`).
// The number is not a Prometheus series: it has no `expr`, and no client query
// is built from this file.
//
// The file is imported, not fetched, so a missing artifact is a red
// `npm run build` and never a panel branch. What the module does defend against
// is malformed/partial data: `ttftRows` checks the shape before it filters.

import raw from "@ops/otel/ttft-measured.json";

/** The two applicable P2 provenance words; `claimed` never applies to TTFT. */
export type TtftProvenance = "measured" | "estimated";

/** One runtime's measured TTFT row. A row exists only when `n > 0`. */
export type TtftMeasuredRow = {
  /** The runtime whose own record this is (`"opencode"`). */
  runtime: string;
  provenance: TtftProvenance;
  /** How it was measured (`"firstToken-created"`); goes to the row's title. */
  mechanism: string;
  /** Where it was read (`"store:opencode.db/session_message"`). */
  source: string;
  /** Messages in the sample. */
  n: number;
  /** Milliseconds. */
  p50: number;
  /** Milliseconds. */
  p90: number;
};

/** The artifact's shape: the contract between the probe and the client. */
export type TtftMeasured = {
  /** UTC ISO instant of the probe, not a window. */
  measuredAt: string;
  sample: { kind: "newest-assistant-messages"; limit: number; kept: number };
  runtimes: TtftMeasuredRow[];
};

/**
 * The measured artifact, exactly as `ops/otel/ttft-measured.json` holds it.
 * `as` is an assertion for the compiler, not validation: an empty object or
 * `runtimes: null` passes it silently, which is why `ttftRows` checks shape.
 */
export const ttftMeasured: TtftMeasured = raw as TtftMeasured;

/**
 * The artifact's rows, newest-agnostic: `n <= 0` is dropped (a row without a
 * sample is not a row), then ordered by `p50` descending with `runtime` as the
 * tie-break so two runs of one probe print one order.
 */
export function ttftRows(artifact: TtftMeasured): TtftMeasuredRow[] {
  const rows = Array.isArray(artifact?.runtimes) ? artifact.runtimes : [];
  return rows
    .filter((row) => row.n > 0)
    .sort((a, b) => b.p50 - a.p50 || a.runtime.localeCompare(b.runtime));
}
