// Owner test for `scripts/check-fsd.mjs` (frontend-vue requirement 2).
//
// The checker is run as a process, not imported, for the same reason the build
// is: its exit code is the contract the rest of the pipeline (`npm run
// check:fsd`, the spec's acceptance) reads. The fixtures are the negative cases
// the spec demands - a checker that only ever prints nothing is not a checker,
// so each tree below is a different way of breaking FSD and must fail with the
// rule id it is named for.
//
// The fixtures live under `web/tests/fixtures/fsd-*`; paths here are relative to
// the repository root because the checker itself resolves `--root` from cwd.

import { spawnSync } from "node:child_process";
import path from "node:path";

import { describe, expect, it } from "vitest";

// `web/vitest.config.ts` sets Vitest's root to `web/`, but the process cwd is
// wherever `npm test` was launched (the repository root). `import.meta.dirname`
// is this file's directory (`web/tests/`), and the repository root - where
// `scripts/check-fsd.mjs` lives - is two levels up. It is used instead of
// `import.meta.url` because Vitest's transform hands the latter a non-`file:`
// URL.
const HERE = import.meta.dirname;
const WEB_ROOT = path.resolve(HERE, "..");
const REPO_ROOT = path.resolve(HERE, "..", "..");
const CHECKER = path.join(REPO_ROOT, "scripts", "check-fsd.mjs");
const FIXTURES = path.join(WEB_ROOT, "tests", "fixtures");

/**
 * Runs the checker against a fixture tree and returns the exit code and the
 * findings split into lines.
 *
 * @param {string[]} args
 * @returns {{ code: number, lines: string[] }}
 */
function runChecker(...args: string[]) {
  const result = spawnSync(process.execPath, [CHECKER, ...args], {
    cwd: REPO_ROOT,
    encoding: "utf8",
  });
  const lines = `${result.stdout ?? ""}`
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  return { code: result.status ?? -1, lines };
}

/**
 * Runs against one named fixture directory.
 *
 * @param {string} name
 */
function runFixture(name: string) {
  return runChecker("--root", path.join(FIXTURES, name));
}

describe("check-fsd: clean tree", () => {
  it("passes the real web/src tree", () => {
    // No `--root`: the default is `web/src`, the tree the spec talks about.
    const { code, lines } = runChecker();
    expect(lines).toEqual([]);
    expect(code).toBe(0);
  });

  it("passes the clean fixture: every legal shape, including import.meta.glob", () => {
    const { code, lines } = runFixture("fsd-clean");
    expect(lines).toEqual([]);
    expect(code).toBe(0);
  });
});

describe("check-fsd: each fixture fails with the rule it is named for", () => {
  it("fsd-up: importing a layer above is LAYER-UP", () => {
    const { code, lines } = runFixture("fsd-up");
    expect(code).toBe(1);
    expect(lines).toContain("entities/otel/index.ts:3 LAYER-UP");
  });

  it("fsd-cross-slice: another slice of the same layer is CROSS-SLICE", () => {
    const { code, lines } = runFixture("fsd-cross-slice");
    expect(code).toBe(1);
    expect(lines).toContain("pages/overview/index.ts:3 CROSS-SLICE");
  });

  it("fsd-deep: a deep path into the slice internals is DEEP-IMPORT", () => {
    const { code, lines } = runFixture("fsd-deep");
    expect(code).toBe(1);
    expect(lines).toContain("widgets/otel-cost/index.ts:4 DEEP-IMPORT");
  });

  it("fsd-echarts: echarts outside shared/ui/chart is ECHARTS-HOME", () => {
    const { code, lines } = runFixture("fsd-echarts");
    expect(code).toBe(1);
    expect(lines).toContain("widgets/otel-cost/index.ts:4 ECHARTS-HOME");
    expect(lines).toContain("widgets/otel-cost/index.ts:5 ECHARTS-HOME");
  });

  it("fsd-fetch: fetch/new EventSource outside shared/api is FETCH-HOME", () => {
    const { code, lines } = runFixture("fsd-fetch");
    expect(code).toBe(1);
    expect(lines).toContain("widgets/otel-cost/index.ts:5 FETCH-HOME");
    expect(lines).toContain("widgets/otel-cost/index.ts:10 FETCH-HOME");
  });
});

describe("check-fsd: exit code 2 on bad invocation", () => {
  it("a missing --root directory is code 2", () => {
    const { code } = runChecker("--root", path.join(FIXTURES, "fsd-does-not-exist"));
    expect(code).toBe(2);
  });

  it("an unknown flag is code 2", () => {
    const { code } = runChecker("--bogus");
    expect(code).toBe(2);
  });
});
