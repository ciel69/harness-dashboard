// The ink system's two arithmetic helpers: the ramp's end and a tint's channels.
//
// `rampStep` exists because `RAMP[0]` *is* the accent: a builder that wraps the
// ramp with `index % RAMP.length` paints a second lime, and the sessions chart
// draws six runtimes. `inkAlpha` exists because a filled cell is a tint of the
// ink that owns its state, and spelling the channels by hand is a second copy of
// the palette in a slice.
//
// Both are tested here rather than through a widget: they are the contract
// every chart builder leans on, and a builder test that re-states their output
// would pin the copy instead of the rule.

import { describe, expect, it } from "vitest";

import { INK, RAMP, inkAlpha, rampStep } from "./ink";

describe("rampStep", () => {
  it("walks the ramp in order and never repeats a step", () => {
    expect([0, 1, 2, 3].map(rampStep)).toEqual([...RAMP]);
    expect(new Set([0, 1, 2, 3].map(rampStep)).size).toBe(RAMP.length);
  });

  it("gives one lime and only one, however many parts a stack has", () => {
    const colours = Array.from({ length: 8 }, (_, index) => rampStep(index));
    expect(colours.filter((colour) => colour === INK.accent)).toHaveLength(1);
    expect(INK.accent).toBe(RAMP[0]);
  });

  it("ends the ramp in the neutral rather than wrapping onto its first step", () => {
    expect(rampStep(RAMP.length)).toBe(INK.gray);
    expect(rampStep(RAMP.length + 3)).toBe(INK.gray);
    expect(rampStep(RAMP.length)).not.toBe(rampStep(0));
  });
});

describe("inkAlpha", () => {
  it("reduces a hex ink to its channels at the asked alpha", () => {
    expect(inkAlpha("#cdf564", 0.18)).toBe("rgba(205, 245, 100, 0.18)");
    expect(inkAlpha("#ff6b6b", 0.14)).toBe("rgba(255, 107, 107, 0.14)");
  });

  it("reads the rgba() inks the system also carries", () => {
    expect(inkAlpha(INK.series2, 0.5)).toBe("rgba(124, 196, 255, 0.5)");
    expect(inkAlpha("rgb(10, 20, 30)", 0.25)).toBe("rgba(10, 20, 30, 0.25)");
  });

  it("keeps the alpha it was asked for, whatever the input's own alpha was", () => {
    expect(inkAlpha("rgba(1, 2, 3, 0.9)", 0.1)).toBe("rgba(1, 2, 3, 0.1)");
  });
});
