// The client's entry, as the page will run it: importing it mounts the app
// into `#app` and must not throw. Once the shell exists (task 12) this test
// still holds - the entry stays the one module that owns the mount.

import { describe, expect, it } from "vitest";

describe("app entry", () => {
  it("mounts into #app without throwing", async () => {
    document.body.innerHTML = '<div id="app"></div>';
    await expect(import("@/app/main")).resolves.toBeTypeOf("object");
    // Vue replaces the mount point's children with the app's tree; an empty
    // render leaves the element itself in place and nothing thrown.
    expect(document.getElementById("app")).not.toBeNull();
  });
});
