// The formatting helpers, ported from the legacy page's `format.js`.
//
// The port keeps the legacy output byte-for-byte, then redesign-format R15/R17
// moves six formatters to the Russian convention: `money(0.43)` is `"0,430 ₽"`
// with a no-break space, not `"0.430 ₽"`; `int(1234567)` is `"1 234 567"`, not
// `"1234567"`; `compactNum(1234567)` is `"1,23 млн"`, not `"1.23M"`.
//
// The empty string, `null`, `undefined` and a non-finite number all read as "we
// do not have this value" and get `DASH` - a zero would be a claim about the
// data. The one exception is the frozen `exactNum`, which keeps the legacy
// reading of `''` as zero: it is now allowed only in a `title` attribute.
//
// The ruble sign goes through `t('unit.rub')`, as in the legacy file: the unit
// is a translated string, not a currency symbol baked into a formatter. Task 6
// moves the catalogue; until then the label is the legacy one and
// `unitLabel()` is the single place that spells it.
//
// **Two time zones live here on purpose.** `shortTime`/`shortDateTime` are
// frozen by `redesign-format` R15.4 and print the ISO text's own prefix, which
// is UTC on the wire; `localDateTime`/`localClock` beside them parse the
// instant and print it in the browser's zone. Human-facing labels - the header
// indicator, a table's date column, a chart's time axis - take the local pair,
// because the reader compares them with their own clock. Anything that must
// stay byte-stable keeps the frozen pair.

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

// Two separators coexist: the six mutable formatters (`num`, `int`, `money`,
// `moneyCell`, `moneyExact`, `compactNum`) group with `GROUP` (U+00A0), while
// the frozen `exactNum` keeps `SEPARATOR` (U+2009), because R15.2/R15.4 freeze
// its byte output.
const SEPARATOR = "\u2009";

/* redesign-format R15.1: the symbols are pinned in the source, never derived
   from `Intl`. The group separator of `ru-RU` and its minimal grouping depend
   on the host's ICU/CLDR data, and one input has to give one byte on every
   machine. Digits still come from `toFixed`/`Math.round`; the separators are
   inserted here, explicitly. */
const GROUP = "\u00a0";

/** Inserts a no-break space every three digits of a finished integer string. */
function groupInteger(text: string): string {
  const negative = text.startsWith("-");
  const digits = negative ? text.slice(1) : text;
  // `toFixed` switches to exponential notation past 1e21; there is no integer
  // part to walk there, so the string is printed as it came.
  if (!/^\d+$/.test(digits)) return text;
  let grouped = "";
  for (let i = 0; i < digits.length; i += 1) {
    const fromRight = digits.length - i;
    if (i > 0 && fromRight % 3 === 0) grouped += GROUP;
    grouped += digits[i];
  }
  return negative ? `-${grouped}` : grouped;
}

/**
 * `toFixed(digits)`, a comma for the decimal point, and optional grouping -
 * applied to the digits the rounded string actually has, so `999.995` groups
 * as `1 000` and not as `999`.
 */
function decimal(value: number, digits: number, grouping: boolean): string {
  const text = value.toFixed(digits).replace(".", ",");
  if (!grouping) return text;
  const comma = text.indexOf(",");
  if (comma === -1) return groupInteger(text);
  return `${groupInteger(text.slice(0, comma))}${text.slice(comma)}`;
}

/**
 * A non-finite / missing value, or the number, coerced for a formatter.
 *
 * The empty string is "we do not have this value" here, not zero: `Number('')`
 * is `0`, and a zero would be a claim about data we never received (R17.2).
 * The five formatters that keep the legacy reading of `''` call
 * `finiteLegacy` instead.
 */
function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/**
 * The pre-R15 coercion, kept only for the frozen `exactNum`.
 *
 * `''` is **not** refused here: `Number('') === 0`, so the legacy board printed
 * `0` for an empty string, and `exactNum` still prints the same. Its owner test
 * pins that against the legacy module itself rather than against a hand-written
 * expectation, so the quirk is recorded, not debated.
 */
function finiteLegacy(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/** `num(value, digits = 1)` - fixed decimals, grouped, comma, dash when missing. */
export function num(value: unknown, digits = 1): string {
  const n = finite(value);
  if (n === null) return DASH;
  return decimal(n, digits, true);
}

/**
 * `int(value)` - the nearest whole number, grouped from the fourth digit.
 *
 * Rounds with `Math.round` before grouping, not `toFixed(0)`: `toFixed` keeps
 * the sign of a rounded-away negative (`(-0.4).toFixed(0)` is "-0"), while
 * `Math.round(-0.4)` is `-0` and `String(-0)` is "0" - the spec's reading.
 */
export function int(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return groupInteger(String(Math.round(n)));
}

/* Money is what the ledger calls credits, and it is denominated in rubles.
   Small amounts keep a third digit: 0.43 and 0.47 are different tasks. */
function moneyDigits(n: number): number {
  return Math.abs(n) < 1 && n !== 0 ? 3 : 2;
}

/**
 * `money(value)` - two decimals, three below one, grouped, then a no-break
 * space and the ruble label, so the number and its unit never split a line.
 */
export function money(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return `${decimal(n, moneyDigits(n), true)}\u00a0${unitLabel()}`;
}

/** `moneyCell(value)` - the same digits without the unit, for a `<td>`. */
export function moneyCell(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return decimal(n, moneyDigits(n), true);
}

/* Exact rubles for the detail panel: billing keeps four decimals, and the
   difference between 0.4 and 0.44 is a real one. Grouping matches `money`:
   this is the same table, one column over. */
export function moneyExact(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  return `${decimal(n, 4, true)}\u00a0${unitLabel()}`;
}

/**
 * `compactNum(value)` - billions and millions with two decimals, thousands with
 * one, anything below ten thousand rounded and grouped.
 *
 * The branch is chosen on `|n|` **before** rounding, so a value just under a
 * threshold prints as it is instead of jumping into the next unit:
 * `compactNum(999999)` is `"1000,0 тыс."`, not `"1,00 млн"` - the number
 * rounded up, but the reader was told "thousands", and that stays true.
 * The mantissa is not grouped: `"1,23 млн"`, never `"1 ,23 млн"`.
 */
export function compactNum(value: unknown): string {
  const n = finite(value);
  if (n === null) return DASH;
  const magnitude = Math.abs(n);
  if (magnitude >= 1e9) return `${decimal(n / 1e9, 2, false)}\u00a0млрд`;
  if (magnitude >= 1e6) return `${decimal(n / 1e6, 2, false)}\u00a0млн`;
  if (magnitude >= 1e4) return `${decimal(n / 1e3, 1, false)}\u00a0тыс.`;
  return groupInteger(String(Math.round(n)));
}

/**
 * `exactNum(value)` - the whole number with thin-space group separators.
 * Written as the legacy regex, not `toLocaleString`: the output of the latter
 * follows the host locale, and this string is asserted against a fixture.
 */
export function exactNum(value: unknown): string {
  const n = finiteLegacy(value);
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

/** The instant a value names, or `null` when it names none. */
function instant(isoValue: unknown): Date | null {
  if (!isoValue) return null;
  const text = String(isoValue);
  // Only ISO text is an instant here: `Date.parse("12")` answers a date in
  // 2001, and a reader would get a plausible-looking wrong moment instead of
  // the value that was actually handed over.
  if (!ISO_PREFIX.test(text)) return null;
  const ms = Date.parse(text);
  return Number.isFinite(ms) ? new Date(ms) : null;
}

/** Two digits, so a moment never reads `9.1` or `5:26`. */
function two(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/**
 * "2026-11-29T12:26:00Z" -> "29.11 15:26": the instant, in the **browser's own
 * zone**.
 *
 * This is the human-facing half of the pair: a reader compares the badge, a
 * table cell or an axis with their own clock, so the number has to be their
 * local time. The frozen `shortTime`/`shortDateTime` keep printing the ISO
 * text's own prefix (UTC) for anything that has to stay byte-stable.
 *
 * The separators are written here, not taken from `Intl` (redesign-format
 * R15.1): the shape of the string is the product's, only the zone is the
 * host's. A value that is not ISO comes back as the text it was.
 */
export function localDateTime(isoValue: unknown): string {
  if (!isoValue) return DASH;
  const at = instant(isoValue);
  if (at === null) return String(isoValue);
  return `${two(at.getDate())}.${two(at.getMonth() + 1)} ${two(at.getHours())}:${two(at.getMinutes())}`;
}

/**
 * "2026-11-29T12:26:00Z" -> "15:26": the time of day in the browser's own zone.
 *
 * The short form for places where the day is already established by the
 * surrounding context - a chart axis inside a range picker, the header
 * indicator. Same non-ISO fallback as `localDateTime`.
 */
export function localClock(isoValue: unknown): string {
  if (!isoValue) return DASH;
  const at = instant(isoValue);
  if (at === null) return String(isoValue);
  return `${two(at.getHours())}:${two(at.getMinutes())}`;
}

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
