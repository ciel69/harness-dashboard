// A timer that runs while the tab is visible.
//
// The board refreshes itself; a board that keeps polling a hidden tab spends
// queries on a page nobody looks at, and a browser throttles those timers to
// the point where a 30 s interval fires minutes apart. So:
//
//   * `start()` arms an interval of `intervalMs` and runs `tick` at once;
//   * a hidden document means no tick and no timer - the interval is cleared,
//     not merely skipped, so a test can see that nothing is armed;
//   * coming back to the tab ticks immediately and re-arms (the numbers moved
//     while the tab was away, so waiting a full interval would be wrong);
//   * `stop()` is final: it unsubscribes and clears, and a later
//     `visibilitychange` does nothing.
//
// `tick` may be async; ticks never overlap, because a tick in flight schedules
// no second timer until it settles.

import { getCurrentScope, onScopeDispose } from "vue";
import type { Ref } from "vue";
import { onBeforeUnmount } from "vue";

/** The default period: two scrapes' worth of Slack for a 15 s Prometheus. */
export const DEFAULT_INTERVAL_MS = 30000;

/** What the caller may do with the timer. */
export interface PollingState {
  /** Runs `tick` now and every `intervalMs` while the tab is visible. */
  start(): void;
  /** Stops for good: clears the timer and drops the visibility listener. */
  stop(): void;
}

/** The document, or `null` where there is none (a plain node process). */
function doc(): Document | null {
  return typeof document === "undefined" ? null : document;
}

/** Whether the tab is visible; a document without the state counts as visible. */
export function isVisible(): boolean {
  const document = doc();
  return document === null || document.visibilityState !== "hidden";
}

/**
 * Wires `tick` to an interval that pauses on a hidden tab.
 *
 * The composable is safe to call from a component's `setup` or from a bare
 * module: a Vue scope disposes it on unmount, and a caller with neither calls
 * `stop()` itself.
 */
export function usePolling(
  tick: () => void | Promise<void>,
  intervalMs: number = DEFAULT_INTERVAL_MS,
): PollingState {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let stopped = false;
  let running = false;

  const clear = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const schedule = () => {
    clear();
    if (stopped || running || !isVisible()) return;
    timer = setTimeout(() => {
      timer = null;
      void run();
    }, intervalMs);
  };

  const run = async () => {
    if (stopped || !isVisible()) return;
    running = true;
    try {
      await tick();
    } finally {
      running = false;
      // Re-armed after the tick settles: ticks never overlap, and a hidden tab
      // at that moment arms nothing.
      schedule();
    }
  };

  const onVisibility = () => {
    if (stopped) return;
    if (isVisible()) {
      void run();
    } else {
      clear();
    }
  };

  let listening = false;
  const listen = () => {
    if (listening) return;
    listening = true;
    doc()?.addEventListener("visibilitychange", onVisibility);
  };

  const unlisten = () => {
    if (!listening) return;
    listening = false;
    doc()?.removeEventListener("visibilitychange", onVisibility);
  };

  return {
    start() {
      if (stopped) return;
      listen();
      void run();
    },
    stop() {
      stopped = true;
      unlisten();
      clear();
    },
  };
}

/**
 * Runs `stop` when the current effect scope (or component) is disposed. Kept
 * here, next to the timer, so both composables in this segment let go the same
 * way: a chart left polling after unmount keeps a `fetch` alive forever.
 */
export function useAutoStop(stop: () => void): void {
  if (getCurrentScope()) onScopeDispose(stop);
  onBeforeUnmount(stop);
}

/** The `intervalMs` a caller asked for, defaulted and guarded. */
export function intervalOf(options: { intervalMs?: number } | undefined): number {
  const value = options?.intervalMs;
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? value : DEFAULT_INTERVAL_MS;
}

/** A `Ref` a test can find; exported for the composables' signatures. */
export type VisibilityRef = Ref<boolean>;
