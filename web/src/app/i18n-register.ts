// The one registration point for the dictionary (frontend-vue R12).
//
// `shared/i18n/registry.ts` keeps the catalogues but reaches for no files:
// the loader lives here, in the `app` layer, because collecting catalogues
// is a decision about the client as a whole. Every slice that ships an
// `i18n/<locale>.json` next to its code is registered by the same walk, and
// no slice registers anything itself - so "which sentences does this client
// know" has one answer, and the parity check (`web/tests/i18n-parity.test.ts`)
// judges the very same files.
//
// Two file shapes answer to one rule. A slice catalogue is `i18n/en.json` -
// the locale is the basename; the ported dictionary is `legacy.en.json` - the
// locale is the suffix. The item's pattern names the first shape; the legacy
// table is the second, and `shared/i18n/index.ts` says this walk collects
// both with one `import.meta.glob`, because a registration that missed the
// legacy table would paint every sentence as its own key.
//
// Files are walked in path order, so a key shared by two tables has one
// winner on every load rather than the glob's incidental order;
// `registerMessages` gives the later table precedence, which is how a slice
// refines the legacy sentence for its own view without any call site knowing
// which table answered.

import type { Language } from "@/shared/config";
import { registerMessages, type Messages } from "@/shared/i18n";

/** Every catalogue file on disk, as Vite sees it, table-only via `import: "default"`. */
const CATALOGUES = import.meta.glob<Messages>("../**/i18n/*.json", {
  eager: true,
  import: "default",
});

/** The locale a catalogue file name carries, or `null` for any other file. */
function localeOf(file: string): Language | null {
  const base = file.slice(file.lastIndexOf("/") + 1);
  if (base === "en.json" || base.endsWith(".en.json")) return "en";
  if (base === "ru.json" || base.endsWith(".ru.json")) return "ru";
  return null;
}

/**
 * Registers every catalogue the client can load, both languages.
 *
 * Idempotent: registering the same tables again merges them onto themselves.
 * Returns the files it registered, so a test can see that the walk found the
 * dictionary rather than an empty union.
 */
/** Whether a catalogue file is the ported dictionary rather than a slice's own. */
function isLegacy(file: string): boolean {
  return file.includes("/legacy.");
}

export function registerCatalogues(): string[] {
  // The ported dictionary goes first, every slice catalogue after it: a slice
  // refines a legacy sentence by defining the same key, and the later table
  // wins. Sorting by path alone put `shared/` after `pages/` and `widgets/`,
  // so the legacy table silently overrode the slice instead - measured
  // 01.12.2026, the Tasks page's own `col.claim: "Заявка"` rendered as the
  // legacy «В работе» and the column's new tooltip never appeared.
  const files = Object.keys(CATALOGUES).sort((left, right) => {
    const legacyLeft = isLegacy(left);
    const legacyRight = isLegacy(right);
    if (legacyLeft !== legacyRight) return legacyLeft ? -1 : 1;
    return left.localeCompare(right);
  });
  const registered: string[] = [];
  for (const file of files) {
    const locale = localeOf(file);
    if (locale === null) continue;
    registerMessages(locale, CATALOGUES[file]);
    registered.push(file);
  }
  return registered;
}
