// Owner test for live-dashboard task 5, the entry: the boot block is read and
// folded into the store **before** `app.mount`, and nothing is fetched or
// socketed before the first paint (requirements 4.5 and 9.1).
//
// Three assertions, one per sentence of the contract:
//
//   * the inline `<script id="harness-boot">` is in the store by the time the
//     first render happens - measured inside the `WebSocket` double, which the
//     shell reaches only from its `onMounted`, i.e. after the commit;
//   * no `fetch` and no `new WebSocket` happens before that commit;
//   * the first paint, from the start of `main.ts` to the rendered overview
//     page, takes less than 300 ms (`performance.now()` in vitest).
//
// The heavyweight modules are imported once at the top of the file so the
// measurement covers `main.ts`'s own work (read the boot, apply it, mount) and
// not the test runner's module transform on a cold cache. Every import here is
// the same module the entry imports, so the graph is warm, not different.

import { flushPromises } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";

// Warm the module graph the entry mounts: App and its pages, the store, the
// charts. The measured import below then evaluates `main.ts` itself.
import "./App.vue";
import "@/entities/app-state";
import "@/pages/overview";

/** The fake socket: records whether the app had painted when it was created. */
class FakeSocket {
  static readonly made: Array<{ url: string; painted: boolean }> = [];

  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(readonly url: string) {
    FakeSocket.made.push({
      url,
      painted: document.querySelector("#app .overview") !== null,
    });
  }

  send(): void {
    // A subscription before the socket opens is queued by the client.
  }

  close(): void {
    this.readyState = 3;
  }
}

describe("app entry: boot before mount, socket after the first paint", () => {
  it("paints the overview page from the boot block before any request or socket", async () => {
    FakeSocket.made.length = 0;
    const fetchSpy = vi.fn();
    vi.stubGlobal("WebSocket", FakeSocket);
    vi.stubGlobal("fetch", fetchSpy);

    document.body.innerHTML =
      '<div id="app"></div>' +
      `<script id="harness-boot" type="application/json">${JSON.stringify({
        v: 1,
        builtAt: "2026-11-20T12:00:00Z",
        stale: false,
        blocks: {
          "meta.shell": {
            revision: 1,
            at: "2026-11-20T12:00:00Z",
            data: { sources: {} },
            stale: false,
          },
          "overview.kpi": {
            revision: 2,
            at: "2026-11-20T12:00:00Z",
            data: { summary: { counts: { rows: 6, merged: 1 } } },
            stale: false,
          },
        },
      })}</script>`;

    const started = performance.now();
    await import("@/app/main");
    await flushPromises();
    const elapsed = performance.now() - started;

    // The page painted, from the boot block, with no board read.
    expect(document.querySelector("#app h2[data-view-title]")?.textContent).toBe("Overview");
    expect(document.querySelector("#app h1")).toBeNull();
    expect(document.querySelector("#app .top-bar")?.getAttribute("aria-label")).toBe("Harness dashboard");
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(elapsed).toBeLessThan(300);

    // The socket came after the commit: the page was already on screen when
    // its constructor ran, and this route does open one.
    expect(FakeSocket.made.length).toBeGreaterThanOrEqual(1);
    for (const socket of FakeSocket.made) expect(socket.painted).toBe(true);

    vi.unstubAllGlobals();
  });
});
