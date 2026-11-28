// `useFreshness` - the reactive view of the header indicator.
//
// The *rule* (which of four states, and which moment) is `entities/app-state`'s
// `freshnessState` / `momentStamp` / `freshAgeSeconds`: `shared` may not import
// from `entities`, and a rule about the board belongs beside the board anyway.
// The shell passes those three functions in (`FreshnessSources`), so this
// module has no opinion about the rule - it owns the other half, the part about
// the live client and the clock:
//
//   * `isOpen()` is a *method* on the live client, not a reactive value, so the
//     state is sampled rather than computed: once at mount, once when the grace
//     window closes, and then on a one-second tick (the `cache` age moves every
//     second, so the caption has to be re-read);
//   * `refresh()` lets the caller sample right now - the shell calls it when a
//     frame lands, which is what takes `[data-boot-stale]` down on the very
//     first live frame instead of on the next tick;
//   * the timer and the grace timeout are cleared in `onBeforeUnmount`, so an
//     unmounted shell leaves no interval behind.
//
// Nothing here formats a stamp: the badge formats `moment` with
// `shortDateTime`, and this module only decides which stamp that is.

import { onBeforeUnmount, onMounted, ref, type Ref } from "vue";

import { DASH, shortDateTime } from "@/shared/lib";

/** How long the shell waits before calling a closed socket offline. */
export const CONNECT_GRACE_MS = 500;

/** The four states of the header indicator; the value of `data-freshness`. */
export type FreshnessState = "connecting" | "live" | "cache" | "offline";

/** What the composable reads: the rule, the moment's chain and the socket. */
export interface FreshnessSources {
  /** Whether a socket is open right now. */
  isOpen: () => boolean;
  /** The rule: which of the four states applies, given the socket and elapsed time. */
  resolve: (socketOpen: boolean, elapsedMs: number) => FreshnessState;
  /** The moment's stamp, or `null` when no source can vouch for one. */
  moment: () => string | null;
  /** The boot age in whole seconds, or `null` when it cannot be measured. */
  ageSeconds: () => number | null;
}

/** What the badge prints. */
export interface FreshnessView {
  /** Which of the four states applies; the value of `data-freshness`. */
  state: FreshnessState;
  /** The data's own moment, already formatted; `DASH` when there is none. */
  moment: string;
  /** The boot's age in seconds, `DASH` when unreadable; the `cache` caption. */
  age: string;
  /** The caption's i18n key. */
  labelKey: string;
  /** Whether `[data-boot-stale]` belongs on the element (the `cache` state). */
  bootStale: boolean;
}

/** What `useFreshness` returns: the reactive view and the sampler. */
export interface UseFreshness {
  /** The badge's content; re-computed on the tick and on `refresh()`. */
  view: Ref<FreshnessView>;
  /** Re-reads the socket and the clock; the shell calls it on new frames. */
  refresh: () => void;
}

/** How often the badge re-reads a non-reactive `isOpen()` and its age. */
const TICK_MS = 1000;

/** The caption key per state; one key each, no composition in the template. */
const LABEL_KEYS: Record<FreshnessState, string> = {
  connecting: "freshness.connecting",
  live: "freshness.live",
  cache: "freshness.cache",
  offline: "freshness.offline",
};

/**
 * Samples the four states for as long as the calling component lives.
 *
 * The returned `view` is a `ref`, not a `computed`: the socket's answer is not
 * reactive, and a computed would never re-run on it. Every source is read
 * inside `sample()`, so the tick sees current values rather than the ones
 * captured at mount.
 */
export function useFreshness(sources: FreshnessSources): UseFreshness {
  const sample = (elapsedMs: number): FreshnessView => {
    const state = sources.resolve(sources.isOpen(), elapsedMs);
    const stamp = sources.moment();
    const seconds = sources.ageSeconds();
    return {
      state,
      moment: stamp === null ? DASH : shortDateTime(stamp),
      // An unmeasurable age is a dash, never "0 s": a zero would claim a
      // freshness the client cannot measure.
      age: seconds === null ? DASH : String(seconds),
      labelKey: LABEL_KEYS[state],
      bootStale: state === "cache",
    };
  };

  const view = ref<FreshnessView>(sample(0));
  const mounted = Date.now();
  let tick: ReturnType<typeof setInterval> | null = null;
  let grace: ReturnType<typeof setTimeout> | null = null;

  const refresh = (): void => {
    view.value = sample(Date.now() - mounted);
  };

  onMounted(() => {
    refresh();
    // The grace window's own edge, so the first `offline` does not wait a tick.
    grace = setTimeout(refresh, CONNECT_GRACE_MS + 16);
    tick = setInterval(refresh, TICK_MS);
  });

  onBeforeUnmount(() => {
    if (tick !== null) clearInterval(tick);
    if (grace !== null) clearTimeout(grace);
    tick = null;
    grace = null;
  });

  return { view, refresh };
}
