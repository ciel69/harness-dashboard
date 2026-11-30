// Owner test for `widgets/agents-productivity` (`agents-page` R3.1-R3.5,
// R4.1-R4.4, R6.3).
//
// The acceptance is read off the printed cells, not off the payload:
//
//   * a share is printed **beside** its pair, and its numbers go through
//     `int`/`num` - `12 из 1 200 · 1 %` carries the catalogue's `\u00a0`, so a
//     raw interpolation would fail this test;
//   * a zero denominator drops the share instead of inventing one, while the
//     pair itself stays («0 из 0»), so a column keeps one shape;
//   * a role that never ran keeps its row, prints its measured zeros and the
//     «не использовалась» mark, and the numbers nobody measured stay dashes;
//   * `models.profile` and `models.used` sit side by side, and only a real
//     difference is marked;
//   * the profiles' own paths and skills are visible, and the window is the
//     block's `windowDays` value - the literal "30 days" is never written.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mount, type VueWrapper } from "@vue/test-utils";

import { setLanguage } from "@/shared/i18n";
import { DASH, int, localDateTime, moneyCell, num } from "@/shared/lib";

import AgentsProductivity from "./AgentsProductivity.vue";

const LAST_USED = "2026-11-29T12:26:00Z";

/** `summary.agents` as `views/agents.py` writes it: a used role, an unused one
 *  and one whose declared model is the model it ran. */
const AGENTS = {
  windowDays: 30,
  roles: [
    {
      name: "backend",
      dispatches: 1200,
      failed: 12,
      p50Minutes: 10.4,
      p90Minutes: 22.8,
      tasks: 30,
      merged: 25,
      rub: 3432.59,
      credits: 0.43,
      gates: { approved: 12, total: 40 },
      toolErrorsPerSession: 0.4,
      lastUsed: LAST_USED,
      models: { profile: "plusvibe/deepseek-v4.1-flash", used: "opencode-go/deepseek-v4.1-flash" },
      profiles: [
        {
          path: "opencode.jsonc:agents.backend",
          model: "plusvibe/deepseek-v4.1-flash",
          skills: ["impeccable", "animate"],
        },
      ],
    },
    {
      name: "docs",
      dispatches: 0,
      failed: 0,
      p50Minutes: null,
      p90Minutes: null,
      tasks: 0,
      merged: 0,
      rub: null,
      credits: null,
      gates: { approved: 0, total: 0 },
      toolErrorsPerSession: null,
      lastUsed: null,
      models: { profile: null, used: null },
      profiles: [],
    },
    {
      name: "architect",
      dispatches: 3,
      failed: 0,
      p50Minutes: 4,
      p90Minutes: 9,
      tasks: 2,
      merged: 2,
      rub: 0,
      credits: 0,
      gates: { approved: 1, total: 1 },
      toolErrorsPerSession: 0,
      lastUsed: LAST_USED,
      models: { profile: "opencode-go/deepseek-v4.1-flash", used: "opencode-go/deepseek-v4.1-flash" },
      profiles: [{ path: "kiro:architect", model: "opencode-go/deepseek-v4.1-flash", skills: [] }],
    },
  ],
};

let wrapper: VueWrapper | null = null;

function mountProductivity(props: Record<string, unknown> = {}): VueWrapper {
  wrapper = mount(AgentsProductivity, {
    props: { agents: AGENTS, state: "loaded", errorCode: null, ...props },
  });
  return wrapper;
}

/** One role's cell, addressed by the cell's own hook. */
function cell(name: string, key: string): string {
  return wrapper!.find(`[data-role="${name}"] [data-cell="${key}"]`).text();
}

beforeEach(() => {
  document.body.innerHTML = "";
  setLanguage("ru");
});

afterEach(() => {
  wrapper?.unmount();
  wrapper = null;
  document.body.innerHTML = "";
});

describe("AgentsProductivity: shares beside their pairs", () => {
  it("prints the failure ratio next to its pair, with grouped numbers", () => {
    mountProductivity();
    expect(cell("backend", "dispatches")).toBe(int(1200));
    expect(cell("backend", "dispatches")).toBe("1\u00a0200");
    expect(cell("backend", "failed")).toBe(`12 из ${int(1200)} · ${num(1, 0)} %`);
    expect(cell("backend", "failed")).toBe("12 из 1\u00a0200 · 1 %");
  });

  it("prints the gate ratio the same way, from the role's own two numbers", () => {
    mountProductivity();
    expect(cell("backend", "gates")).toBe(`12 из ${int(40)} · ${num(30, 0)} %`);
    expect(cell("backend", "gates")).toBe("12 из 40 · 30 %");
  });

  it("names the gates column after the pair its cell prints", () => {
    mountProductivity();
    const heads = wrapper!.findAll("thead th").map((node) => node.text());
    expect(heads).toContain("Гейты: одобрено / всего");
  });

  it("keeps the pair, and drops only the share, when the denominator is zero", () => {
    mountProductivity();
    // The pair is the block's two numbers, so it stays: «0 из 0», not a lone
    // «0» that breaks the column's shape.
    expect(cell("docs", "failed")).toBe(`0 из ${int(0)}`);
    expect(cell("docs", "failed")).toBe("0 из 0");
    expect(cell("docs", "gates")).toBe("0 из 0");
    // A share over nothing is not a measurement: no percent sign.
    expect(cell("docs", "failed")).not.toContain("%");
    expect(cell("docs", "failed")).not.toContain("·");
  });

  it("prints the dash inside the pair when the total was never measured", () => {
    mountProductivity({
      agents: {
        windowDays: 30,
        roles: [{ ...AGENTS.roles[0]!, gates: { approved: 12, total: null } }],
      },
    });
    expect(cell("backend", "gates")).toBe(`12 из ${DASH}`);
    expect(cell("backend", "gates")).not.toContain("%");
  });

  it("prints the percentiles, the task pair and the tool errors through the formatter", () => {
    mountProductivity();
    expect(cell("backend", "latency")).toBe(`${num(10.4, 1)} / ${num(22.8, 1)}`);
    expect(cell("backend", "latency")).toBe("10,4 / 22,8");
    expect(cell("backend", "tasks")).toBe("30 / 25");
    expect(cell("backend", "tool-errors")).toBe(num(0.4, 2));
    expect(cell("backend", "last-used")).toBe(localDateTime(LAST_USED));
  });
});

describe("AgentsProductivity: the unused role and the absent numbers", () => {
  it("keeps a role that never ran, with its zeros and its mark", () => {
    mountProductivity();
    const row = wrapper!.find('[data-role="docs"]');
    expect(row.exists()).toBe(true);
    expect(row.find("[data-role-unused]").text()).toBe("не использовалась");
    expect(cell("docs", "dispatches")).toBe("0");
    expect(cell("docs", "tasks")).toBe("0 / 0");
  });

  it("prints a dash for a number nobody measured, and a measured zero as zero", () => {
    mountProductivity();
    // Nothing was measured for `docs`: rub, credits, percentiles, last use.
    expect(cell("docs", "rub")).toBe(DASH);
    expect(cell("docs", "credits")).toBe(DASH);
    expect(cell("docs", "latency")).toBe(`${DASH} / ${DASH}`);
    expect(cell("docs", "last-used")).toBe(DASH);
    expect(cell("docs", "tool-errors")).toBe(DASH);
    // The architect's rubles and credits were measured as zero: that is a
    // measurement, and it prints as zero.
    expect(cell("architect", "rub")).toBe(moneyCell(0));
    expect(cell("architect", "rub")).toBe("0,00");
    expect(cell("architect", "credits")).toBe("0,00");
    expect(cell("architect", "tool-errors")).toBe("0,00");
    // A used role carries no «never used» mark.
    expect(wrapper!.find('[data-role="architect"] [data-role-unused]').exists()).toBe(false);
  });

  it("keeps rubles and credits in their own columns", () => {
    mountProductivity();
    expect(cell("backend", "rub")).toBe(moneyCell(3432.59));
    expect(cell("backend", "rub")).toBe("3\u00a0432,59");
    // Below one, the money ladder keeps three digits - 0.43 is not 0.00.
    expect(cell("backend", "credits")).toBe(moneyCell(0.43));
    expect(cell("backend", "credits")).toBe("0,430");
    // The credit column is never a ruble sentence.
    expect(cell("backend", "credits")).not.toContain("\u20bd");
  });
});

describe("AgentsProductivity: profiles and models", () => {
  it("marks a declared/used model difference and leaves an agreement unmarked", () => {
    mountProductivity();
    const backend = wrapper!.find('.agents-profiles__role[data-role="backend"]');
    expect(backend.attributes("data-mismatch")).toBe("true");
    expect(backend.find("[data-model-mismatch]").text()).toBe("расхождение");
    expect(backend.find("[data-model-profile]").text()).toBe(
      "профиль: plusvibe/deepseek-v4.1-flash",
    );
    expect(backend.find("[data-model-used]").text()).toBe(
      "факт: opencode-go/deepseek-v4.1-flash",
    );
    // Same model on both sides: no mark.
    const architect = wrapper!.find('.agents-profiles__role[data-role="architect"]');
    expect(architect.attributes("data-mismatch")).toBe("false");
    expect(architect.find("[data-model-mismatch]").exists()).toBe(false);
    // Two absences are not a difference.
    const docs = wrapper!.find('.agents-profiles__role[data-role="docs"]');
    expect(docs.attributes("data-mismatch")).toBe("false");
  });

  it("shows profile paths, their own models and skills without a disclosure to open", () => {
    mountProductivity();
    const backend = wrapper!.find('.agents-profiles__role[data-role="backend"]');
    expect(backend.text()).toContain("opencode.jsonc:agents.backend");
    // The profile file's own model is a fact of the file, not only of the role.
    expect(backend.find("[data-profile-model]").text()).toBe("модель: plusvibe/deepseek-v4.1-flash");
    expect(backend.text()).toContain("скиллы: impeccable, animate");
    // A role without a profile file says so, rather than showing an empty list.
    expect(wrapper!.find('.agents-profiles__role[data-role="docs"]').text()).toContain(
      "Профилей нет: роль запускалась без файла профиля.",
    );
  });
});

describe("AgentsProductivity: the window", () => {
  it("signs the window with `windowDays`, never with a literal «30 дней»", () => {
    mountProductivity();
    expect(wrapper!.find("[data-productivity-window]").text()).toBe("окно: 30 дн.");
    expect(wrapper!.text()).not.toContain("30 дней");
    expect(wrapper!.find("[data-productivity-window]").text()).toContain(int(30));
  });

  it("does not sign the window when the block never stated it", () => {
    mountProductivity({ agents: { ...AGENTS, windowDays: null } });
    expect(wrapper!.find("[data-productivity-window]").text()).toBe("окно не указано");
    expect(wrapper!.text()).not.toContain("30 дней");
  });
});

describe("AgentsProductivity: the states", () => {
  it("says the block is reading, and offers no profile panel yet", () => {
    const loading = mountProductivity({ agents: undefined, state: "loading" });
    expect(
      loading.find('[data-widget="agents-productivity"]').attributes("data-productivity-state"),
    ).toBe("loading");
    expect(loading.text()).toContain("Читаю продуктивность…");
    expect(loading.find("[data-widget=\"agents-profiles\"]").exists()).toBe(false);
  });

  it("says productivity is unavailable, with the code, when the block failed", () => {
    const failed = mountProductivity({ agents: undefined, state: "failed", errorCode: "collector_failed" });
    expect(
      failed.find('[data-widget="agents-productivity"]').attributes("data-productivity-state"),
    ).toBe("failed");
    expect(failed.text()).toContain("Продуктивность недоступна.");
    expect(failed.find("[data-block-error]").attributes("data-block-error")).toBe("collector_failed");
    expect(failed.find("[data-widget=\"agents-profiles\"]").exists()).toBe(false);
  });

  it("says there is no data when the block answered with no roles", () => {
    const empty = mountProductivity({ agents: { windowDays: 30, roles: [] } });
    expect(empty.find("[data-productivity-empty]").text()).toBe(
      "Данных нет: ни одной роли с запусками.",
    );
    expect(empty.find("[data-profiles-empty]").text()).toBe(
      "Данных нет: ни одной роли с запусками.",
    );
  });
});
