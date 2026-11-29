// Owner test for frontend-vue item 21's panel half: the fields of one ledger
// row, the chips that read its state, and the one link this item adds - the
// task's trace in Tempo Explore (R9.6). One `it` per sentence of the item's
// acceptance:
//
//   * the golden row renders with its numbers formatted the legacy way, and
//     a missing field is a dash with its reason in the tooltip, never a zero
//     or a throw;
//   * the trace link carries `span.harness.task_key` and the row's key, and
//     a `null` Grafana base leaves the panel working with no link - the
//     acceptance's negative;
//   * a row that broke rules shows the red chips and the note, and the
//     verdict carries its own colour;
//   * the close affordances (button, scrim) tell the page, which owns the
//     URL; a `null` row renders nothing at all;
//   * the page behind is locked while a drawer is open - `html` carries
//     `overflow: hidden` plus the scrollbar's width as padding - and the lock
//     is symmetric: it is given back on close and on unmount, a panel mounted
//     closed never releases another panel's hold, and the release restores what
//     `html`'s inline style said rather than blanking it.
//
// The rows are the golden's own, derived through the entity the same way the
// page derives them, so the panel is judged on the document it will really
// see. The slice's catalogues are registered the way the app's single loader
// registers them; the panel itself never registers anything.

import { afterEach, describe, expect, it } from "vitest";
import { DOMWrapper, flushPromises, mount, type VueWrapper } from "@vue/test-utils";

import { deriveTaskRow, type DerivedTaskRow } from "@/entities/task";
import { registerMessages, setLanguage } from "@/shared/i18n";

import goldenRaw from "@golden/state.json?raw";

import enMessages from "./i18n/en.json";
import ruMessages from "./i18n/ru.json";
import TaskPanel from "./TaskPanel.vue";

registerMessages("en", enMessages);
registerMessages("ru", ruMessages);

/** The golden board's ledger, parsed once: rows are documents, not literals. */
const goldenLedger = (JSON.parse(goldenRaw) as { ledger: unknown[] }).ledger;

/** The golden's first row, derived exactly the way the page derives it. */
const firstRow: DerivedTaskRow = deriveTaskRow(goldenLedger[0]);

/** The golden's fourth row: the one that broke two rules. */
const violatingRow: DerivedTaskRow = deriveTaskRow(goldenLedger[3]);

/** The Kiro-estimated row: credits known, rubles not. */
const estimatedRow: DerivedTaskRow = deriveTaskRow(goldenLedger[2]);

const BASE = "http://grafana.test:3000";

/** Mounted wrappers `afterEach` unmounts; nothing of this panel outlives a test. */
const mounted: VueWrapper[] = [];

function mountPanel(row: DerivedTaskRow | null, grafanaBase: string | null = BASE): VueWrapper {
  // The drawer teleports to `body` so it can float over the page; in a test the
  // teleport is stubbed and the content renders in place, where the assertions
  // address it.
  const wrapper = mount(TaskPanel, {
    props: { row, grafanaBase },
    global: { stubs: { teleport: true } },
  });
  mounted.push(wrapper);
  return wrapper;
}

/** The rendered value cell of one field, by the pair's own `[data-field]` hook. */
function valueOf(wrapper: VueWrapper, field: string): DOMWrapper<Element> {
  return wrapper.find(`[data-field="${field}"] .v`);
}

afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount();
  setLanguage("en");
});

describe("the task panel", () => {
  it("renders a null row as nothing: no scrim, no panel", () => {
    const wrapper = mountPanel(null, null);
    expect(wrapper.find(".scrim").exists()).toBe(false);
    expect(wrapper.find(".task-panel").exists()).toBe(false);
    expect(wrapper.find("[data-task-panel]").exists()).toBe(false);
  });

  it("anchors every field pair with its own data-field hook", () => {
    const wrapper = mountPanel(firstRow);
    // The detail is addressed by the field key, not by the order of its labels:
    // the page's deep link and the tests both find a value by what it is.
    expect(wrapper.find("[data-task-panel]").exists()).toBe(true);
    expect(valueOf(wrapper, "tokensIn").exists()).toBe(true);
    // The label still carries the key in its tooltip, as the pair's other half.
    expect(wrapper.find('[data-field="minutesTotal"] .k').attributes("title")).toBe("minutesTotal");
  });

  it("shows the row's own fields with the golden's numbers, legacy-formatted", async () => {
    const wrapper = mountPanel(firstRow);
    await flushPromises();

    // The head names the task and the repo beside it.
    expect(wrapper.find(".task-panel h2").text()).toContain("1.1");
    expect(wrapper.find(".task-panel h2").text()).toContain("demo-showcase");

    // A field's value keeps the ledger's exact figures: 44 minutes is "44.0",
    // and the coverage cell counts dispatches, never zeroes them.
    expect(valueOf(wrapper, "minutesTotal").text()).toBe("44,0 min");
    expect(valueOf(wrapper, "costCoverage").text()).toBe("2 of 2 dispatches");
    // R6.7: the visible token count is grouped like every other figure on the
    // page - a no-break space, not the legacy thin one.
    expect(valueOf(wrapper, "tokensIn").text()).toBe("1\u00a0000");

    // A missing money field is a dash that says why, not a zero.
    const costRub = valueOf(wrapper, "costRub");
    expect(costRub.text()).toBe("—");
    expect(costRub.attributes("title")).toBe("not priced");
    expect(costRub.classes()).toContain("missing");

    // The overhead note belongs to a priced row; this one is not priced.
    expect(wrapper.text()).not.toContain("Overhead not included");
  });

  it("shows the credits in their own unit, never a ruble sign", async () => {
    const wrapper = mountPanel(estimatedRow);
    await flushPromises();

    // Three decimals, the legacy panel's own choice: credits are small and
    // two of them differ in the third.
    expect(valueOf(wrapper, "credits").text()).toBe("2,750 cr");
  });

  it("carries the trace link: Tempo Explore, the predicate, the row key", async () => {
    const wrapper = mountPanel(firstRow);
    await flushPromises();

    const link = wrapper.find("a.task-trace");
    expect(link.exists()).toBe(true);
    const href = link.attributes("href") ?? "";
    // The URL is Explore's own model; the predicate and the key survive the
    // encoding verbatim (dots and underscores never escape, the key's slash
    // does), so a reader can see what the link will ask Tempo for.
    expect(href).toContain("http://grafana.test:3000/explore?");
    expect(href).toContain("span.harness.task_key");
    expect(href).toContain("demo-showcase%2F1.1");
    // The tooltip carries the raw predicate, ready to copy.
    expect(link.attributes("title")).toBe('{ span.harness.task_key = "demo-showcase/1.1" }');
    expect(link.text()).toBe("Task trace");
  });

  it("renders no link without a Grafana base, and the panel still works", async () => {
    const wrapper = mountPanel(firstRow, null);
    await flushPromises();

    expect(wrapper.find("a.task-trace").exists()).toBe(false);
    expect(wrapper.find(".task-panel h2").text()).toContain("1.1");
    expect(wrapper.text()).toContain("Values are exactly what the ledger stores");
  });

  it("shows the violation chips, the note, and the verdict's own colour", async () => {
    const wrapper = mountPanel(violatingRow);
    await flushPromises();

    const chips = wrapper.findAll(".task-panel .chips .chip").map((chip) => chip.text());
    expect(chips).toContain("closed");
    expect(chips).toContain("worked over 30 min");
    expect(chips).toContain("continued without a review");
    expect(wrapper.find(".revert-note").text()).toBe(
      "Breaks: worked over 30 min, continued without a review",
    );

    // The rule band shows on the value that broke it.
    const workMax = valueOf(wrapper, "workMinutesMax");
    expect(workMax.text()).toBe("31,5 min");
    expect(workMax.classes()).toContain("viol");

    // A requested-changes verdict is a red chip, in the rounds group.
    expect(valueOf(wrapper, "finalVerdict").find(".chip-red").text()).toBe("CHANGES REQUESTED");
  });

  it("tells the page to close from the button and from the scrim", async () => {
    const wrapper = mountPanel(firstRow);
    await flushPromises();

    await wrapper.find(".task-panel .btn").trigger("click");
    await wrapper.find(".scrim").trigger("click");
    expect(wrapper.emitted("close")).toHaveLength(2);
  });

  it("speaks Russian when the language is Russian", async () => {
    setLanguage("ru");
    const wrapper = mountPanel(firstRow);
    await flushPromises();

    expect(wrapper.find("a.task-trace").text()).toBe("Трейс задачи");
    const groups = wrapper.findAll(".task-panel .group").map((group) => group.text());
    expect(groups).toContain("Что это");

    expect(valueOf(wrapper, "minutesTotal").text()).toBe("44,0 мин");
    // The outcome is the server's own word, not a translated one.
    expect(wrapper.find(".task-panel .chips .chip").text()).toBe("closed");
  });
});

// ---------------------------------------------------------------------------
// The lock on the page behind the drawer.
//
// It is the one thing this widget changes outside itself, so it is pinned the
// way a global side effect has to be: what it writes, when it gives it back,
// and that it never gives back more than it took. jsdom has no layout, so the
// two numbers the gutter is derived from are declared here: a 1440-wide window
// whose document is 1430 wide is a page showing the 10 px scrollbar `base.css`
// styles - the same measurement the browser run took.
// ---------------------------------------------------------------------------

/** The page's own inline style: what the lock reads, writes and restores. */
function rootStyle(): { overflow: string; paddingRight: string } {
  const root = document.documentElement;
  return { overflow: root.style.overflow, paddingRight: root.style.paddingRight };
}

/** Mounts a panel the caller unmounts by hand, so it is tracked nowhere else. */
function mountUntracked(row: DerivedTaskRow | null): VueWrapper {
  return mount(TaskPanel, {
    props: { row, grafanaBase: BASE },
    global: { stubs: { teleport: true } },
  });
}

/** The scrollbar the lock compensates for: 1440 window, 1430 document. */
function declareScrollbar(): void {
  Object.defineProperty(window, "innerWidth", { value: 1440, configurable: true });
  Object.defineProperty(document.documentElement, "clientWidth", {
    value: 1430,
    configurable: true,
  });
}

/** Puts the far side of the DOM back the way a later test expects it. */
function restoreScrollbar(): void {
  Object.defineProperty(window, "innerWidth", { value: 1024, configurable: true });
  delete (document.documentElement as unknown as Record<string, unknown>)["clientWidth"];
  const root = document.documentElement;
  root.style.overflow = "";
  root.style.paddingRight = "";
}

describe("the scroll lock on the page behind", () => {
  afterEach(restoreScrollbar);

  it("locks while a row is open and gives the page back on close and on unmount", async () => {
    declareScrollbar();

    const open = mountPanel(firstRow);
    await flushPromises();
    // Hidden, and the scrollbar's 10 px handed back as padding so the table
    // does not shift (measured: 1158 -> 1168 without it).
    expect(rootStyle()).toEqual({ overflow: "hidden", paddingRight: "10px" });

    // Closing through the prop - the page's own path - releases at once.
    await open.setProps({ row: null });
    await flushPromises();
    expect(rootStyle()).toEqual({ overflow: "", paddingRight: "" });

    // A drawer that leaves with the panel open gives its own hold back.
    const again = mountUntracked(firstRow);
    await flushPromises();
    expect(rootStyle().overflow).toBe("hidden");
    again.unmount();
    expect(rootStyle()).toEqual({ overflow: "", paddingRight: "" });
  });

  it("is symmetric: another drawer's hold survives, and the page keeps what it had", async () => {
    declareScrollbar();
    // The page's own inline style is not the lock's to clear.
    document.documentElement.style.paddingRight = "3px";

    const first = mountPanel(firstRow);
    await flushPromises();
    const second = mountPanel(violatingRow);
    await flushPromises();
    expect(rootStyle()).toEqual({ overflow: "hidden", paddingRight: "10px" });

    // Two holds: closing one is not closing the page.
    await first.setProps({ row: null });
    await flushPromises();
    expect(rootStyle().overflow).toBe("hidden");

    // A panel mounted closed never releases a lock it never took.
    const bystander = mountUntracked(null);
    await flushPromises();
    bystander.unmount();
    expect(rootStyle()).toEqual({ overflow: "hidden", paddingRight: "10px" });

    // The last holder restores what `html` said before it, not blank.
    await second.setProps({ row: null });
    await flushPromises();
    expect(rootStyle()).toEqual({ overflow: "", paddingRight: "3px" });
  });
});
