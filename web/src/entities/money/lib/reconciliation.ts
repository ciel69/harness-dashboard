// The reconciliation line under the hero, ported from `src/main.js`
// (`finiteRub`, `reconciliationLine`) with the same logic and the same output
// strings: this is a move, not a redesign, and the owner test asserts the
// legacy sentences byte for byte in both languages.
//
// The rule the line rests on is the one the whole money surface follows:
// absence must never read as zero. A non-number, `NaN` and an `Infinity` are
// all "we do not have this value", so they print the em dash (or the words that
// stand in for a figure), never a bare `0`.

import { DASH, money } from "../../../shared/lib";
import { t } from "../../../shared/i18n";

// The provider names the legacy block knows; `providerName` below lives in
// `provider-spend.ts`, but the reconciliation line needs the very same naming
// rule for `no-counter:<id>` warnings, so it is imported from there rather than
// written twice - the two would drift otherwise.
import { providerName } from "./provider-spend";

/**
 * `finiteRub(value)` - a finite number, or `null` for everything else.
 *
 * `typeof value === "number"` first on purpose: a numeric *string* is not a
 * money figure here, because the one place a string is a figure (`rubles`)
 * coerces it itself, and this function's caller wants the strict rule.
 */
export function finiteRub(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** The block `reconciliationLine` reads; every field is optional on a wire payload. */
export interface ReconciliationBlock {
  confirmedRub?: unknown;
  estimatedRub?: unknown;
  warnings?: unknown;
}

/**
 * The one line under the hero: what the providers' counters confirm, what is
 * only an estimate, and who publishes no counter. A payload with no
 * `confirmedRub` prints dashes, never numbers - absence must not read as zero.
 *
 * `dash` is the word for a part the payload does not carry. The default is the
 * em dash the money page prints in a table cell; the Overview page passes a
 * phrase instead, because a lone `—` between two bullets reads as a missing
 * field of this sentence rather than as "this part is absent".
 */
export function reconciliationLine(
  block: ReconciliationBlock | null | undefined,
  dash: string = DASH,
): string {
  if (!block || finiteRub(block.confirmedRub) === null) {
    return t("money.reconConfirmed", { value: dash });
  }
  const estimate =
    finiteRub(block.estimatedRub) !== null
      ? `\u2248 ${money(block.estimatedRub)}`
      : t("money.reconNoData");
  const names = ((block.warnings || []) as unknown[])
    .filter((code): code is string => typeof code === "string" && code.startsWith("no-counter:"))
    .map((code) => code.slice("no-counter:".length))
    .map((id) => providerName(id));
  const parts = [
    t("money.reconConfirmed", { value: money(block.confirmedRub) }),
    t("money.reconEstimate", { value: estimate }),
  ];
  if (names.length) parts.push(t("money.reconNoCounter", { providers: names.join(", ") }));
  return parts.join(" \u00b7 ");
}
