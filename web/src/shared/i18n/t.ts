// The translation runtime (frontend-vue requirement 12.1), ported from the
// legacy `src/i18n.js` `t()`: same substitution, same fallbacks, same silence
// about everything else.
//
// The behaviour is a contract, not a preference - that is the whole point of
// the rebuild: the same 600+ sentences already ship in the page these components
// replace, and a reader moving between the two must not see a different
// sentence, a re-expanded placeholder or an `undefined` where a figure belongs.
// Each rule below is an owner test in `t.test.ts`:
//
//   - **Exactly one pass over `\w+`.** A variable whose *value* contains
//     `{other}` is inserted verbatim and never expanded again: data can never be
//     read as a placeholder, so a ledger field holding braces stays a field.
//   - **An unknown placeholder stays literal** (`{y}`), never `''`. A figure the
//     caller forgot to pass is visible as a hole, not silently a zero.
//   - **A missing key falls back to `en`, then to the key itself**, so an
//     untranslated string shows its own id in the UI instead of an empty node.
//   - **No pluralisation and no escaping.** `format.ts` owns thousands
//     separators and money; `t` must not hold a second opinion about digits.
//
// The language is the reactive `lang` from `./registry`, which persists under
// the legacy `localStorage` key. Reading `t()` inside a `computed` therefore
// re-runs it when the language changes - no event bus, no manual refresh.

import { catalogue, FALLBACK_LOCALE, lang, type Messages } from "./registry";

export type { Messages };

/**
 * What a placeholder can interpolate: anything `String()` renders.
 *
 * `undefined` is allowed on purpose and means "no variable": the legacy `t`
 * distinguishes a *missing* name (left literal) from a falsy value (`0`, `''`,
 * `false` - rendered), and a caller forwarding an optional field
 * (`{ name: row.name }` where `name` is `string | undefined`) must get that same
 * behaviour rather than a cast at every call site.
 */
export type TVars = Record<string, string | number | boolean | undefined>;

/**
 * `{name}` with a word inside: the legacy pattern, character for character.
 *
 * Not global-shared across calls (each `replace` starts from zero) and not
 * anchored, so `{a}{b}` is two placeholders and `{{a}}` is one literal brace on
 * each side of one - exactly what `String.replace` does with the same regex.
 */
const PLACEHOLDER = /\{(\w+)\}/g;

/**
 * The sentence for `key` in the current language.
 *
 * A key missing from the current language falls back to `en`, and a key missing
 * everywhere returns itself. `vars` is optional: a sentence without
 * placeholders needs none, and passing an object that lacks a name leaves that
 * name as written.
 */
export function t(key: string, vars?: TVars): string {
  const text = message(key) ?? key;
  if (vars === undefined) return text;
  return text.replace(PLACEHOLDER, (match, name: string) => {
    const value = vars[name];
    return value === undefined ? match : String(value);
  });
}

/**
 * The raw sentence for `key`: the current catalogue first, then `en`.
 *
 * Also useful where a caller needs the sentence without substituting yet - a
 * `<title>` set later, a label compared in a test - so it is exported rather
 * than kept private to `t`.
 */
export function message(key: string): string | undefined {
  const current: Messages | undefined = catalogue(lang.value);
  const chosen = current?.[key];
  if (chosen !== undefined) return chosen;
  if (lang.value === FALLBACK_LOCALE) return undefined;
  return catalogue(FALLBACK_LOCALE)?.[key];
}
