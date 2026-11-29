// The console's contract: the two questions it can ask, and the props it takes.
//
// In a module rather than in the SFC's setup block because both are exported -
// `MODES` is the switch's own vocabulary (the template iterates it, a test
// presses it) and `OtelConsoleProps` is the slice's public contract - and an
// SFC's `<script setup>` cannot carry ES module exports. Declaring them in the
// plain `<script>` block instead works, but then the types have to be imported
// twice (both blocks are one module to vue-tsc), which is what this file
// avoids.

import type { Ref } from "vue";

import type { SeriesMap } from "@/entities/otel";
import type { Range } from "@/shared/api";
import type { ChartSize } from "@/shared/ui/chart";

/** The two questions the console can ask. */
export const MODES = ["instant", "range"] as const;

/** One of them. */
export type ConsoleMode = (typeof MODES)[number];

export interface OtelConsoleProps {
  /** The window the page shares; it is read when a range query runs. */
  range?: Range | Ref<Range>;
  /** The window's own name («6 ч»), snapshotted into the range caption. */
  windowLabel?: string;
  /** Catalog override for deterministic testing; the measured one by default. */
  catalog?: SeriesMap;
  /** Fixed chart box for jsdom tests. */
  size?: ChartSize;
}
