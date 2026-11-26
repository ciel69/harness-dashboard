// `useLiveBlocks` - the open page's blocks on the live socket.
//
// The shell knows which blocks the page wants (`[meta.shell, ...route.blocks]`)
// and nothing else; this composable owns the rest:
//
//   * **One client, one socket.** The first subscriber creates the live client
//     and the last one to leave closes it - a hidden tab's `visibilitychange`
//     is the client's own business, not this layer's.
//   * **The subscription is a set, and a route change is its difference.** Going
//     from `overview` to `money` shares five blocks and adds two; the shared
//     ones are already wanted on the socket and are not sent again (a repeat
//     would be a redundant round trip and, with `have`, a frame the server has
//     to decide about). Only the leaves are unsubscribed and only the arrivals
//     subscribed.
//   * **`[]` is `meta.shell` and nothing else.** A page with `blocks: []`
//     reads `/api/otel/*`; it still wants the shell block (`sources`,
//     `summary.build`, `allowRun` are the chrome's) but no board data.
//   * **Frames reach the store, not the page.** Every `block` frame is folded in
//     through `store.applyBlock` (which merges and stamps), every `error` frame
//     through `store.applyError`, and both `hello` and `ping` are dropped here -
//     they are liveness, and the client already treats them as proof of life.
//
// `ids` is a function, not a list: the shell passes a function of the current
// route, so a navigation re-evaluates it without this composable watching the
// router itself. Frames are folded into the `app-state` store, which is the one
// copy of the board in the client (a Pinia singleton, so no board is passed
// in). The returned `isOpen()` is the owner test's window onto the socket's
// state.
//
// Cleanup: a Vue scope disposes the subscription and, once the last subscriber
// is gone, the client; a caller with no scope (a test, a plain module) simply
// stops receiving frames when it unsubscribes.

import { getCurrentScope, onScopeDispose } from "vue";

import { useAppState } from "../../../entities/app-state";
import { createLiveClient } from "../../../shared/api";
import type { LiveClient, LiveClientOptions, LiveFrame } from "../../../shared/api";

/** The store surface this composable needs; `useAppState()` satisfies it. */
export interface LiveBoard {
  applyBlock(frame: Extract<LiveFrame, { type: "block" }>): void;
  applyError(frame: Extract<LiveFrame, { type: "error" }>): void;
}

/** The shell block every route subscribes to, whatever the page reads. */
export const SHELL_BLOCK = "meta.shell";

/** What `useLiveBlocks` returns: the socket's state, for the owner test. */
export interface UseLiveBlocks {
  /** Whether a socket is currently open. */
  isOpen(): boolean;
  /**
   * Re-reads `ids()` and sends only the difference: the new ids are
   * subscribed, the dropped ones unsubscribed. Called once at creation; a shell
   * calls it after a route change (and passes `immediate: false` before its
   * first render if the socket must not open earlier).
   */
  sync(): void;
  /** Detaches and closes the client (also run by the scope's dispose). */
  stop(): void;
}

/** What `useLiveBlocks` may be given: the client's options plus wiring. */
export interface UseLiveBlocksOptions extends LiveClientOptions {
  /** Whether to subscribe at creation; `false` lets the shell call `sync()`. */
  immediate?: boolean;
}

/**
 * The full id set a route wants: the shell block plus the page's own blocks,
 * deduplicated, the shell first. `blocks` absent is a page that has not
 * migrated - it asks for the shell alone and the shell reads the old board on
 * its own; `blocks: []` is a page that wants no data at all.
 */
export function liveIdsFor(blocks: readonly string[] | undefined): string[] {
  const ids: string[] = [SHELL_BLOCK];
  for (const id of blocks ?? []) {
    if (!ids.includes(id)) ids.push(id);
  }
  return ids;
}

/**
 * Subscribes `ids()` on the live socket and feeds the frames into the
 * `app-state` store.
 *
 * The signature is the design's (`design.md:357`): the ids reader and the
 * client's options. The store is a Pinia singleton, so it is resolved here
 * (`useAppState()`) rather than passed in; a second store in a test is
 * `setActivePinia`. `options` is `createLiveClient`'s plus `immediate`: a test
 * passes a fake `WebSocketCtor` and a `document` it controls, and the shell
 * passes `immediate: false` so the socket opens only after its first commit.
 * The client is created on the first `sync()` and closed by `stop()` (the
 * scope's dispose), so an unmounted shell leaves no socket.
 */
export function useLiveBlocks(
  ids: () => readonly string[],
  options: UseLiveBlocksOptions = {},
): UseLiveBlocks {
  const board: LiveBoard = useAppState();
  let client: LiveClient | null = null;
  let detach: (() => void) | null = null;
  let wanted = new Set<string>();
  let disposed = false;

  const onFrame = (frame: LiveFrame): void => {
    if (frame.type === "block") board.applyBlock(frame);
    else if (frame.type === "error") board.applyError(frame);
    // `hello`, `ping` and `job` stop here: the last one belongs to
    // `subscribeJobs`, which the client itself calls before any handler.
  };

  /** Brings the socket's subscription in line with `ids()`. */
  const sync = (): void => {
    if (disposed) return;
    const next = new Set(ids());
    const added = [...next].filter((id) => !wanted.has(id));
    const removed = [...wanted].filter((id) => !next.has(id));
    wanted = next;
    if (client === null) {
      // Created lazily: a page that never mounts opens no socket.
      client = createLiveClient(options);
      detach = client.on(onFrame);
    }
    if (added.length > 0) client.subscribe(added);
    if (removed.length > 0) client.unsubscribe(removed);
  };

  const stop = (): void => {
    if (disposed) return;
    disposed = true;
    detach?.();
    detach = null;
    client?.close();
    client = null;
  };

  if (options.immediate !== false) sync();
  if (getCurrentScope()) onScopeDispose(stop);

  return { isOpen: () => client !== null && client.isOpen(), sync, stop };
}