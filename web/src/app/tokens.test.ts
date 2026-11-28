// Owner test for the palette (redesign-foundation R16.2).
//
// The contrast numbers in `design.md` are the acceptance criterion, not a
// decoration: a token that drops below 4.5 : 1 on the surface it actually sits
// on makes a caption unreadable, and nothing in the build would say so. This
// test reads `tokens.css` itself - not a copy of the table - resolves the
// aliases, and re-computes WCAG 2.1 contrast for every sampling rectangle the
// design lists, with the design's own tolerance.
//
// It also pins the shape of the palette: the new tokens exist, the aliases
// still resolve to their semantic colour, and `--lift` is gone (the rule is
// "a border or a shadow, never both", and `--lift` was both).

import fs from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const CSS = fs.readFileSync(path.join(import.meta.dirname, "styles", "tokens.css"), "utf8");

/** Every `--name: value;` declaration in the file, value trimmed. */
function declarations(): Map<string, string> {
  const found = new Map<string, string>();
  for (const match of CSS.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) {
    found.set(match[1], match[2].trim());
  }
  return found;
}

const TOKENS = declarations();

/** A token's value, following `var(--x)` one hop at a time. */
function value(name: string): string | undefined {
  let current = TOKENS.get(name);
  for (let hop = 0; current !== undefined && hop < 8; hop += 1) {
    const reference = current.match(/^var\(--([\w-]+)\)$/);
    if (reference === null) return current;
    current = TOKENS.get(reference[1]);
  }
  return current;
}

/** `#rrggbb` to WCAG relative luminance. */
function luminance(hex: string): number {
  const body = hex.replace("#", "");
  const channels = [0, 2, 4].map((index) => parseInt(body.slice(index, index + 2), 16) / 255);
  const linear = channels.map((value) =>
    value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4),
  );
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

/** WCAG 2.1 contrast between two hex colours. */
function contrast(foreground: string, background: string): number {
  const left = luminance(foreground);
  const right = luminance(background);
  return (Math.max(left, right) + 0.05) / (Math.min(left, right) + 0.05);
}

/** The surfaces from the design's table, by token name. */
const BG = "bg";
const PANEL = "panel";
const PANEL_2 = "panel-2";

/** The design's own numbers: [ink, surface, ratio]. */
const PAIRS: Array<[string, string, number]> = [
  ["ink", BG, 16.1],
  ["ink", PANEL, 14.7],
  ["ink", PANEL_2, 13.61],
  ["muted", BG, 7.39],
  ["muted", PANEL, 6.74],
  ["muted", PANEL_2, 6.24],
  ["dim", BG, 5.82],
  ["dim", PANEL, 5.31],
  ["dim", PANEL_2, 4.92],
  ["accent", BG, 8.25],
  ["accent", PANEL, 7.53],
  ["accent", PANEL_2, 6.97],
  ["pos", BG, 10.03],
  ["pos", PANEL, 9.15],
  ["pos", PANEL_2, 8.47],
  ["warn", BG, 9.22],
  ["warn", PANEL, 8.42],
  ["warn", PANEL_2, 7.79],
  ["neg", BG, 7.5],
  ["neg", PANEL, 6.85],
  ["neg", PANEL_2, 6.34],
  ["gray", BG, 9.12],
  ["gray", PANEL, 8.32],
  ["gray", PANEL_2, 7.7],
  // The chip inks against their own tinted backgrounds: 11 px text needs the
  // full 4.5, and the saturated status colour next to them would only reach
  // 4.2 : 1 - which is why these inks are separate tokens.
  ["chip-red-ink", "", 10.6],
  ["chip-yellow-ink", "", 10.66],
  ["chip-green-ink", "", 10.58],
  ["chip-gray-ink", "", 10.58],
];

/** The chip backgrounds as the design derives them (`--panel` under a tint). */
const CHIP_BACKGROUNDS: Record<string, string> = {
  "chip-red-ink": "#2e2732",
  "chip-yellow-ink": "#2d2c28",
  "chip-green-ink": "#1b3234",
  "chip-gray-ink": "#212b38",
};

describe("tokens: the palette's contrast", () => {
  it("holds every sampled pair at the design's number, within 0.05", () => {
    for (const [foreground, surface, expected] of PAIRS) {
      const ink = value(foreground);
      expect(ink, `--${foreground} exists`).toBeDefined();
      const background = surface === "" ? CHIP_BACKGROUNDS[foreground] : value(surface);
      expect(background, `--${surface || foreground}'s background exists`).toBeDefined();
      const measured = contrast(ink as string, background as string);
      expect(
        Math.abs(measured - expected),
        `${foreground} on ${surface || "its chip background"}: ${measured.toFixed(2)} vs ${expected}`,
      ).toBeLessThanOrEqual(0.05);
    }
  });

  it("keeps every text pair at or above 4.5 : 1", () => {
    for (const [foreground, surface] of PAIRS) {
      const background = surface === "" ? CHIP_BACKGROUNDS[foreground] : value(surface);
      const measured = contrast(value(foreground) as string, background as string);
      expect(measured, `${foreground} on ${surface || "its chip background"}`).toBeGreaterThanOrEqual(4.5);
    }
  });
});

describe("tokens: the palette's shape", () => {
  it("declares every surface, ink and status token the design names", () => {
    const required = [
      "bg",
      "bg-rail",
      "panel",
      "panel-2",
      "raised",
      "ink",
      "muted",
      "dim",
      "accent",
      "pos",
      "warn",
      "neg",
      "gray",
      "line",
      "line-soft",
      "line-2",
      "chip-red-ink",
      "chip-yellow-ink",
      "chip-green-ink",
      "chip-gray-ink",
      "space-1",
      "space-2",
      "space-3",
      "space-4",
      "space-6",
      "space-8",
      "space-12",
      "radius",
      "radius-sm",
      "radius-pill",
      "type-display-size",
      "type-figure-lg-size",
      "type-figure-size",
      "type-title-size",
      "type-panel-size",
      "type-body-size",
      "type-small-size",
      "type-micro-size",
      "elevation-0",
      "elevation-1",
      "ease-out",
      "ease-in-out",
      "dur-fast",
      "dur-enter",
      "rail-wide",
      "rail-narrow",
      "top-bar-h",
      "content-max",
    ];
    for (const name of required) expect(TOKENS.has(name), `--${name} is declared`).toBe(true);
  });

  it("keeps the old names as aliases of the semantic colour", () => {
    expect(value("text")).toBe(value("ink"));
    expect(value("red")).toBe(value("neg"));
    expect(value("yellow")).toBe(value("warn"));
    expect(value("green")).toBe(value("pos"));
    expect(value("blue")).toBe(value("accent"));
    expect(value("amber")).toBe(value("warn"));
  });

  it("retires --lift: an element has a border or a shadow, never both", () => {
    expect(CSS).not.toMatch(/--lift\s*:/);
    expect(value("elevation-0")).toBe("none");
  });

  it("stays a dark theme on the new --dim", () => {
    expect(CSS).toMatch(/color-scheme:\s*dark/);
    expect(value("dim")).toBe("#7f91a5");
  });
});
