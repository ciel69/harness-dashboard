// The one window the six OTel views share (frontend-vue task 17, R8.6).
//
// The design pins three numbers, and this module is where they live:
//
//   * the periods are `1h | 6h | 24h | 7d`, `6h` by default;
//   * the step is `max(15, ceil(range / 240))` seconds - about 240 points
//     per graph, never finer than Prometheus' 15 s scrape interval (a step
//     below one scrape invents smoothness the store never measured);
//   * the window ends "now", and "now" is re-read on every user action, so
//     the views never answer a question about a moment the page has drifted
//     away from.
//
// The composable owns one `Ref<Range>` and nothing else - no timer, no
// network. The 30 s auto-refresh belongs to the views themselves
// (`useRangeQuery`'s poller, paused on a hidden tab); this window moves only
// when a hand moves it: a period click, or «Обновить». Every move produces a
// fresh `Range` object, which is the signal the views watch - the same
// reference would mean "nothing changed, nothing to re-ask".
//
// A `refresh()` inside the same second as the last move keeps the window
// (the clock has not moved, so the question has not either) - an honest
// no-op rather than a duplicate request whose answer is already on screen.

import { computed, ref } from "vue";
import type { Ref } from "vue";

import type { Range } from "@/shared/api";
import { t } from "@/shared/i18n";
import { int, num } from "@/shared/lib";

/** The four windows the design names, in strip order. */
export type MetricPeriod = "1h" | "6h" | "24h" | "7d";

/** The periods in the order the control shows them. */
export const PERIODS: readonly MetricPeriod[] = ["1h", "6h", "24h", "7d"];

/** The default the design pins: six hours. */
export const DEFAULT_PERIOD: MetricPeriod = "6h";

/** One period's length in seconds, the only place a period is spelled twice. */
export const PERIOD_SECONDS: Record<MetricPeriod, number> = {
  "1h": 3600,
  "6h": 21600,
  "24h": 86400,
  "7d": 604800,
};

/** Points per graph the step aims at (design: `ceil(range / 240)`). */
export const STEP_POINTS = 240;

/** The scrape interval: the step never goes below one scrape. */
export const MIN_STEP_SECONDS = 15;

/** `max(15, ceil(range / 240))` - the step for one period's window. */
export function stepOf(period: MetricPeriod): number {
  return Math.max(MIN_STEP_SECONDS, Math.ceil(PERIOD_SECONDS[period] / STEP_POINTS));
}

/** The period a window's length names, or `null` for a length it does not. */
function periodOf(range: Range): MetricPeriod | null {
  const seconds = range.end - range.start;
  for (const period of PERIODS) {
    if (PERIOD_SECONDS[period] === seconds) return period;
  }
  return null;
}

/**
 * The reader's name for a window: «6 ч» for a length the control offers, and
 * the same catalogue's hours spelling for any other length («3 ч», «1,5 ч»).
 *
 * This is what a view prints in a sentence that must name the window instead of
 * a figure - «За окно 6 ч данных нет» - so a chart's empty state and the
 * control above it cannot spell the same window two ways.
 *
 * The fallback exists for a window the control does not offer - a saved link, a
 * period added later - and it is pinned by its own test rather than left as an
 * unreachable branch. Whole hours drop the decimal (`3 ч`, never `3,0 ч`);
 * anything else keeps the board's one-figure spelling.
 */
export function windowNameOf(range: Range): string {
  const period = periodOf(range);
  if (period !== null) return t(`obs.range.period.${period}`);
  const hours = Math.max(0, range.end - range.start) / 3600;
  return t("obs.range.hours", { n: Number.isInteger(hours) ? int(hours) : num(hours, 1) });
}

/** The window for one period ending at `nowSec`. A fresh object every call. */
export function windowOf(period: MetricPeriod, nowSec: number): Range {
  return {
    start: nowSec - PERIOD_SECONDS[period],
    end: nowSec,
    step: stepOf(period),
  };
}

/** The production clock: epoch seconds, the unit Prometheus counts in. */
function defaultClock(): number {
  return Math.floor(Date.now() / 1000);
}

export interface MetricRangeOptions {
  /** The starting period; `6h` when omitted. */
  period?: MetricPeriod;
  /** The clock in epoch seconds, overridable for deterministic tests. */
  now?: () => number;
}

/** What the page drives and what the views read. */
export interface MetricRangeState {
  /** The chosen period; the control's pressed option mirrors it. */
  period: Ref<MetricPeriod>;
  /** The shared window. A fresh object whenever it moves, the same object
   *  while it does not - the views watch the reference, so stillness is not
   *  re-asked. */
  range: Ref<Range>;
  /** Picks a period and re-reads the clock: a new window is "now", not "when
   *  the page was opened". */
  setPeriod(period: MetricPeriod): void;
  /** «Обновить»: re-reads the clock and moves the window to it. */
  refresh(): void;
}

/**
 * The shared window: one `Ref<Range>` the six views are fed, derived from the
 * period and the clock so it can never disagree with either.
 */
export function useMetricRange(options: MetricRangeOptions = {}): MetricRangeState {
  const clock = options.now ?? defaultClock;
  const period = ref<MetricPeriod>(options.period ?? DEFAULT_PERIOD);
  const now = ref(clock());

  // The window is a `computed`, not a stored object: a move is one
  // re-derivation, so a period click that also re-reads the clock still
  // produces exactly one new object - and therefore exactly one re-ask per
  // view, not two.
  const range = computed(() => windowOf(period.value, now.value));

  return {
    period,
    range,
    setPeriod(next: MetricPeriod): void {
      period.value = next;
      now.value = clock();
    },
    refresh(): void {
      now.value = clock();
    },
  };
}
