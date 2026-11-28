// Owner test for the navigation (redesign-foundation R1.1, R1.2, R1.6, R1.8).
//
// The three questions this file answers are about *composition*, not about the
// router: four groups in the design's order, the items inside a group in the
// order they arrived, and exactly one item marked as the open page. The list is
// a hand-made one - `collectTabs` already owns "which pages get a tab", and a
// test that mounted the real router would re-test that instead of this.
//
// One more sentence: a page that declares no group is still drawn, after the
// groups. It is legal - an old slice that never learned about the redesign must
// not disappear from the navigation.

import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it } from "vitest";

import { registerMessages } from "@/shared/i18n";

import { NavRail, NavStrip, type NavEntry } from "./index";

/** The design's four groups, spelled as `router.ts`'s `NAV_GROUPS` spells them.
 * Repeated here rather than imported: a `shared` slice may not reach into
 * `app` (FSD R2.2), and the app's own test proves the two lists are one. */
const GROUPS = [
  { key: "overview", labelKey: "nav.group.overview" },
  { key: "work", labelKey: "nav.group.work" },
  { key: "harness", labelKey: "nav.group.harness" },
  { key: "telemetry", labelKey: "nav.group.telemetry" },
];

/** The slice's own sentences: enough for the captions, short of the whole table. */
const EN: Record<string, string> = {
  "nav.group.overview": "Overview",
  "nav.group.work": "Work",
  "nav.group.harness": "Harness",
  "nav.group.telemetry": "Telemetry",
  "nav.menu": "Views",
  "tab.overview": "Overview",
  "tab.tasks": "Tasks",
  "tab.projects": "Projects",
  "tab.money": "Money",
  "tab.rules": "Rules",
  "tab.review": "Review",
  "tab.evals": "Evals",
  "obs.tab": "Observability",
  "app.title": "Harness dashboard",
};

/** A list in the design's order: four groups, then one ungrouped page. */
const TABS: NavEntry[] = [
  { name: "overview", path: "/overview", labelKey: "tab.overview", group: "overview" },
  { name: "tasks", path: "/tasks", labelKey: "tab.tasks", group: "work" },
  { name: "projects", path: "/projects", labelKey: "tab.projects", group: "work" },
  { name: "money", path: "/money", labelKey: "tab.money", group: "work" },
  { name: "rules", path: "/rules", labelKey: "tab.rules", group: "harness" },
  { name: "review", path: "/review", labelKey: "tab.review", group: "harness" },
  { name: "evals", path: "/evals", labelKey: "tab.evals", group: "harness" },
  { name: "observability", path: "/observability", labelKey: "obs.tab", group: "telemetry" },
  { name: "legacy", path: "/legacy", labelKey: "app.title" },
];

beforeEach(() => {
  document.body.innerHTML = "";
  window.localStorage.clear();
  registerMessages("en", EN);
});

describe("navigation: four groups, in the design's order", () => {
  it("draws exactly the four groups, in NAV_GROUPS order, with their captions", () => {
    const wrapper = mount(NavRail, { props: { tabs: TABS, groups: GROUPS, active: "overview" } });
    const groups = wrapper.findAll(".nav-group");
    expect(groups).toHaveLength(5); // four groups, then the ungrouped run

    const captions = wrapper.findAll(".nav-group__label").map((node) => node.text());
    expect(captions).toEqual(["Overview", "Work", "Harness", "Telemetry", ""]);
    expect(groups[0].attributes("aria-label")).toBe("Overview");
    wrapper.unmount();
  });

  it("keeps the pages inside a group in the order they arrived", () => {
    const wrapper = mount(NavRail, { props: { tabs: TABS, groups: GROUPS, active: "tasks" } });
    const work = wrapper.findAll(".nav-group")[1];
    expect(work.findAll(".nav-item__label").map((item) => item.text())).toEqual([
      "Tasks",
      "Projects",
      "Money",
    ]);
    // The ungrouped page survived, after the groups.
    const tail = wrapper.findAll(".nav-group")[4];
    expect(tail.findAll(".nav-item__label").map((item) => item.text())).toEqual(["Harness dashboard"]);
    wrapper.unmount();
  });

  it("marks exactly one item as the open page", () => {
    const wrapper = mount(NavRail, { props: { tabs: TABS, groups: GROUPS, active: "money" } });
    const selected = wrapper.findAll('.nav-item[aria-selected="true"]');
    expect(selected).toHaveLength(1);
    expect(selected[0].find(".nav-item__label").text()).toBe("Money");
    expect(selected[0].attributes("href")).toBe("#/money");
    wrapper.unmount();
  });

  it("draws the strip from the same list, with a separator per group", () => {
    const wrapper = mount(NavStrip, { props: { tabs: TABS, groups: GROUPS, active: "observability" } });
    const items = wrapper.findAll(".nav-item__label");
    // The strip is the rail's list, flattened: same items, same order.
    expect(items.map((item) => item.text())).toEqual([
      "Overview",
      "Tasks",
      "Projects",
      "Money",
      "Rules",
      "Review",
      "Evals",
      "Observability",
      "Harness dashboard",
    ]);
    // Five: one per group change, and one more where the ungrouped page starts
    // its own run - a caption lost to the strip is still a boundary.
    expect(wrapper.findAll(".nav-strip__sep")).toHaveLength(5);
    expect(wrapper.find('.nav-item[aria-selected="true"] .nav-item__label').text()).toBe("Observability");
    wrapper.unmount();
  });

  it("skips a page the caller filtered out - hidden and redirected pages never reach it", () => {
    // `collectTabs` drops `nav: false` and `redirect` pages; the navigation is
    // handed the leftovers and must not invent an item for anything else.
    const filtered = TABS.filter((tab) => tab.name !== "evals");
    const wrapper = mount(NavRail, { props: { tabs: filtered, groups: GROUPS } });
    expect(wrapper.text()).not.toContain("Evals");
    expect(wrapper.findAll(".nav-item")).toHaveLength(TABS.length - 1);
    wrapper.unmount();
  });
});
