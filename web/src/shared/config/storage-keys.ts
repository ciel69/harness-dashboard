// The `localStorage` keys the client shares with the page it replaces.
//
// A key is a contract with the user's browser, not an implementation detail: a
// new spelling is a different key, so everyone who picked a language, a density
// or a granularity before the rebuild silently gets the default again. Each one
// below is therefore the exact string `src/state.js` writes today, and
// `web/src/shared/config/storage-keys.test.ts` reads that file and fails if the
// two ever disagree. Task 23 deletes `src/`, and this file becomes the only
// copy - which is why the test exists while both still do.
//
// `vite.config.ts` reaches `src/state.js` at no point: the file is plain data.

/** Interface language, `'en' | 'ru'`. `src/state.js` `LANG_KEY`. */
export const LANG_KEY = "harness.lang";

/** Table density, `'compact' | 'full'`. `src/state.js` `DENSITY_KEY`. */
export const DENSITY_KEY = "harness.density";

/** Chart granularity, `'week' | 'day'`. `src/state.js` `METRIC_KEY`. */
export const METRIC_KEY = "harness.metric";

/** The two languages the dictionary is written in, in the order the switcher shows. */
export const LANGUAGES = ["en", "ru"] as const;

/** One of the values `LANGUAGES` names. */
export type Language = (typeof LANGUAGES)[number];
