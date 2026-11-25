// The catalogue registry: which tables exist, and which language is current.
//
// Two responsibilities, kept apart from `t.ts` on purpose:
//
//   1. **Catalogues.** `registerMessages(locale, table)` adds one locale's flat
//      table. There is one registration point (`app/i18n-register.ts`, task 12)
//      that pulls the exported legacy table and every slice catalogue in, and
//      nothing else calls it, so "which strings does the client know" has a
//      single answer.
//   2. **The chosen language.** A reactive `lang` plus the two functions that
//      persist it under the key the legacy page already writes
//      (`LANG_KEY` in `shared/config/storage-keys.ts`). A user who picked `ru`
//      before the rebuild keeps `ru` after it - the key is the same string, so
//      the browser carries the choice across the cut-over.
//
// Storage access is guarded the way the legacy `readStored`/`writeStored` are:
// a browser in private mode, or a test with no `localStorage` at all, must not
// make the client throw over a preference. A failed read is "nothing stored"; a
// failed write keeps the choice for this session.

import { ref, type Ref } from "vue";

import { LANG_KEY, LANGUAGES, type Language } from "@/shared/config";

/** One locale's flat table. Values are whole sentences, placeholders and all. */
export type Messages = Record<string, string>;

/** Every catalogue registered so far, per locale. */
const catalogues = new Map<Language, Messages>();

/** The language every lookup falls back to; `requirement 12.1`'s "fall back to en". */
export const FALLBACK_LOCALE: Language = "en";

/**
 * The current language, reactive.
 *
 * A `ref` rather than a plain variable: a component that reads `t()` inside a
 * `computed` or a `render` must re-render when the language changes, and Vue
 * only tracks what a reactive read touched. It starts from storage, and is
 * re-read by `setLanguage` - not by the registry - so nothing here needs the DOM.
 */
export const lang: Ref<Language> = ref(initialLanguage());

/** True for one of the strings the dictionary is written in. */
export function isLanguage(value: unknown): value is Language {
  return typeof value === "string" && (LANGUAGES as readonly string[]).includes(value);
}

/** The stored language if it is a language this client speaks, else `null`. */
export function readStoredLanguage(): Language | null {
  try {
    const value = window.localStorage.getItem(LANG_KEY);
    return isLanguage(value) ? value : null;
  } catch {
    return null;
  }
}

/** Persists a language under `LANG_KEY`; a refusal is not an error. */
export function writeStoredLanguage(value: Language): void {
  try {
    window.localStorage.setItem(LANG_KEY, value);
  } catch {
    /* private mode: keep the choice for this session only */
  }
}

/**
 * The language to start in: what was stored, otherwise what the browser asks
 * for. `navigator.language` starting with `ru` means `ru`, everything else
 * `en` - the legacy `initialLang()` rule, so a first visit lands the same way.
 */
export function initialLanguage(): Language {
  const stored = readStoredLanguage();
  if (stored !== null) return stored;
  const browser = typeof navigator === "undefined" ? "" : (navigator.language || "").toLowerCase();
  return browser.startsWith("ru") ? "ru" : FALLBACK_LOCALE;
}

/**
 * Switches the language: the reactive value, the persisted key, and the
 * document's own `lang` attribute - so a screen reader, a spellchecker and the
 * browser's hyphenation follow the choice instead of lagging behind it.
 *
 * Setting the same language twice is not an error and still re-persists, which
 * repairs a key the browser dropped while the client ran.
 */
export function setLanguage(next: Language): void {
  lang.value = next;
  writeStoredLanguage(next);
  if (typeof document !== "undefined") document.documentElement.lang = next;
}

/**
 * Adds one locale's table. Later registrations win on a shared key, which is
 * how a slice catalogue refines the legacy sentence for the same key without
 * any call site knowing which table answered.
 */
export function registerMessages(locale: Language, table: Messages): void {
  const merged = catalogues.get(locale) ?? {};
  catalogues.set(locale, { ...merged, ...table });
}

/** The catalogue `t` reads: the chosen language, `en` underneath it. */
export function catalogue(locale: Language): Messages | undefined {
  return catalogues.get(locale);
}

/** Read-only view of every registered catalogue, for tests and the parity check. */
export function registered(): ReadonlyMap<Language, Messages> {
  return catalogues;
}
