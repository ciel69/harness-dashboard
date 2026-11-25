// Public entry of the `i18n` segment - the only import path a caller may use.
//
// The surface is what a consumer needs and nothing else:
//
//   - `t` / `message` - a sentence, with or without placeholder substitution;
//   - `lang` - the reactive current language, so a `computed` re-runs on change;
//   - `setLanguage` - the one way to change it, which also persists it;
//   - `registerMessages` - for the single loader in `app/` (task 12), which is
//     in another layer and may not reach into `model/`.
//
// The exported tables (`legacy.en.json`, `legacy.ru.json`) sit here as data, not
// as a module: `app/i18n-register.ts` collects them with `import.meta.glob`,
// the same way it collects every slice catalogue, so registration has one shape
// for both kinds of source.

export { t, message } from "./t";
export type { TVars } from "./t";

export { FALLBACK_LOCALE, lang, registerMessages, setLanguage } from "./registry";
export type { Messages } from "./registry";

export type { Language } from "@/shared/config";
