// The `/api/state` board, as a Pinia store - the one copy of it in the client.
//
// Everything above `entities` (pages, widgets, features) reads the board here
// and nothing fetches it itself: "where does a page get its data" has one
// answer, and the answer is this store. The transport stays in `shared/api`
// (`state-client` owns the ETag cache, `contracts` owns the answer shape).
//
// The behaviours the legacy client had, and the two rules that keep them:
//
//   * **`loadAll()` reads the whole board.** A 2xx answer *replaces* what we
//     hold - it is a complete snapshot, and merging it onto the old one would
//     keep a section the server has dropped. A 304 keeps what we hold: it is a
//     successful validation, not an empty board. A non-2xx (or a dead network)
//     keeps what we hold and sets `error` with the server's text: the page
//     shows a banner over the last good board instead of going blank.
//   * **`refreshSections(names)` reads `?sections=<names>` and merges.** One
//     request for the names that moved (`?sections=a,b` - the server's own
//     spelling in `harness/views/sections.py`; `fetchState` takes the whole
//     query string), and the answer is folded in by path (`merge.ts`), so the
//     rest of the board - and the rest of `summary` - survives a partial
//     answer.
//
// `data` is a `shallowRef`. The payload is a document that is never edited in
// place (Requirement 4.6): derived fields are `computed` in the page, not
// written into `ledger[]`. A deep `ref` would make every row of the ledger a
// reactive object and pay for proxy traps on reads nobody observes; a shallow
// one makes a change exactly "a new payload object", which is also what the
// merge produces.
//
// The guards (`asArray`, `asNumber`, `isVolatile`) are returned by the store
// as well as exported from the slice, so a page that already has the store does
// not need a second import for the readers of a block.

import { defineStore } from "pinia";
import { shallowRef } from "vue";

import { fetchState } from "../../../shared/api";
import type { StateAnswer } from "../../../shared/api";

import { asArray, asNumber, isVolatile } from "./guards";
import { mergeSections } from "./merge";
import type { StatePayload } from "./merge";

/** The store's id. Named once so a test reset and the app agree on it. */
export const APP_STATE_ID = "app-state";

/** A non-2xx answer's text, or a status line when the body has none. */
function answerError(answer: StateAnswer<StatePayload>): string {
  const body = answer.json as { error?: unknown } | null;
  if (body && typeof body === "object" && typeof body.error === "string" && body.error) {
    return body.error;
  }
  return `/api/state answered ${answer.status}`;
}

/** The message of a thrown request (network down, DNS, an abort). */
function thrownMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/** The names to ask for in `?sections=`; empty words are dropped. */
function cleanNames(names: readonly string[]): string[] {
  return names.map((name) => String(name).trim()).filter((name) => name !== "");
}

export const useAppState = defineStore(APP_STATE_ID, () => {
  /** The board. A new object on every change; never edited in place. */
  const data = shallowRef<StatePayload | null>(null);
  /** A read is in flight (the banner and the spinner read this). */
  const loading = shallowRef(false);
  /** The last read's failure, or `null`. A later success clears it. */
  const error = shallowRef<string | null>(null);

  /** Reads the whole board. Resolves to `true` when the board moved. */
  async function loadAll(): Promise<boolean> {
    loading.value = true;
    try {
      const answer = await fetchState<StatePayload>();
      if (answer.status === 304) {
        // Validation of what we hold: nothing to replace, nothing to report.
        error.value = null;
        return false;
      }
      if (answer.status < 200 || answer.status >= 300 || !answer.json) {
        error.value = answerError(answer);
        return false;
      }
      data.value = { ...answer.json };
      error.value = null;
      return true;
    } catch (failure) {
      error.value = thrownMessage(failure);
      return false;
    } finally {
      loading.value = false;
    }
  }

  /**
   * Reads the named sections in one request and merges the answer into the
   * board. An empty list has nothing to read and does nothing. Resolves to
   * `true` when the board moved.
   */
  async function refreshSections(names: readonly string[]): Promise<boolean> {
    const wanted = cleanNames(names);
    if (wanted.length === 0) return false;
    loading.value = true;
    try {
      const answer = await fetchState<StatePayload>(`?sections=${wanted.join(",")}`);
      if (answer.status === 304) {
        error.value = null;
        return false;
      }
      if (answer.status < 200 || answer.status >= 300 || !answer.json) {
        error.value = answerError(answer);
        return false;
      }
      data.value = mergeSections(data.value, answer.json);
      error.value = null;
      return true;
    } catch (failure) {
      error.value = thrownMessage(failure);
      return false;
    } finally {
      loading.value = false;
    }
  }

  return { data, loading, error, loadAll, refreshSections, asArray, asNumber, isVolatile };
});
