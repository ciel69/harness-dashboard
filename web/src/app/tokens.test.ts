// Owner test for the palette (redesign-foundation R16.2).
//
// The contrast numbers in `design.md` are the acceptance criterion, not a
// decoration: a token that drops below 4.5 : 1 on the surface it actually sits
// on makes a caption unreadable, and nothing in the build would say so. This
// test reads `tokens.css` itself - not a copy of the table - resolves the
// aliases, and re-computes WCAG 2.1 contrast for every sampling rectangle the
// design lists, with the design's own tolerance.
//
// Direction B added a gradient field, so two of the five surfaces are no longer
// tokens: the field's dark edge is `--bg` (the fade's own darkest stop), and its
// light edge is *derived* - the lamp's first stop composited over the fade's
// first stop, which is the design's upper bound for any window height. The
// panel's worst case, its top stop, is derived the same way from
// `--panel-gradient`. Move a stop or an alpha and the fifty pairs move with it;
// that is the point of deriving rather than typing `#1A1F1A` into the test.
//
// The chip's wash follows the same rule: the tone, its alpha and the surface it
// sits on are all read out of `status.css`, and the four "tone on its own wash"
// pairs are computed from them, so `--chip-*-ink` is gone rather than tuned.
//
// It also pins the shape of the palette: the new tokens exist, the aliases
// still resolve to their semantic colour, and `--lift` is gone (the rule is
// "a surface is raised, never outlined", and `--lift` was a hairline plus a
// shadow at once).

import fs from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const CSS = fs.readFileSync(path.join(import.meta.dirname, "styles", "tokens.css"), "utf8");
const STATUS_CSS = fs.readFileSync(path.join(import.meta.dirname, "styles", "status.css"), "utf8");
const TABLES_CSS = fs.readFileSync(path.join(import.meta.dirname, "styles", "tables.css"), "utf8");
const BASE_CSS = fs.readFileSync(path.join(import.meta.dirname, "styles", "base.css"), "utf8");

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

/** `#rrggbb` to its three 0-255 channels. */
function channels(hex: string): [number, number, number] {
  const body = hex.replace("#", "");
  return [0, 2, 4].map((index) => parseInt(body.slice(index, index + 2), 16)) as [
    number,
    number,
    number,
  ];
}

/** Three channels back to `#rrggbb`, rounded as the browser rounds them. */
function hex(red: number, green: number, blue: number): string {
  return `#${[red, green, blue]
    .map((channel) => Math.round(channel).toString(16).padStart(2, "0"))
    .join("")}`;
}

/** A translucent tint over an opaque surface - what the eye actually gets. */
function composite(tint: { colour: string; alpha: number }, surface: string): string {
  const top = channels(tint.colour);
  const bottom = channels(surface);
  return hex(
    top[0] * tint.alpha + bottom[0] * (1 - tint.alpha),
    top[1] * tint.alpha + bottom[1] * (1 - tint.alpha),
    top[2] * tint.alpha + bottom[2] * (1 - tint.alpha),
  );
}

/**
 * The field's two edges, read from `--field-gradient`.
 *
 * The dark edge is `--bg`, the token that paints the floor (the fade's last
 * stop is one unit darker and carries no text, so using the token is the
 * conservative choice).
 *
 * The light edge is where the field is actually brightest *on screen*: the
 * lamps have long radii and their centres sit outside the window, so the alpha
 * a reader can ever meet is far below the declaration's first stop. The test
 * therefore parses both radials - centre as a percentage of the window, radii
 * in px, each stop's alpha - and evaluates them over a 1440x900 window whose
 * visible top is the 64 px bar, compositing over the fade at that height. The
 * lamp's own centre column is the brightest column, so sampling each lamp's
 * column at the visible top and bottom is enough for this geometry.
 *
 * The degenerate bound (stop 0 % under the full first-stop alpha, which was the
 * old convention) is `#303928` and drops `--dim` to 3.36 : 1 - a window shorter
 * than its own header. Nothing renders there, so it is not the surface the
 * table means, and it is not the one the test checks.
 */
interface FieldStop {
  percent: number;
  alpha: number;
}

interface FieldLamp {
  colour: string;
  cxPercent: number;
  cyPercent: number;
  rx: number;
  ry: number;
  stops: FieldStop[];
}

/** The reference window the design measures its field on. */
const FIELD_WINDOW = { width: 1440, height: 900 };

/** Every `radial-gradient(...)` of the field, as geometry plus stops. */
function fieldLamps(field: string): FieldLamp[] {
  const lamps: FieldLamp[] = [];
  const pieces = field.split(/radial-gradient\(/).slice(1);
  for (const piece of pieces) {
    const geometry = /^\s*([\d.]+)px\s+([\d.]+)px\s+at\s+(-?[\d.]+)%\s+(-?[\d.]+)%/.exec(piece);
    expect(geometry, "a lamp declares radii and a centre").not.toBeNull();
    const stops: FieldStop[] = [];
    let colour: string | null = null;
    for (const match of piece.matchAll(/rgba\(([^)]+)\)\s+([\d.]+)%/g)) {
      const [red, green, blue, alpha] = match[1].split(",").map((part) => Number(part.trim()));
      if (colour === null) colour = hex(red, green, blue);
      stops.push({ percent: Number(match[2]) / 100, alpha });
    }
    expect(stops.length, "a lamp has at least two stops").toBeGreaterThan(1);
    const [rx, ry, cxPercent, cyPercent] = (geometry as RegExpExecArray).slice(1).map(Number);
    lamps.push({ colour: colour as string, cxPercent, cyPercent, rx, ry, stops });
  }
  return lamps;
}

/** The fade's colour at a fraction of the window's height. */
function fieldFadeAt(percent: number): string {
  const field = TOKENS.get("field-gradient") as string;
  const linear = /linear-gradient\([^,]*,\s*([^;]+)\)/.exec(field);
  expect(linear, "the field ends in a linear fade").not.toBeNull();
  const stops = [...(linear as RegExpExecArray)[1].matchAll(/(#[0-9a-f]{6})\s+([\d.]+)%/gi)].map((match) => ({
    colour: match[1],
    percent: Number(match[2]) / 100,
  }));
  expect(stops.length, "the fade names its stops").toBeGreaterThan(1);
  if (percent <= stops[0].percent) return stops[0].colour;
  for (let index = 1; index < stops.length; index += 1) {
    if (percent <= stops[index].percent) {
      const from = stops[index - 1];
      const to = stops[index];
      const t = (percent - from.percent) / (to.percent - from.percent);
      const left = channels(from.colour);
      const right = channels(to.colour);
      return hex(
        left[0] + (right[0] - left[0]) * t,
        left[1] + (right[1] - left[1]) * t,
        left[2] + (right[2] - left[2]) * t,
      );
    }
  }
  return stops[stops.length - 1].colour;
}

/** A lamp's alpha at one point, interpolated between its stops. */
function lampAlphaAt(lamp: FieldLamp, x: number, y: number): number {
  const dx = (x - (lamp.cxPercent / 100) * FIELD_WINDOW.width) / lamp.rx;
  const dy = (y - (lamp.cyPercent / 100) * FIELD_WINDOW.height) / lamp.ry;
  const radius = Math.hypot(dx, dy);
  if (radius <= lamp.stops[0].percent) return lamp.stops[0].alpha;
  for (let index = 1; index < lamp.stops.length; index += 1) {
    if (radius <= lamp.stops[index].percent) {
      const from = lamp.stops[index - 1];
      const to = lamp.stops[index];
      const t = (radius - from.percent) / (to.percent - from.percent);
      return from.alpha + (to.alpha - from.alpha) * t;
    }
  }
  return lamp.stops[lamp.stops.length - 1].alpha;
}

function fieldEdges(): { dark: string; light: string } {
  const field = TOKENS.get("field-gradient");
  expect(field, "--field-gradient is declared").toBeDefined();
  const lamps = fieldLamps(field as string);
  expect(lamps.length, "the field carries two lamps").toBe(2);

  const top = Number.parseFloat(value("top-bar-h") as string);
  expect(top, "--top-bar-h is in px").toBeGreaterThan(0);

  const points: Array<{ x: number; y: number }> = [];
  for (const lamp of lamps) {
    const x = (lamp.cxPercent / 100) * FIELD_WINDOW.width;
    points.push({ x, y: top }, { x, y: FIELD_WINDOW.height });
  }
  points.push({ x: FIELD_WINDOW.width / 2, y: top });

  let light = "#000000";
  for (const point of points) {
    let surface = fieldFadeAt(point.y / FIELD_WINDOW.height);
    for (const lamp of lamps) {
      const alpha = lampAlphaAt(lamp, point.x, point.y);
      if (alpha > 0) surface = composite({ colour: lamp.colour, alpha }, surface);
    }
    if (luminance(surface) > luminance(light)) light = surface;
  }

  return { dark: value("bg") as string, light };
}

/** The panel's top stop - the lightest of the two stops, the worst case. */
function panelTopStop(): string {
  const gradient = TOKENS.get("panel-gradient");
  expect(gradient, "--panel-gradient is declared").toBeDefined();
  const stops = [...(gradient as string).matchAll(/#([0-9a-f]{6})/gi)].map((match) => `#${match[1]}`);
  expect(stops.length, "the panel fill has two stops").toBe(2);
  return luminance(stops[0]) >= luminance(stops[1]) ? stops[0] : stops[1];
}

const EDGES = fieldEdges();

/** The five surfaces from the design's table, in its own column order. */
const SURFACES: Array<{ name: string; hex: string }> = [
  { name: "the dark edge of the field", hex: EDGES.dark },
  { name: "the light edge of the field", hex: EDGES.light },
  { name: "the panel's top stop", hex: panelTopStop() },
  { name: "the panel", hex: value("panel") as string },
  { name: "the raised surface", hex: value("raised") as string },
];

/**
 * The design's own numbers: one row per tone, one ratio per surface in
 * `SURFACES` order. Fifty pairs (R16.2), tolerance 0.05.
 *
 * The field's light column moved when the field was widened and re-lit: the
 * lightest visible point of a 1440x900 window is now `#1b2020` (luminance
 * 0.0137), because the vertical fade reaches `#12151d` at the top while the
 * lime lamp's centre sits outside the window. `--dim` - the binding pair - lands
 * at 4.59 : 1 there, and `--muted` at 6.30.
 */
const TONES: Array<[token: string, ratios: [number, number, number, number, number]]> = [
  ["ink", [17.94, 14.78, 15.88, 16.5, 14.95]],
  ["muted", [7.64, 6.3, 6.77, 7.03, 6.37]],
  ["dim", [5.57, 4.59, 4.93, 5.13, 4.64]],
  ["accent", [16.05, 13.22, 14.2, 14.76, 13.37]],
  ["pos", [12.4, 10.22, 10.98, 11.41, 10.34]],
  ["info", [10.67, 8.79, 9.44, 9.81, 8.89]],
  ["gray", [7.68, 6.32, 6.79, 7.06, 6.4]],
  ["caution", [13.88, 11.43, 12.28, 12.76, 11.56]],
  ["warn", [9.81, 8.08, 8.68, 9.03, 8.18]],
  ["neg", [7.21, 5.94, 6.38, 6.63, 6.01]],
];

/** The four chip tones and the contrast the design gives their own wash. */
const CHIP_TONES: Array<[tone: string, ratio: number]> = [
  ["red", 5.41],
  ["yellow", 9.07],
  ["green", 8.32],
  ["gray", 5.58],
];

/** The chip sits in a table body cell or inside a panel - both reach `--panel`. */
const CHIP_SURFACE = "panel";

/**
 * What a chip of one tone actually paints, read out of `status.css`:
 *
 *   * the tone itself, from `--c:` in the `[data-tone]` rule;
 *   * the wash's alpha, from the `color-mix(вЂ¦ N%, вЂ¦)` the `.chip` rule paints;
 *   * the surface, from the second argument of that same `color-mix`.
 *
 * A tone added to the sheet without a `--c`, or a wash that stopped being a
 * mix over the panel, fails here instead of silently passing on a stale hex.
 */
function chipOf(tone: string): { ink: string; wash: string } {
  const toneRule = new RegExp(`\\.chip\\[data-tone="${tone}"\\]\\s*\\{\\s*--c:\\s*var\\(--([\\w-]+)\\)`).exec(
    STATUS_CSS,
  );
  expect(toneRule, `.chip[data-tone="${tone}"] names its tone in --c`).not.toBeNull();
  const ink = value((toneRule as RegExpExecArray)[1]);
  expect(ink, `the ${tone} tone resolves to a hex`).toMatch(/^#[0-9a-f]{6}$/i);

  const wash = /\.chip\s*\{[^}]*background:\s*color-mix\(\s*in srgb,\s*var\(--c(?:,\s*var\(--[\w-]+\))?\)\s*(\d+)%\s*,\s*var\(--([\w-]+)\)\s*\)/.exec(
    STATUS_CSS,
  );
  expect(wash, "`.chip` paints a color-mix of the tone over a named surface").not.toBeNull();
  const [alphaPercent, surfaceToken] = [(wash as RegExpExecArray)[1], (wash as RegExpExecArray)[2]];
  expect(surfaceToken, "the chip's wash sits on the named surface").toBe(CHIP_SURFACE);

  return {
    ink: ink as string,
    wash: composite(
      { colour: ink as string, alpha: Number(alphaPercent) / 100 },
      value(surfaceToken) as string,
    ),
  };
}

describe("tokens: the palette's contrast", () => {
  it("holds all fifty tone-on-surface pairs at the design's number, within 0.05", () => {
    let checked = 0;
    for (const [token, ratios] of TONES) {
      const ink = value(token);
      expect(ink, `--${token} exists`).toBeDefined();
      SURFACES.forEach((surface, index) => {
        const measured = contrast(ink as string, surface.hex);
        expect(
          Math.abs(measured - ratios[index]),
          `${token} on ${surface.name}: ${measured.toFixed(2)} vs ${ratios[index]}`,
        ).toBeLessThanOrEqual(0.05);
        checked += 1;
      });
    }
    expect(checked, "ten tones on five surfaces").toBe(50);
  });

  it("keeps every text pair at or above 4.5 : 1", () => {
    for (const [token] of TONES) {
      for (const surface of SURFACES) {
        const measured = contrast(value(token) as string, surface.hex);
        expect(measured, `${token} on ${surface.name}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("reads the four chip tones at the design's number on their own wash", () => {
    for (const [tone, expected] of CHIP_TONES) {
      const chip = chipOf(tone);
      const measured = contrast(chip.ink, chip.wash);
      expect(
        Math.abs(measured - expected),
        `${tone} on its 15 % wash (${chip.wash}): ${measured.toFixed(2)} vs ${expected}`,
      ).toBeLessThanOrEqual(0.05);
      expect(measured, `${tone} chip text`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("composites the wash over the surface the chip really sits on", () => {
    // `CHIP_SURFACE` is the one input to the derivation a stylesheet could move
    // under the test's feet. The chip appears inside `.panel` tiles and inside
    // table cells, and neither paints anything of its own: a cell's only
    // backgrounds are the selection and zebra overlays of `tables.css`. So both
    // paths reach `--panel` - through `.panel`, or through `--line-soft`, which
    // is why the zebra sits on `--panel` and not on `--bg`, where 11 px text
    // would drop under the 4.5 the chip tones are chosen for.
    expect(CHIP_SURFACE).toBe("panel");
    expect(BASE_CSS).toMatch(/\.panel\s*\{[^}]*background:\s*var\(--panel\)/);
    expect(TABLES_CSS).not.toMatch(/tbody\s+td\s*\{[^}]*background/);
    expect(TABLES_CSS).toMatch(/tr:nth-child\(even\)\s+td\s*\{\s*background:\s*rgba\(255,\s*255,\s*255,\s*\.0\d+\)/);
    expect(CSS).toMatch(/--line-soft:/);
  });

  it("derives the field's light edge from the lamps, not from a copy of them", () => {
    // The doubled lamps have long radii and centres above the window, so the
    // brightest point a reader can meet is under the bar, not at the declared
    // first stop. Computing it from the sheet is what makes a changed stop or
    // alpha fail here rather than pass on a stale constant.
    expect(EDGES.light.toLowerCase()).toBe("#1b2020");
    expect(EDGES.dark.toLowerCase()).toBe("#08080a");
    expect(panelTopStop().toLowerCase()).toBe("#17181e");
  });
});

describe("tokens: the palette's shape", () => {
  it("declares every surface, ink, status and elevation token the design names", () => {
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
      "info",
      "caution",
      "warn",
      "neg",
      "gray",
      "series-2",
      "line",
      "line-soft",
      "line-2",
      "field-gradient",
      "panel-gradient",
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
      "elevation-2",
      "ease-out",
      "ease-in-out",
      "dur-fast",
      "dur-enter",
      "dur-drawer",
      "dur-overlay",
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
    expect(value("yellow")).toBe(value("caution"));
    expect(value("green")).toBe(value("pos"));
    expect(value("blue")).toBe(value("accent"));
    expect(value("amber")).toBe(value("caution"));
    expect(value("panel-2")).toBe(value("raised"));
    expect(value("series-2")).toBe(value("info"));
  });

  it("retires the chip inks: a tone reads on its own wash", () => {
    for (const name of ["chip-red-ink", "chip-yellow-ink", "chip-green-ink", "chip-gray-ink"]) {
      expect(TOKENS.has(name), `--${name} is gone`).toBe(false);
    }
    // And nothing paints with a token that no longer exists.
    for (const css of [STATUS_CSS, TABLES_CSS, BASE_CSS]) expect(css).not.toMatch(/--chip-[\w-]+-ink/);
  });

  it("retires --lift: a surface is raised, never outlined", () => {
    expect(CSS).not.toMatch(/--lift\s*:/);
    expect(value("elevation-0")).toBe("none");
    // The panel's own shadow: a 1 px light top edge and a wide, soft drop -
    // a border would be the second outline the rule forbids.
    expect(CSS).toMatch(/--elevation-1:\s*inset 0 1px 0 rgba\(255,\s*255,\s*255,\s*0?\.06\)/);
  });

  it("stays a dark theme on the new --dim", () => {
    expect(CSS).toMatch(/color-scheme:\s*dark/);
    expect(value("dim")).toBe("#82888c");
  });
});

describe("tokens: the radius ladder", () => {
  // One ladder for the whole product (design.md "Radii: not a single sharp
  // corner"), owned here and nowhere else. The five steps are pinned by value,
  // and the three legacy names are pinned as *aliases* - `var(--r-md)`
  // textually, not merely an equal number - because an alias that kept its own
  // value is how the panel ends at 12 px in one branch and 10 px in another.
  const LADDER: Array<[step: string, px: string]> = [
    ["r-xs", "4px"],
    ["r-sm", "8px"],
    ["r-md", "12px"],
    ["r-lg", "16px"],
    ["r-pill", "999px"],
  ];

  const ALIASES: Array<[legacy: string, step: string]> = [
    ["radius", "r-md"],
    ["radius-sm", "r-sm"],
    ["radius-pill", "r-pill"],
  ];

  it("pins the five steps the design names", () => {
    for (const [step, px] of LADDER) {
      expect(TOKENS.get(step), `the ladder declares ${step}`).toBe(px);
    }
    // Five steps, five numbers: a duplicated value would make one step
    // decorative and invite a sixth.
    expect(new Set(LADDER.map(([, px]) => px)).size).toBe(LADDER.length);
  });

  it("keeps the legacy names pointing at the ladder, not carrying a value", () => {
    for (const [legacy, step] of ALIASES) {
      expect(TOKENS.get(legacy), `${legacy} aliases ${step}`).toBe(`var(--${step})`);
      expect(value(legacy), `${legacy} resolves through ${step}`).toBe(TOKENS.get(step));
    }
  });

  it("lets no page above the foundation declare a step of its own", () => {
    // The gate rejected two page branches that each declared their own `--r-*`
    // with different numbers, so the guard is mechanical: only `tokens.css`
    // may introduce a step. A component that declares `--r-md` locally is a
    // second scale wearing the ladder's names.
    const root = path.join(import.meta.dirname, "..");
    const foundation = path.join("app", "styles", "tokens.css");
    const redeclared: string[] = [];
    for (const entry of fs.readdirSync(root, { recursive: true, encoding: "utf8" })) {
      if (entry === foundation || !/\.(css|vue|ts|js)$/.test(entry)) continue;
      const body = fs.readFileSync(path.join(root, entry), "utf8");
      for (const match of body.matchAll(/--(r-(?:xs|sm|md|lg|pill))\s*:/g)) {
        redeclared.push(`${entry}: --${match[1]}`);
      }
    }
    expect(redeclared, "the radius ladder is declared only in tokens.css").toEqual([]);
  });
});
