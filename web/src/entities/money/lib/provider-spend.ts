// The provider caption under the spend chart, ported from `src/main.js`
// (`providerBlockView`, `providerLineView` and their private helpers) with the
// same logic and the same output strings. Every figure of the block passes
// through one reading rule (`figure`), so a missing side reads "not measured"
// instead of a bare `0 ₽`, and every sentence is a catalogue string, never a
// number formatted by hand.

import { DASH, exactNum, int, moneyCell, num } from "../../../shared/lib";
import { t } from "../../../shared/i18n";

/** The ruble and dollar signs, as the legacy file spells them. */
const RUB_SYMBOL = "\u20bd";
const USD_SYMBOL = "$";

/** "YYYY-MM-DD" of an ISO stamp: the day key is a prefix, never a parsed date. */
const PROVIDER_DAY_KEYS = 10;

/**
 * Provider ids as display names, not translated: they are the vocabulary the
 * invoice and the ledger use, and a name that followed the language switch
 * would stop matching them. An id the map does not know prints as it came.
 */
const PROVIDER_NAMES: Record<string, string> = {
  plusvibe: "PlusVibe",
  deepseek: "DeepSeek",
  lmstudio: "LM Studio",
};

/**
 * Providers whose own API publishes no per-day figure: their line names the
 * measured part and the balance instead of a total they never sent. A provider
 * missing from this set that merely failed to send a figure today keeps the
 * three-part line with "not measured" in it - a line that claimed it publishes
 * nothing would be a false statement about a provider that does.
 */
const NO_DAILY_FIGURE = ["deepseek"];

/** The `YYYY-MM-DD` of a Date or an ISO stamp; a missing clock means right now. */
function utcDayKey(now: unknown): string {
  if (now instanceof Date) return now.toISOString().slice(0, PROVIDER_DAY_KEYS);
  return String(now || new Date().toISOString()).slice(0, PROVIDER_DAY_KEYS);
}

/**
 * One way to read a figure out of the payload: a number is a number, a string
 * that parses is a number, and anything else - `null`, `""`, a word - is
 * unknown, never 0.
 */
function figure(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/**
 * A ruble figure with its sign, or the words that say it was not measured:
 * `null` must never print as `0 ₽`. The symbol travels inside the value rather
 * than in the sentence, so a missing figure leaves no stray sign behind it.
 */
function rubles(value: unknown): string {
  const number = figure(value);
  return number === null ? t("spend.notMeasured") : `${moneyCell(number)} ${RUB_SYMBOL}`;
}

/** The display name for a provider id; an empty id reads as the dash. */
export function providerName(id: unknown): string {
  const key = String(id === null || id === undefined ? "" : id).trim();
  if (!key) return DASH;
  return PROVIDER_NAMES[key.toLowerCase()] || key;
}

/**
 * A balance is printed in the currency the account is kept in, and in the other
 * one only when the first is missing: a ruble float is not a dollar balance.
 */
function balanceText(entry: ProviderEntry | null | undefined): string {
  const currency = String((entry && entry.currency) || "").trim().toUpperCase();
  const rub = figure(entry && entry.balanceRub);
  const usd = figure(entry && entry.balanceUsd);
  const order: [number | null, string][] =
    currency === "USD"
      ? [
          [usd, USD_SYMBOL],
          [rub, RUB_SYMBOL],
        ]
      : [
          [rub, RUB_SYMBOL],
          [usd, USD_SYMBOL],
        ];
  for (const [value, symbol] of order) {
    if (value !== null) return `${num(value, 2)} ${symbol}`;
  }
  return t("spend.notMeasured");
}

/**
 * A provider that publishes its daily figure gets the three-part line; one that
 * does not (DeepSeek) says so and shows the measured part and its balance
 * instead of a total it never sent.
 */
function providerEntryLine(entry: ProviderEntry): string {
  const id = String((entry && entry.id) || "").trim().toLowerCase();
  const name = providerName(entry && entry.id);
  const measured = rubles(entry && entry.measuredTodayRub);
  if (figure(entry && entry.providerTodayRub) === null && NO_DAILY_FIGURE.includes(id)) {
    return t("spend.provNoFigure", { name, measured, balance: balanceText(entry) });
  }
  return t("spend.prov", {
    name,
    total: rubles(entry && entry.providerTodayRub),
    measured,
    gap: rubles(entry && entry.gapRub),
  });
}

/**
 * The total's provider figure covers only the providers that published one,
 * while the attributed sum covers all of them - so the attributed figure can
 * exceed it, and a reader who is not told why reads that as a broken total.
 * The count of providers without a figure is what explains the gap; when every
 * provider has one there is nothing to explain and the line keeps its plain
 * form.
 */
function providerTotalLine(spend: ProviderSpend, list: ProviderEntry[]): string {
  const missing = Array.isArray(list)
    ? list.filter((entry) => figure(entry && entry.providerTodayRub) === null).length
    : 0;
  const total = rubles(spend.totalProviderTodayRub);
  return t("spend.total", {
    total: missing ? `${total} ${t("spend.totalNoFigure", { n: missing })}` : total,
    measured: rubles(spend.totalMeasuredTodayRub),
    gap: rubles(spend.totalGapRub),
  });
}

/**
 * `now` is the snapshot clock (`summary.generatedAt`), not the browser's: the
 * server decided today from its own UTC clock, and a page must not disagree
 * with the payload it was handed about what "today" means.
 *
 * Kept for a payload without `spend.providers`: it renders the figures through
 * the same `rubles` rule as the list, so an unmeasured side reads "not measured"
 * here too instead of a bare dash.
 */
export function providerLineView(
  spend: ProviderSpend | null | undefined,
  now: unknown,
): ProviderView {
  const today = utcDayKey(now);
  const provider = spend && spend.provider;
  // Same coercion as `moneyCell`: the server sends a number, but a string total
  // is a number too, and the file has one way to read a figure.
  const raw = provider ? provider.spendTodayRub : null;
  const total = raw === null || raw === undefined || raw === "" ? NaN : Number(raw);
  const stamped = provider && String(provider.at || "").slice(0, PROVIDER_DAY_KEYS);
  const view: ProviderView = {
    text: t("spend.providerUnknown"),
    title: t("spend.providerWhy"),
  };
  if (!Number.isFinite(total) || stamped !== today) return view;
  view.text = t("spend.provider", {
    total: rubles(total),
    measured: rubles(spend && spend.measuredTodayRub),
    gap: rubles(spend && spend.unattributedTodayRub),
  });
  return view;
}

/**
 * The sessions OpenCode stored without a `cost`, priced by the rate the server
 * blended from the priced dispatches of the same model. It is an estimate by
 * construction - one priced row cannot separate input, output and cache tokens -
 * so it keeps its own line and never enters a measured total.
 *
 * The `≈` lives in the sentence, not in the figure: a reader must not be able to
 * lift the number out of the line and take it for a measured one.
 *
 * A block that prices nothing - absent, `null`, or a real 0 - renders no line at
 * all. `0 ₽` would claim the unpriced work is worth nothing, and an empty line
 * is noise; the session count is required for the same reason, because the
 * sentence states how many sessions the figure covers and inventing that number
 * is exactly what this block exists to avoid.
 */
function estimateView(spend: ProviderSpend): EstimateView | null {
  const rub = figure(spend && spend.estimatedRub);
  const models: EstimationRow[] = Array.isArray(spend && spend.estimatedByModel)
    ? (spend.estimatedByModel as unknown[]).filter(
        (entry): entry is EstimationRow => !!entry && typeof entry === "object",
      )
    : [];
  const stated = figure(spend && spend.estimatedSessions);
  // A payload without the count still carries it per model, and those are the
  // same sessions cut by model rather than a second measurement.
  const sessions =
    stated === null
      ? models.reduce((sum, entry) => sum + (figure(entry.sessions) || 0), 0)
      : stated;
  if (rub === null || rub <= 0 || sessions < 1) return null;
  const tooltip = models.map((entry) =>
    t("spend.estimateModel", {
      model:
        String(entry.model === null || entry.model === undefined ? "" : entry.model).trim() || DASH,
      rub: moneyCell(figure(entry.rub)),
      tokens: exactNum(figure(entry.tokens)),
      sessions: int(figure(entry.sessions)),
    }),
  );
  // The sentence that keeps the block out of every measured total, so a reader
  // hovering the breakdown cannot mistake the sum for the day's bill.
  tooltip.push(t("spend.estimateWhy"));
  return {
    line: t("spend.estimate", { rub: moneyCell(rub), n: int(sessions) }),
    tooltip,
  };
}

/**
 * The whole caption block: one line per provider in the list's order, then the
 * total under them, then the estimate when the server priced unpriced sessions.
 * Three payload shapes are honest and all are read:
 * - no list at all (a server older than this block) keeps the single line it
 *   can fill, so a stale server never blanks the caption;
 * - an empty list is the server saying it has no provider for today (an account
 *   line from another day), which is the same empty state the single line had;
 * - a list renders its entries and always a total: a total the payload did not
 *   carry prints "not measured" per its own figures instead of disappearing,
 *   because a missing line reads as "no providers" and that would be a lie.
 */
export function providerBlockView(
  spend: ProviderSpend | null | undefined,
  now: unknown,
): ProviderBlock {
  const view: ProviderBlock = { lines: [], title: t("spend.providerWhy") };
  if (!spend) return view;
  const list: ProviderEntry[] | null = Array.isArray(spend.providers)
    ? (spend.providers as unknown[]).filter(
        (entry): entry is ProviderEntry => !!entry && typeof entry === "object",
      )
    : null;
  if (!list) {
    view.lines = [providerLineView(spend, now).text];
  } else if (!list.length) {
    view.lines = [t("spend.providerUnknown")];
  } else {
    view.lines = list.map(providerEntryLine);
    view.lines.push(providerTotalLine(spend, list));
  }
  // The caption is one <p> with one title, so the estimate's breakdown joins the
  // provider explanation instead of needing a second element: a native tooltip
  // breaks on the newline, and the provider lines stay explained.
  const estimate = estimateView(spend);
  if (estimate) {
    view.lines.push(estimate.line);
    view.title = [view.title].concat(estimate.tooltip).join("\n");
  }
  return view;
}

/** The one line `providerLineView` fills, plus its explanation. */
export interface ProviderView {
  text: string;
  title: string;
}

/** The caption's lines and the tooltip that explains them. */
export interface ProviderBlock {
  lines: string[];
  title: string;
}

/** One provider account's figures, as the backend sends them. */
export interface ProviderEntry {
  id?: unknown;
  currency?: unknown;
  providerTodayRub?: unknown;
  measuredTodayRub?: unknown;
  gapRub?: unknown;
  balanceRub?: unknown;
  balanceUsd?: unknown;
  requestsToday?: unknown;
}

/** The single PlusVibe account line a server older than the list still sends. */
export interface ProviderAccountLine {
  at?: unknown;
  spendTodayRub?: unknown;
  spendMonthRub?: unknown;
  requestsToday?: unknown;
  balanceRub?: unknown;
  currency?: unknown;
  source?: unknown;
}

/** One model's share of the unpriced-session estimate. */
export interface EstimationRow {
  model?: unknown;
  rate?: unknown;
  rows?: unknown;
  tokens?: unknown;
  rub?: unknown;
  sessions?: unknown;
  confidence?: unknown;
}

/** The `summary.spend` block, every field optional on a wire payload. */
export interface ProviderSpend {
  providers?: unknown;
  provider?: ProviderAccountLine | null;
  totalProviderTodayRub?: unknown;
  totalMeasuredTodayRub?: unknown;
  totalGapRub?: unknown;
  measuredTodayRub?: unknown;
  unattributedTodayRub?: unknown;
  estimatedRub?: unknown;
  estimatedSessions?: unknown;
  estimatedConfidence?: unknown;
  estimatedReason?: unknown;
  estimatedByModel?: unknown;
}

/** The estimate's own line and its per-model breakdown. */
export interface EstimateView {
  line: string;
  tooltip: string[];
}
