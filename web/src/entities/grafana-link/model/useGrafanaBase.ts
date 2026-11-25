// The dashboard's address, asked of the server once and never invented.
//
// R11.2: the Grafana base is written once, in `harness/config.py`, and reaches
// the client from `GET /api/otel/config`. A composable that fetched it per call
// would ask on every render; one that fell back to a literal would ship a
// hardcoded `127.0.0.1` (forbidden), so the ref stays `null` until the server
// answers, and a rejection leaves it `null` with nothing thrown - the page
// reads `null` as "no link", which is a sentence, not an error.
//
// The request is made on first use and shared by every caller afterwards: one
// module-lifetime promise, so a rejected answer is *also* not retried by the
// next component (a dashboard that was unreachable at boot stays visibly
// linkless rather than retrying on each mount).

import { ref, type Ref } from "vue";

import { otelConfig } from "@/shared/api";

/** The one in-flight (or settled) config request for the module's lifetime. */
let pending: Promise<string | null> | null = null;

/** Ask the server for the base once; resolve `null` on any failure. */
function loadBase(): Promise<string | null> {
  if (pending === null) {
    pending = otelConfig().then(
      (config) => config.grafanaBase,
      () => null,
    );
  }
  return pending;
}

/** A `Ref<string | null>` holding the dashboard base, `null` until it arrives. */
export function useGrafanaBase(): Ref<string | null> {
  const base = ref<string | null>(pendingValue);
  void loadBase().then((value) => {
    pendingValue = value;
    base.value = value;
  });
  return base;
}

/** The settled answer, kept beside the pending promise for later callers. */
let pendingValue: string | null = null;

/** Reset the shared request; the owner test uses this to isolate callers. */
export function resetGrafanaBase(): void {
  pending = null;
  pendingValue = null;
}
