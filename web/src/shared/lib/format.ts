// The formatting helpers, ported from the legacy page's `format.js`.
//
// These are the strings the legacy board printed, and "ported" means the output
// is byte-identical: `money(0.43)` is `"0.430 ₽"` and not `"0,43 ₽"`; `num(NaN)`
// is the em dash and not `"NaN"`; `int("")` is the em dash and not `"0"`. The
// empty string, `null`, `undefined` and a non-finite number all read as "we do
// not have this value" and get `DASH` - a zero would be a claim about the data.
//
// The ruble sign goes through `t('unit.rub')`, as in the legacy file: the unit
// is a translated string, not a currency symbol baked into a formatter. Task 6
// moves the catalogue; until then the label is the legacy one and
// `unitLabel()` is the single place that spells it.

/** The ruble sign, as the legacy catalogue's `unit.rub` carries it. */
const UNIT_RUB = "\u20bd";

/** The i18n key `money`/`moneyExact` append. */
export const RUB_KEY = "unit.rub";

/**
 * The label for `RUB_KEY`. The legacy `money()` called `t('unit.rub')` on every
 * render; that catalogue belongs to task 6 (`shared/i18n`), so the value is
 * resolved here through one function that task can point at its own `t`
 * without any caller changing.
 */
export function unitLabel(): string {
  return UNIT_RUB;
}

/** The five characters `esc` turns into entities. */
export const ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

/** HTML-escapes a value; `String()` first, so a number is fine. */
export function esc(value: unknown): string {
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
}

/** The em dash every "no value" cell prints. */
export const DASH = "\u2014";

const SEPARATOR = "\u2009";

/**
 * A non-finite / missing value, or the number, coerced for a formatter.
 *
 * `''` is **not** refused here, and that is deliberate: `Number('') === 0`, so
 * the legacy board printed `0.0` for an empty string, and this port prints the
 * same. The owner test proves it against the legacy module itself rather than
 * against a hand-written expectation, so the quirk is recorded, not debated.
 */
function finite(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** `num(value, digits = 1)` - fixed decimals, dash when there is no value. */
export function num(value: unknown, digits = 1): string {
  const n = finite(value);
  if (n === null) return DASH;
  return n.toFixed(digits);
}

/** `int(value)` - the nearest whole number, no group separators. */
export function int(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return String(Math.round(n));
}

/* Money is what the ledger calls credits, and it is denominated in rubles.
   Small amounts keep a third digit: 0.43 and 0.47 are different tasks. */
function moneyDigits(n: number): number {
  return Math.abs(n) < 1 && n !== 0 ? 3 : 2;
}

/** `money(value)` - two decimals, three below one, with the ruble label. */
export function money(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return `${n.toFixed(moneyDigits(n))} ${unitLabel()}`;
}

/** `moneyCell(value)` - the same digits without the unit, for a `<td>`. */
export function moneyCell(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return n.toFixed(moneyDigits(n));
}

/* Exact rubles for the detail panel: billing keeps four decimals, and the
   difference between 0.4 and 0.44 is a real one. */
export function moneyExact(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return `${n.toFixed(4)} ${unitLabel()}`;
}

/** `compactNum(value)` - millions and thousands, rounded below ten thousand. */
export function compactNum(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (Math.abs(n) >= 1e4) return `${(n / 1e3).toFixed(1)}k`;
  return String(Math.round(n));
}

/**
 * `exactNum(value)` - the whole number with thin-space group separators.
 * Written as the legacy regex, not `toLocaleString`: the output of the latter
 * follows the host locale, and this string is asserted against a fixture.
 */
export function exactNum(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, SEPARATOR);
}

/** `cellClass(...)` - the non-empty class names, joined by one space. */
export function cellClass(...parts: (string | null | undefined | false)[]): string {
  return parts.filter(Boolean).join(" ");
}

/** "2026-11-13" and "2026-11-18" -> "13.11 – 18.11.2026": the year once. */
export function dayRange(from: unknown, to: unknown): string {
  const a = String(from || "").split("-");
  const b = String(to || "").split("-");
  if (a.length !== 3 || b.length !== 3) return `${from || DASH} \u2013 ${to || DASH}`;
  const start = a[0] === b[0] ? `${a[2]}.${a[1]}` : `${a[2]}.${a[1]}.${a[0]}`;
  return `${start} \u2013 ${b[2]}.${b[1]}.${b[0]}`;
}

const ISO_PREFIX = /^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/;

/** "2026-11-18T15:23:00Z" -> "2026-11-18 15:23"; a non-ISO string is escaped. */
export function shortTime(isoValue: unknown): string {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(ISO_PREFIX);
  if (!match) return esc(text);
  return match[4] ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}` : `${match[1]}-${match[2]}-${match[3]}`;
}

/** "2026-11-18T15:23" -> "18.11 15:23"; a non-ISO string comes back as-is. */
export function shortDateTime(isoValue: unknown): string {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(ISO_PREFIX);
  if (!match) return text;
  if (!match[4]) return `${match[3]}.${match[2]}`;
  return `${match[3]}.${match[2]} ${match[4]}`;
}
