// `useFreshness` - the reactive view of the header indicator.
//
// The *rule* (which of three states, and which moment) is `entities/app-state`'s
// `freshnessState` / `momentStamp`: `shared` may not import from `entities`, and
// a rule about the board belongs beside the board anyway. The shell passes those
// functions in (`FreshnessSources`), so this module has no opinion about the
// rule - it owns the other half, the part about the live client and the clock:
//
//   * `isOpen()` is a *method* on the live client, not a reactive value, so the
//     state is sampled rather than computed: at mount, at the edge of the grace
//     window, and then on a one-second tick - the tick is what notices a socket
//     that closed without sending anything;
//   * `refresh()` lets the caller sample right now - the shell calls it when a
//     frame lands, which is what takes `[data-boot-stale]` down on the very
//     first live frame instead of on the next tick;
//   * the timer and the grace timeout are cleared in `onBeforeUnmount`, so an
//     unmounted shell leaves no interval behind.
//
// The moment is formatted here and only here: `localClock` prints the instant
// in the reader's own zone. The badge adds the words (see its own template),
// so the two languages are two strings in the catalogue, not a branch here.

import { onBeforeUnmount, onMounted, ref, type Ref } from "vue";

import { localClock } from "@/shared/lib";

/** The three states of the header indicator; the value of `data-freshness`. */
export type FreshnessState = "connecting" | "live" | "offline";

/** How long the shell waits before calling a closed socket offline. */
export const CONNECT_GRACE_MS = 500;

/** What the composable reads: the rule, the moment's chain and the socket. */
export interface FreshnessSources {
  /** Whether a socket is open right now. */
  isOpen: () => boolean;
  /** The rule: which of the three states applies, given the socket and elapsed time. */
  resolve: (socketOpen: boolean, elapsedMs: number) => FreshnessState;
  /** The moment's stamp, or `null` when no source can vouch for one. */
  moment: () => string | null;
  /**
   * Whether the value on screen is still the boot document's, or a block the
   * server itself flagged: the source of `[data-boot-stale]`. It says nothing
   * about the transport.
   */
  stale: () => boolean;
}

/** What the badge prints. */
export interface FreshnessView {
  /** Which of the three states applies; the value of `data-freshness`. */
  state: FreshnessState;
  /** The caption's i18n key. */
  labelKey: string;
  /** The data's own moment as a local clock time ("15:26"); `""` when there is none. */
  moment: string;
  /** Whether `[data-boot-stale]` belongs on the element. */
  bootStale: boolean;
}

/** What `useFreshness` returns: the reactive view and the sampler. */
export interface UseFreshness {
  /** The badge's content; re-computed on the tick and on `refresh()`. */
  view: Ref<FreshnessView>;
  /** Re-reads the socket and the clock; the shell calls it on new frames. */
  refresh: () => void;
}

/** How often the badge re-reads a non-reactive `isOpen()`. */
const TICK_MS = 1000;

/** The caption key per state; one key each, no composition in the template. */
const LABEL_KEYS: Record<FreshnessState, string> = {
  connecting: "freshness.connecting",
  live: "freshness.live",
  offline: "freshness.offline",
};

/**
 * Samples the three states for as long as the calling component lives.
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
    return {
      state,
      labelKey: LABEL_KEYS[state],
      // No moment is an absent moment: the badge draws nothing after the
      // caption rather than a dash, and never a zero.
      moment: stamp === null ? "" : localClock(stamp),
      bootStale: sources.stale(),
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
