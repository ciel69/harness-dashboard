// The i18n runtime the `entities/money` owner tests run against.
//
// Why not the production `shared/i18n` entry: it reaches `@/shared/config`
// through `registry.ts`, and that alias is declared in `web/vite.config.ts`.
// `npm test` loads that config; the owner command
// `npx vitest run web/src/entities/money` loads no config at all, and both must
// pass. `vi.mock` cannot bridge the gap - a mock is keyed on the specifier the
// importer wrote, and the alias rewrites that specifier before the mock is
// matched, so the same statement resolves differently in the two modes.
//
// So the tests swap the *binding* instead: the production `t()` from
// `shared/i18n/t.ts` (whose own imports are relative, so it loads either way) is
// wrapped with `vi.spyOn` in `load()`, and this module is what the wrapper reads.
// The money code keeps its real import path and the real one-pass substitution -
// `substitute()` below is the runtime's own `PLACEHOLDER` loop - only the
// catalogue and the language come from here, which is exactly what the tests
// need to reach both dictionaries.

import { ref } from "vue";

/** One locale's flat table. */
export type Messages = Record<string, string>;

/** The variables a sentence may interpolate. */
export type TVars = Record<string, string | number | boolean | undefined>;

/** The current language, reactive, as the production registry exposes it. */
export const lang = ref<"en" | "ru">("en");

/** The fallback a missing key falls back to (requirement 12.1). */
export const FALLBACK_LOCALE = "en" as const;

/** Every registered table, per language. */
const tables = new Map<string, Messages>();

/** `{name}` with a word inside - the pattern `t.ts` uses, character for character. */
const PLACEHOLDER = /\{(\w+)\}/g;

/** Adds one locale's table; a later registration wins on a shared key. */
export function registerMessages(locale: "en" | "ru", table: Messages): void {
  tables.set(locale, { ...(tables.get(locale) ?? {}), ...table });
}

/** Switches the language: the ref `t()` reads. */
export function setLanguage(next: "en" | "ru"): void {
  lang.value = next;
}

/** The sentence for `key`: the current table, then `en`, then the key itself. */
export function message(key: string): string | undefined {
  return tables.get(lang.value)?.[key] ?? tables.get(FALLBACK_LOCALE)?.[key];
}

/** `t(key, vars)`: one substitution pass; an unknown name is left literal. */
export function t(key: string, vars?: TVars): string {
  const text = message(key) ?? key;
  if (vars === undefined) return text;
  return text.replace(PLACEHOLDER, (match, name: string) => {
    const value = vars[name];
    return value === undefined ? match : String(value);
  });
}
