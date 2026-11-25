// A test-time alias for `shared/i18n` at runtime, so the money slice can be
// imported by a runner that has no `@/` alias map.
//
// `reconciliation.ts` and `provider-spend.ts` import `t` from `shared/i18n`;
// the production entry reaches `@/shared/config` through `registry.ts`, and that
// bare alias fails under `npx vitest run web/src/entities/money` (no
// `web/vite.config.ts`). `npm test` loads the config, so the same statement
// resolves two different files depending on how it is run.
//
// `vi.mock(path, …)` is keyed on the *written* specifier, not the resolved file,
// so the test mocks both spellings onto the harness: `@/shared/i18n` (what the
// alias would expand to) and the relative path the money files actually write.
// Whichever one the runner resolves first, it lands on the same catalogue.

import { vi } from "vitest";

vi.mock("../../../shared/i18n", () => import("./i18n-harness"));
