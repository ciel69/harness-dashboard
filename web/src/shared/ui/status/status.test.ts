// Owner test for the severity scale (redesign-foundation R16.1, R16.4).
//
// Three sentences, one per thing the scale promises:
//
//   * six values produce six distinct captions, and the three "no estimate"
//     values share one grey - the word is what tells them apart;
//   * the tone table covers exactly four tones, so no estimated value shares a
//     colour with another one;
//   * a value outside the six reads as `unknown`, so a board that invents a
//     seventh word degrades to a readable chip.

import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages } from "@/shared/i18n";

import { Chip, STATUS_KEYS, TONE_OF, UNESTIMATED_KEYS, type StatusKey } from "./index";

const EN: Record<string, string> = {
  "status.red": "over limit",
  "status.yellow": "near limit",
  "status.green": "within limit",
  "status.sparse": "few samples",
  "status.unknown": "no data",
  "status.neutral": "no limit",
};

beforeEach(() => {
  document.body.innerHTML = "";
  window.localStorage.clear();
  registerMessages("en", EN);
});

describe("severity: six values, four tones", () => {
  it("draws all six, each with its own caption", () => {
    const captions = STATUS_KEYS.map((status) => {
      const wrapper = mount(Chip, { props: { status } });
      const text = wrapper.find(".chip__text").text();
      expect(wrapper.attributes("data-status")).toBe(status);
      wrapper.unmount();
      return text;
    });
    expect(captions).toEqual([
      "over limit",
      "near limit",
      "within limit",
      "few samples",
      "no data",
      "no limit",
    ]);
    expect(new Set(captions).size).toBe(6);
  });

  it("maps the six values onto exactly four tones", () => {
    const tones = new Set(STATUS_KEYS.map((status) => TONE_OF[status]));
    expect([...tones].sort()).toEqual(["gray", "green", "red", "yellow"]);
    // The three estimated values keep a tone of their own: no colour serves two.
    const estimated = STATUS_KEYS.filter((status) => !UNESTIMATED_KEYS.includes(status));
    expect(new Set(estimated.map((status) => TONE_OF[status])).size).toBe(estimated.length);
  });

  it("gives the three 'no estimate' values one grey and three words", () => {
    for (const status of UNESTIMATED_KEYS) expect(TONE_OF[status]).toBe("gray");
    const words = UNESTIMATED_KEYS.map((status: StatusKey) => EN[`status.${status}`]);
    expect(new Set(words).size).toBe(3);
  });

  it("reads a value outside the six as unknown", () => {
    const wrapper = mount(Chip, { props: { status: "orange" } });
    expect(wrapper.attributes("data-status")).toBe("unknown");
    expect(wrapper.attributes("data-tone")).toBe("gray");
    expect(wrapper.text()).toBe("no data");
    wrapper.unmount();
  });

  it("can carry a figure instead of a caption", () => {
    const wrapper = mount(Chip, { props: { status: "red", label: false }, slots: { default: "3" } });
    expect(wrapper.text()).toBe("3");
    expect(wrapper.attributes("data-tone")).toBe("red");
    wrapper.unmount();
  });

  it("replaces the caption with the slot, with the default label on", () => {
    // The contract the header states: the slot wins over `label`, so a caller
    // that supplies its own word gets that word alone. `label: false` cannot
    // see this - it suppresses the caption regardless - which is why this case
    // leaves `label` at its default.
    const wrapper = mount(Chip, { props: { status: "sparse" }, slots: { default: "none" } });

    expect(wrapper.text()).toBe("none");
    // The catalogue word for this status is NOT printed beside it.
    expect(wrapper.text()).not.toContain(EN["status.sparse"]);
    expect(wrapper.text()).not.toContain("few samples");
    expect(wrapper.find(".chip__slot").text()).toBe("none");
    expect(wrapper.find(".chip__text").exists()).toBe(false);
    // The tone still comes from the status, not from the caller's word.
    expect(wrapper.attributes("data-status")).toBe("sparse");
    expect(wrapper.attributes("data-tone")).toBe("gray");
    wrapper.unmount();
  });

  it("prints the caption alone when no slot is passed", () => {
    const wrapper = mount(Chip, { props: { status: "sparse" } });
    expect(wrapper.text()).toBe(EN["status.sparse"]);
    expect(wrapper.find(".chip__text").exists()).toBe(true);
    expect(wrapper.find(".chip__slot").exists()).toBe(false);
    wrapper.unmount();
  });
});
