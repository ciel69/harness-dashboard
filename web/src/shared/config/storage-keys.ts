// The `localStorage` keys the client shares with the page it replaces.
//
// A key is a contract with the user's browser, not an implementation detail: a
// new spelling is a different key, so everyone who picked a language, a density
// or a granularity before the rebuild silently gets the default again. Each one
// below is the exact string the legacy page wrote, kept byte for byte so those
// preferences survive the switch-over; the legacy tree is gone, which makes this
// file the only copy.
//
// `vite.config.ts` never read the legacy file: it was plain data.

/** Interface language, `'en' | 'ru'`. The legacy page's `LANG_KEY`. */
export const LANG_KEY = "harness.lang";

/** Table density, `'compact' | 'full'`. The legacy page's `DENSITY_KEY`. */
export const DENSITY_KEY = "harness.density";

/** Chart granularity, `'week' | 'day'`. The legacy page's `METRIC_KEY`. */
export const METRIC_KEY = "harness.metric";

/** The two languages the dictionary is written in, in the order the switcher shows. */
export const LANGUAGES = ["en", "ru"] as const;

/** One of the values `LANGUAGES` names. */
export type Language = (typeof LANGUAGES)[number];
