// Owner test for the header's mark.
//
// Two things are worth pinning here, and neither is visible in a screenshot
// once a change has landed:
//
//   * the mark opens the title zone, before the page's name, and it is hidden
//     from assistive technology - the header's own `aria-label` already names
//     the application, so the word would only be read twice;
//   * the tab and the header draw **one** drawing. The shipped
//     `web/public/favicon.svg` and the component are two files of the same
//     geometry, which is exactly the pair that drifts apart: the favicon is
//     edited once, by hand, by someone who never opens the header.
//
// The geometry is the style board's (two subpaths on a 32-unit grid, stroke 3,
// round caps and joins). What this file asserts about it is the part a redraw
// loses first: the two subpaths meet in one point, so the accent and the ink
// share a corner with neither an overlap nor a hole between them.

import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages } from "@/shared/i18n";

// The file the browser's tab actually draws, read as text by the bundler: the
// pair that drifts is this file and the component, so the test reads the bytes
// that ship rather than a copy.
import FAVICON from "../../../../public/favicon.svg?raw";

import { TopBar } from "./index";

const EN: Record<string, string> = {
  "app.title": "Harness dashboard",
  "page.overview": "Overview",
};

/** Every `d` of the shipped file, in document order. */
const SHIPPED = [...FAVICON.matchAll(/\sd="([^"]+)"/g)].map((match) => match[1]);

beforeEach(() => {
  document.body.innerHTML = "";
  window.localStorage.clear();
  registerMessages("en", EN);
});

describe("the header's mark", () => {
  it("opens the title zone, before the page's name, and is hidden from AT", () => {
    const wrapper = mount(TopBar, { props: { labelKey: "page.overview" } });
    const brand = wrapper.find(".top-bar__brand");

    expect(brand.exists()).toBe(true);
    // First in the zone: the name begins after the mark, not beside a copy.
    expect(brand.element.firstElementChild?.classList.contains("brand-mark")).toBe(true);
    expect(brand.find(".top-bar__name").text()).toBe("Overview");

    const mark = brand.find(".brand-mark");
    expect(mark.attributes("aria-hidden")).toBe("true");
    expect(mark.attributes("focusable")).toBe("false");
    // The header still carries the application's name for a screen reader.
    expect(wrapper.attributes("aria-label")).toBe("Harness dashboard");
    wrapper.unmount();
  });

  it("draws the two subpaths of the shipped favicon, unchanged", () => {
    const wrapper = mount(TopBar, { props: { labelKey: "page.overview" } });
    const inBar = wrapper.findAll(".brand-mark path").map((path) => path.attributes("d"));

    expect(inBar).toEqual(["M5.5 25H12.5V16H19.5", "M19.5 16V7h7"]);
    expect(SHIPPED).toEqual(inBar);
    wrapper.unmount();
  });

  it("keeps the accent and the ink in one shared corner, and the file a 32-unit mark", () => {
    const [ink, accent] = SHIPPED;

    // The ink ends where the accent begins: one point, so no overlap and no gap.
    expect(ink.endsWith("19.5")).toBe(true);
    expect(accent.startsWith("M19.5 16")).toBe(true);

    // 3/32 of the box, and never thinner, which is what survives 16 px.
    expect(FAVICON).toContain('viewBox="0 0 32 32"');
    expect(FAVICON).toContain('stroke-width="3"');
    expect(FAVICON).toContain('stroke-linecap="round"');
    expect(FAVICON).toContain('stroke-linejoin="round"');
    // A tab names the page; the drawing names itself in the file.
    expect(FAVICON).toMatch(/<title>[^<]+<\/title>/);
  });

  it("is well-formed XML, because a tab parses the icon as XML and refuses the rest", () => {
    // The failure this pins is silent everywhere else: the file answers 200, the
    // page looks fine, and the tab is blank. An SVG is XML, so a double hyphen
    // inside a comment - a note about the ink token, in the first draft of this
    // very file - makes the whole document unparseable and the icon never
    // appears.
    const doc = new DOMParser().parseFromString(FAVICON, "image/svg+xml");

    expect(doc.querySelector("parsererror")).toBeNull();
    expect(doc.documentElement.nodeName.toLowerCase()).toBe("svg");
    expect(doc.documentElement.getAttribute("viewBox")).toBe("0 0 32 32");
  });

  it("keeps the plate in the tab and out of the header", () => {
    // The tab strip is the browser's surface, not ours. On a light one (Chrome's
    // is #DEE1E6) the two ink steps fall to 1.18 : 1 and disappear, and only the
    // acid step survives - measured on the rendered mark, not assumed. So the
    // *icon* carries a plate of the page's background: on that strip the plate
    // is 15.3 : 1, and against a dark strip it is 1.2 : 1, which is to say it is
    // invisible exactly where it is not needed.
    const doc = new DOMParser().parseFromString(FAVICON, "image/svg+xml");
    const plate = doc.querySelector("rect");

    expect(plate).not.toBeNull();
    expect(plate?.getAttribute("width")).toBe("32");
    expect(plate?.getAttribute("height")).toBe("32");
    expect(plate?.getAttribute("rx")).toBe("7");
    // Painted first, so both strokes sit on top of it.
    expect(plate?.nextElementSibling?.nodeName.toLowerCase()).toBe("g");

    // The header already sits on that same background: a plate there would be a
    // dark rectangle drawn around a mark that needs none, so the component keeps
    // the transparent drawing.
    const wrapper = mount(TopBar, { props: { labelKey: "page.overview" } });
    expect(wrapper.find(".brand-mark rect").exists()).toBe(false);
    wrapper.unmount();
  });

});
