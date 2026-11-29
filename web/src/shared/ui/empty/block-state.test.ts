// Owner test for the shared empty section (redesign-foundation R17.3, R17.4,
// R17.6).
//
// One scenario per state, plus the two things a caller may get wrong:
//
//   * `blockState` turns the store's two readings into three phases - no
//     fourth, and a block that arrived keeps `loaded` even with an error;
//   * `countedLabel` prints `DASH` before the block arrives and a real "0 of N"
//     once it has, because a count of zero is not an absence;
//   * `EmptyState` renders its three kinds with distinct classes and prints
//     only what it was handed - it owns no sentences;
//   * `BlockError` carries the code on `data-block-error`.

import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import { DASH } from "@/shared/lib";

import { BlockError, EmptyState, blockState, countedLabel } from "./index";

describe("blockState: two readings, three phases", () => {
  it("has not arrived and no error: loading", () => {
    expect(blockState(false, null)).toEqual({ phase: "loading", error: null });
  });

  it("has not arrived and an error: failed, with the failure kept", () => {
    const failure = { code: "read-failed", message: "no" };
    expect(blockState(false, failure)).toEqual({ phase: "failed", error: failure });
  });

  it("has arrived: loaded, and an error rides along instead of replacing it", () => {
    expect(blockState(true, null)).toEqual({ phase: "loaded", error: null });
    const failure = { code: "late", message: "still readable" };
    expect(blockState(true, failure)).toEqual({ phase: "loaded", error: failure });
  });
});

describe("countedLabel: a dash before the block, a real zero after it", () => {
  it("prints the dash while the block has not arrived", () => {
    expect(countedLabel("loading", 0, 12, "of", DASH)).toBe(DASH);
    expect(countedLabel("failed", 0, null, "of", DASH)).toBe(DASH);
  });

  it("prints a real zero once the block is loaded", () => {
    expect(countedLabel("loaded", 0, 12, "of", DASH)).toBe("0 of 12");
    expect(countedLabel("loaded", 3, 12, "of", DASH)).toBe("3 of 12");
  });
});

describe("EmptyState: three kinds, no sentences of its own", () => {
  it("renders the three kinds with distinct classes", () => {
    for (const kind of ["empty", "unavailable", "loading"] as const) {
      const wrapper = mount(EmptyState, { props: { kind, for: "overview.kpi" } });
      expect(wrapper.classes()).toContain(`empty-state--${kind}`);
      expect(wrapper.attributes("data-empty-for")).toBe("overview.kpi");
      wrapper.unmount();
    }
  });

  it("prints nothing but what the slots hand it", () => {
    const wrapper = mount(EmptyState, {
      props: { kind: "empty", for: "tasks.rows" },
      slots: { title: "No rows", body: "The filter matches nothing.", action: "Reset" },
    });
    expect(wrapper.find("h3").text()).toBe("No rows");
    expect(wrapper.find("p").text()).toBe("The filter matches nothing.");
    expect(wrapper.find(".empty-state__action").text()).toBe("Reset");
    wrapper.unmount();

    const bare = mount(EmptyState, { props: { kind: "loading" } });
    expect(bare.text()).toBe("");
    bare.unmount();
  });
});

describe("BlockError: the code is the contract", () => {
  it("carries the code on data-block-error, and the sentence from the slot", () => {
    const wrapper = mount(BlockError, { props: { code: "collector-failed" } });
    expect(wrapper.attributes("data-block-error")).toBe("collector-failed");
    // With no slot the code itself is the fallback: never an empty line.
    expect(wrapper.text()).toBe("collector-failed");
    wrapper.unmount();

    const named = mount(BlockError, { props: { code: "collector-failed" }, slots: { default: "src/x: failed" } });
    expect(named.text()).toBe("src/x: failed");
    named.unmount();
  });
});
