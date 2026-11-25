// The `en`/`ru` comparison behind `i18n-parity.test.ts` (frontend-vue R12.2).
//
// It lives in a module of its own for one reason: the *same* function judges the
// live catalogues and the synthetic negatives. A check written once inside the
// local case and once inside the negative case can drift, and then a green
// suite says nothing about the files on disk. Here the only thing the tests do
// differently is what they hand it.
//
// The rules are two, both from the requirement: equal key sets, and equal
// placeholder sets per key. Placeholders are read with the runtime's own pattern
// (`\w+`, the legacy one), so the checker cannot disagree with `t` about what a
// placeholder is - `{a-b}` is not one in either.

/** `{name}` where `name` is `\w+`: the legacy pattern, used by `t` as well. */
const PLACEHOLDER = /\{(\w+)\}/g;

/** A catalogue: key to sentence. */
export type Table = Record<string, string>;

/** One key whose placeholders differ between the two languages. */
export interface PlaceholderFinding {
  readonly key: string;
  /** Sorted placeholder names in `en`. */
  readonly en: string[];
  /** Sorted placeholder names in `ru`. */
  readonly ru: string[];
}

/** What one comparison found. `ok` is true only when all three lists are empty. */
export interface ParityFindings {
  /** Keys `en` has and `ru` does not. */
  readonly missingInRu: string[];
  /** Keys `ru` has and `en` does not. */
  readonly missingInEn: string[];
  /** Keys both have, whose `{placeholders}` are not the same set. */
  readonly placeholders: PlaceholderFinding[];
  readonly ok: boolean;
}

/**
 * The placeholder names in one sentence, sorted and deduplicated.
 *
 * Sorted so two sets can be compared and *printed* in a stable order: a failure
 * that shuffles its own evidence is a failure nobody can act on.
 */
export function placeholderSet(sentence: string): string[] {
  const names = new Set<string>();
  // `replace` rather than `matchAll` for the same one-pass semantics the
  // runtime has; the callback only collects.
  sentence.replace(PLACEHOLDER, (_match, name: string) => {
    names.add(name);
    return _match;
  });
  return [...names].sort();
}

/** Whether two sorted name lists hold the same names. */
function sameNames(left: readonly string[], right: readonly string[]): boolean {
  return left.length === right.length && left.every((name, index) => name === right[index]);
}

/**
 * Compares two catalogues. Keys present in only one language are reported
 * separately from placeholder drift, because the two are fixed differently: the
 * first needs a translation, the second needs someone to read the sentence.
 */
export function compareLocales(en: Table, ru: Table): ParityFindings {
  const missingInRu = Object.keys(en)
    .filter((key) => !(key in ru))
    .sort();
  const missingInEn = Object.keys(ru)
    .filter((key) => !(key in en))
    .sort();

  const placeholders: PlaceholderFinding[] = [];
  for (const key of Object.keys(en).sort()) {
    if (!(key in ru)) continue;
    const enNames = placeholderSet(en[key]);
    const ruNames = placeholderSet(ru[key]);
    if (!sameNames(enNames, ruNames)) placeholders.push({ key, en: enNames, ru: ruNames });
  }

  return {
    missingInRu,
    missingInEn,
    placeholders,
    ok: missingInRu.length === 0 && missingInEn.length === 0 && placeholders.length === 0,
  };
}
