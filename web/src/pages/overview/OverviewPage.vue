<!--
  The "Обзор" page, rebuilt to `redesign-overview`: the conclusion
  first, then the facts it is drawn from, then the charts.

  Six sections, in this order and no other (design.md "Порядок
  секций и пролёты"):

    1. `.overview__summary`  - the money hero (5 columns) beside the verdict (7);
    2. `.overview__kpi-row`  - four process cards, no money among them;
    3. `.overview__meta`     - the window, the specs line and the one money
                               rate that is not the hero, as links rather than
                               figures;
    4. the efficiency panel  - the first chart, deliberately below the verdict;
    5. spend + activity;
    6. merged-vs-fix + violations.

  Three rules decide most of the markup:

  * **One figure per screen.** `summary.workP90.value`, `fixShare.value` and
    `violations.total` are printed by their own card and by nothing else; the
    verdict names the checks that failed, never their numbers (R5.2). A limit
    may repeat - a limit is not a measurement.
  * **The hero states one number.** The confirmed part, its two named parts in
    the open, one coverage caption and one details disclosure; no prose, no
    upper bound that merely restates the figure, no Kiro estimate in the body
    (R4.1-R4.3, D-8). The parts are not caveats: the counters are month to date
    and reset on the 1st while the session-priced row does not, and a reader who
    is told only the total reads that reset as lost money.
  * **Severity is a word in a chip.** The six `data-status` values from the
    foundation; no coloured edge on a card, no second legend (W-10).

  Every read still goes through the store's blocks and its guards, so a board
  whose blocks are absent or of the wrong type renders dashes and empty states
  instead of throwing.
-->
<template>
  <div class="overview">
    <!-- 1. The conclusion, and the one money figure it rests on. -->
    <div class="overview__summary">
      <section class="panel money-hero" :data-status="heroStatus" data-hero>
        <p class="money-hero__caption">{{ t("money.heroLabel") }}</p>
        <div class="money-hero__figure mono">
          <span class="money-hero__number">{{ heroValue }}</span><span
            v-if="heroMeasured"
            class="unit"
          >{{ t("unit.rub") }}</span>
        </div>
        <!-- The reconciliation line (`data-hero-recon`, pinned by the spec's
             task 2 and by R4.1): what the figure is made of, on **one** line -
             the counters' sum, whose counters it sums, the day they restart,
             and then the part priced from recorded sessions. In the open,
             never behind the disclosure: a total whose parts are not named is
             a number the reader cannot check. It is the first of the at most
             two lines under the figure (R4.1); the coverage sentence below is
             the second, and there is no third. -->
        <p v-if="heroPartsLine !== null" class="money-hero__part" data-hero-recon>
          {{ heroPartsLine }}
        </p>
        <p v-if="heroCohout !== null" class="money-hero__cohout" :title="heroCohoutTitle">
          {{ heroCohout }}
        </p>
        <p v-else-if="heroMissing !== null" class="money-hero__cohout is-missing">
          {{ heroMissing }}
        </p>
        <BlockError v-if="heroFailure !== null" :code="heroFailure">
          {{ t("overview.blockError", { code: heroFailure }) }}
        </BlockError>
        <button
          v-if="heroDetails.length > 0"
          type="button"
          class="btn money-hero__detail"
          :aria-expanded="heroOpen"
          aria-controls="overview-hero-detail"
          @click="heroOpen = !heroOpen"
        >
          {{ t("money.detailSummary") }}
        </button>
        <div v-if="heroOpen && heroDetails.length > 0" id="overview-hero-detail" class="money-hero__more">
          <p v-for="(detail, index) in heroDetails" :key="index">{{ detail }}</p>
        </div>
      </section>

      <section class="panel verdict" data-verdict>
        <header class="panel__head">
          <h2 class="panel__title">{{ t("overview.verdict") }}</h2>
          <Chip :status="verdict.worst" />
        </header>
        <p class="verdict__detail" data-verdict-detail>{{ verdict.detail }}</p>
        <p class="verdict__limits" data-verdict-limits :title="verdict.limitsSource">
          {{ verdict.limitsNote }}
        </p>
        <BlockError v-if="verdictFailure !== null" :code="verdictFailure">
          {{ t("overview.blockError", { code: verdictFailure }) }}
        </BlockError>
      </section>
    </div>

    <!-- 2. The four process counters. A zero here is a real count. -->
    <div class="overview__kpi-row">
      <section
        v-for="card in cards"
        :key="card.name"
        class="panel kpi-card"
        :data-status="card.status"
        :data-kpi="card.name"
      >
        <header class="kpi-card__head">
          <span class="kpi-card__label" :title="card.title">{{ card.label }}</span>
          <Chip v-if="card.statusLabel !== null" :status="card.status">{{ card.statusLabel }}</Chip>
        </header>
        <div class="kpi-card__value mono" :title="card.valueTitle">
          <span class="kpi-card__number">{{ card.value }}</span><span
            v-if="card.unit !== null && card.measured"
            class="unit"
          >{{ card.unit }}</span>
        </div>
        <p class="kpi-card__sub">{{ card.sub }}</p>
        <BlockError v-if="card.failure !== null" :code="card.failure">
          {{ t("overview.blockError", { code: card.failure }) }}
        </BlockError>
      </section>
    </div>

    <!-- 3. What the numbers above cover, and the two pointers off the page. -->
    <p class="overview__meta">
      <span class="overview__meta-item" data-period>{{ periodText }}</span>
      <span v-if="specsLine !== null" class="overview__meta-item" data-specs>
        <span :class="{ 'is-stale': specsStale }">{{ specsLine }}</span>
        <a class="overview__meta-link" href="#/projects">{{ t("overview.specsLink") }}</a>
      </span>
      <span class="overview__meta-item" data-per-merge :title="perMergeTitle">
        <span>{{ perMergeText }}</span>
        <span v-if="perMergeSub !== null" class="overview__meta-sub">{{ perMergeSub }}</span>
        <a class="overview__meta-link" href="#/money">{{ t("overview.perMergeLink") }}</a>
      </span>
      <span v-if="metaFailure !== null" class="overview__meta-failure">
        <BlockError :code="metaFailure">{{ t("overview.blockError", { code: metaFailure }) }}</BlockError>
      </span>
    </p>

    <!-- 4. The first chart: below the verdict, by design (R5.1). -->
    <div class="overview__chart" data-overview-panel="efficiency">
      <EfficiencyTrend />
      <EmptyState v-if="panelFailures.efficiency" kind="unavailable" for="overview.trend">
        <template #body>{{ t("chart.unavailable") }}</template>
      </EmptyState>
    </div>

    <!-- 5. Spend, then the year. Both take the full twelve columns: a year is
         fifty-three week columns, and a five-column slot squeezed them to 7 px,
         which read as a strip rather than a calendar. -->
    <div class="overview__split">
      <div class="overview__chart" data-overview-panel="spend">
        <SpendChart />
        <EmptyState v-if="panelFailures.spend" kind="unavailable" for="overview.trend">
          <template #body>{{ t("chart.unavailable") }}</template>
        </EmptyState>
      </div>
      <div class="overview__chart" data-overview-panel="activity">
        <ActivityHeatmap />
        <EmptyState v-if="panelFailures.activity" kind="unavailable" for="overview.activity">
          <template #body>{{ t("chart.unavailable") }}</template>
        </EmptyState>
      </div>
    </div>

    <!-- 6. Quality: merged against rework, and the rules broken. -->
    <div class="overview__pair">
      <div class="overview__chart" data-overview-panel="merged-fix">
        <MergedFixChart />
        <EmptyState v-if="panelFailures.mergedFix" kind="unavailable" for="overview.trend">
          <template #body>{{ t("chart.unavailable") }}</template>
        </EmptyState>
      </div>
      <div class="overview__chart" data-overview-panel="violations">
        <ViolationsChart />
        <EmptyState v-if="panelFailures.violations" kind="unavailable" for="overview.violations">
          <template #body>{{ t("chart.unavailable") }}</template>
        </EmptyState>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

import { useAppState } from "@/entities/app-state";
import { finiteRub, specBudgetView } from "@/entities/money";
import { DASH, dayRange, int, money, moneyCell, num } from "@/shared/lib";
import { t } from "@/shared/i18n";
import { BlockError, EmptyState } from "@/shared/ui/empty";
import { Chip, type StatusKey } from "@/shared/ui/status";
import {
  ActivityHeatmap,
  EfficiencyTrend,
  MergedFixChart,
  SpendChart,
  ViolationsChart,
} from "@/widgets/overview-charts";

/**
 * The sample size below which a `yellow` is not "near the limit" but "we have
 * not seen enough to say" - the client's copy of `MIN_SAMPLE`
 * (`harness/domain/limits.py:14`). The server assigns `yellow` for two
 * different reasons (`limits.py:17-27`: `sample < min_sample` *and*
 * `value >= 0.8 * limit`), and only the figure's own `n` tells them apart.
 */
const MIN_SAMPLE = 5;

/** The pricing file the hero names when the block is missing (legacy hint). */
const PRICING_FILE_HINT = "%USERPROFILE%\\.config\\opencode\\state\\harness-credits-pricing.json";
const PRICING_INVALID_PREFIX = "credits-pricing-invalid:";

const store = useAppState();

/** The `summary` block as a record, or null when the board is not in yet. */
function summaryOf(): Record<string, unknown> | null {
  const summary = store.data?.["summary"];
  return summary !== null && typeof summary === "object" ? (summary as Record<string, unknown>) : null;
}

/** A record out of an unknown block, or null. */
function blockOf(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

/** A finite number through the store's own reader, or null. */
function figure(value: unknown): number | null {
  const n = store.asNumber(value);
  return n === null || !Number.isFinite(n) ? null : n;
}

const summary = computed(summaryOf);
/** The hero block's warnings, which may name a broken pricing file. */
const moneyWarnings = computed<string[]>(() => store.warnings(["overview.money"]));

/**
 * A `summary` path only when the block whose `carries` names it has arrived.
 * Every figure on this page comes from exactly one block - the registry's own
 * table - so a block that has not delivered leaves its paths `null` and the
 * card, the hero or the verdict prints the dash the empty state always printed
 * (`DASH`), never a sibling block's number standing in for a figure the golden
 * payload does not carry.
 */
function carriedBy(blockId: string, path: string): Record<string, unknown> | null {
  return store.has([blockId]) ? blockOf(summary.value?.[path]) : null;
}

const counts = computed(() => carriedBy("overview.kpi", "counts"));
const work = computed(() => carriedBy("overview.kpi", "workP90"));
const fix = computed(() => carriedBy("overview.kpi", "fixShare"));
const violations = computed(() => carriedBy("overview.violations", "violations"));
const moneyBlock = computed(() => carriedBy("overview.money", "money"));
const cost = computed(() => carriedBy("overview.money", "cost"));
const overhead = computed(() => carriedBy("overview.money", "overhead"));
const credits = computed(() => carriedBy("overview.money", "credits"));
const window = computed(() => carriedBy("overview.kpi", "window"));
const specsOnDisk = computed(() => carriedBy("overview.specs", "specsOnDisk"));
/** `summary.specBudget`, the full price of the specs; unknown until `budget.summary` arrives. */
const specBudget = computed(() => specBudgetView(carriedBy("budget.summary", "specBudget")));
/** `sources` is carried whole by `meta.shell`, which the shell always subscribes. */
const sources = computed(() => (store.has(["meta.shell"]) ? blockOf(store.data?.["sources"]) : null));

/** The error code of a block that failed, for `BlockError`; `null` when it is fine. */
function failureOf(blockId: string): string | null {
  return store.blockError(blockId)?.code ?? null;
}

/** The kind's display name: the catalogue's `kind.<kind>`, the raw id as fallback. */
function kindLabel(kind: string): string {
  const named = t(`kind.${kind}`);
  return named === `kind.${kind}` ? kind : named;
}

/* ------------------------------------------------------------------ *
 * The hero: the part the providers' own counters confirm.
 * ------------------------------------------------------------------ */

/** `{field}` out of a `credits-pricing-invalid:<field>` warning, or null. */
function pricingInvalidWarning(warnings: unknown): { field: string | null } | null {
  const list = Array.isArray(warnings) ? warnings : [];
  const hit = list.find(
    (item) => typeof item === "string" && item.startsWith(PRICING_INVALID_PREFIX),
  );
  if (hit === undefined) return null;
  const field = hit.slice(PRICING_INVALID_PREFIX.length).trim();
  return { field: field === "" ? null : field };
}

/** "no rate for the date: 12 row(s)" per reason, from valuation.unpriced. */
function unpricedReasonList(valuation: Record<string, unknown>): string[] {
  const rows = Array.isArray(valuation["unpriced"]) ? valuation["unpriced"] : [];
  const counts = new Map<string, number>();
  for (const entry of rows) {
    const reason = blockOf(entry)?.["unpricedReason"];
    const code = typeof reason === "string" && reason !== "" ? reason : "unknown";
    counts.set(code, (counts.get(code) ?? 0) + 1);
  }
  return [...counts.entries()].map(([code, n]) =>
    t("money.heroReason", { reason: unpricedReasonLabel(code), n }),
  );
}

/** The reason's own word; a code the catalogue does not know prints as it came. */
function unpricedReasonLabel(code: string): string {
  const named = t(`money.reason.${code}`);
  return named === `money.reason.${code}` ? code : named;
}

interface ValuationView {
  line: string | null;
  kind: "estimate" | "problem" | null;
  details: string[];
  title?: string;
}

/**
 * The Kiro credits valuation as the hero shows it, ported from the legacy
 * `valuationView`: an invalid price file is a problem line, a missing one is
 * an empty state that still names the file, and an estimate is always marked
 * as one - never added into the confirmed headline.
 */
function valuationView(creditsBlock: Record<string, unknown> | null, warnings: unknown): ValuationView {
  const pricingPath =
    typeof sources.value?.["pricing"] === "string" && sources.value["pricing"] !== ""
      ? sources.value["pricing"]
      : PRICING_FILE_HINT;
  const status = typeof creditsBlock?.["valuationStatus"] === "string" ? creditsBlock["valuationStatus"] : "missing";
  const valuation = blockOf(creditsBlock?.["valuation"]);
  const view: ValuationView = { line: null, kind: null, details: [] };

  if (status === "invalid") {
    const problem = pricingInvalidWarning(warnings);
    view.kind = "problem";
    view.line =
      problem?.field
        ? t("money.valuationInvalid", { path: pricingPath, field: problem.field })
        : t("money.valuationInvalidNoField", { path: pricingPath });
    return view;
  }
  if (status !== "ok") {
    view.kind = "estimate";
    view.line = t("money.valuationMissing", { path: pricingPath });
    return view;
  }
  if (valuation === null) return view;
  const creditsTotal = figure(valuation["credits"]);
  if (creditsTotal === null || !(creditsTotal > 0)) return view;

  view.kind = "estimate";
  view.details.push(t("money.valuationScope"));
  const scope = t("money.valuationScopeShort");
  const reasons = unpricedReasonList(valuation);

  const estimatedRub = figure(valuation["estimatedRub"]);
  if (estimatedRub === null) {
    view.line =
      t("money.heroEstimateNone", {
        credits: num(creditsTotal, 1),
        rows: int(valuation["rows"]),
      }) +
      ` \u00b7 ${scope}` +
      (reasons.length > 0 ? ` \u00b7 ${reasons.join(", ")}` : "");
    return view;
  }

  view.line =
    t("money.heroEstimate", {
      value: money(estimatedRub),
      estimated: num(valuation["estimatedCredits"], 0),
      credits: num(creditsTotal, 1),
      estRows: int(valuation["estimatedRows"]),
      rows: int(valuation["rows"]),
    }) + ` \u00b7 ${scope}`;
  // Rates are shown only when the server sent them; nothing is reconstructed.
  const tooltip: string[] = [];
  for (const raw of Array.isArray(valuation["rateRefs"]) ? valuation["rateRefs"] : []) {
    const ref = blockOf(raw);
    if (ref === null) continue;
    const usd = figure(ref["usdPerCredit"]);
    const rub = figure(ref["rubPerUsd"]);
    const tierDate = ref["tierValidFrom"];
    const fxDate = ref["fxValidFrom"];
    if (usd === null || rub === null || typeof tierDate !== "string" || typeof fxDate !== "string") continue;
    view.details.push(
      t("money.detailRate", {
        usd: String(usd),
        tierDate,
        fx: String(rub),
        fxDate,
        credits: num(ref["credits"], 0),
        rub: money(ref["rub"]),
      }),
    );
    tooltip.push(
      `${String(ref["rateRef"] ?? "")} \u00b7 ${t("money.tipRate", {
        usd: String(usd),
        tierDate,
        fx: String(rub),
        fxDate,
      })}`,
    );
  }
  if (tooltip.length > 0) view.title = tooltip.join(" | ");
  const unpricedCredits = figure(valuation["unpricedCredits"]);
  if (unpricedCredits !== null && unpricedCredits > 0) {
    view.details.push(
      t("money.detailUnpriced", {
        credits: num(unpricedCredits, 0),
        n: Array.isArray(valuation["unpriced"]) ? valuation["unpriced"].length : 0,
      }) + (reasons.length > 0 ? ` \u00b7 ${reasons.join(", ")}` : ""),
    );
  }
  return view;
}

/** The hero's figure: the part the providers' own counters confirm, or the dash. */
const heroRub = computed<number | null>(() =>
  moneyBlock.value === null ? null : finiteRub(moneyBlock.value["confirmedRub"]),
);

/**
 * The figure as the hero prints it. R4.1: one number, and a dash when there is
 * no measured figure - a zero would be a claim nobody made.
 */
const heroValue = computed(() => (heroRub.value === null ? DASH : moneyCell(heroRub.value)));

/** Whether the figure is a real one, so the unit is only printed beside a number. */
const heroMeasured = computed(() => heroRub.value !== null);

/** The hero's own severity: a measured figure is `neutral`, an absent one `unknown`. */
const heroStatus = computed<StatusKey>(() => (heroMeasured.value ? "neutral" : "unknown"));

/** A block that answered with an error frame still owns the code the line prints. */
const heroFailure = computed(() => failureOf("overview.money"));

/* ------------------------------------------------------------------ *
 * What the figure is made of, and what restarts on the 1st.
 *
 * The figure is `confirmedRub`: every `measured` row of `summary.money.rows[]`
 * (`harness/views/money.py:344-346`). Two kinds of row make it up, and they do
 * not share a window:
 *
 *   * a row carrying its provider's own counter - PlusVibe's `spendMonthRub`
 *     and RouterAI's `usageMonthly` (`harness/views/money.py:37`) - which is
 *     month to date and restarts on the 1st;
 *   * a row carrying no counter, priced from recorded sessions (DeepSeek
 *     publishes a balance, `harness/views/money.py:313-323`), which is
 *     cumulative and does not restart.
 *
 * Named by one label, the two read as one window: the reader added PlusVibe and
 * RouterAI, met a 254,38 ₽ gap the page never explained, and read the reset of
 * the counters as 13k of money lost. So both parts are printed, with the
 * counters' own sum, and the reset is stated on the counters alone.
 *
 * The reading is the payload's, never a list of provider names written here:
 * a row is a counter when it carries one (`row.counter`), and both lists come
 * from `summary.money.rows[]` - no second block, no second request. A payload
 * whose rows do not add up to its own `confirmedRub` prints neither line: the
 * card never claims an addition it cannot show.
 *
 * **No all-time figure beside it.** The payload does hold an all-time number,
 * `summary.cost.totalRub`, but it answers a different question: it is the
 * ledger's task bill, it leaves out every ruble spent outside a task (the two
 * cannot be compared - on the golden board the hero is 862,48 ₽ and that ledger
 * figure is null), and the page already names it "задачи". Two different
 * subjects printed as two figures of one size is exactly the ambiguity this
 * change removes, so the composition is stated in words instead of being
 * answered with another number.
 * ------------------------------------------------------------------ */

/** `summary.money.rows[]` as records; `[]` until the block arrives. */
const moneyRows = computed<Record<string, unknown>[]>(() => {
  const rows = moneyBlock.value?.["rows"];
  if (!Array.isArray(rows)) return [];
  return rows.map(blockOf).filter((row): row is Record<string, unknown> => row !== null);
});

/**
 * `summary.money.rows[]` cut by what its figure is: rows whose own counter the
 * provider publishes, and rows priced from recorded sessions instead. Only a
 * `measured` row is part of `confirmedRub`, so only those can be named as part
 * of the figure above. A counter is read as a figure, not as "the key is not
 * null": a row that never sent the field has no counter, and naming it as one
 * would promise a reset that will not come.
 */
function measuredRows(rows: Record<string, unknown>[], withCounter: boolean): Record<string, unknown>[] {
  return rows.filter((row) => row["kind"] === "measured" && (figure(row["counter"]) !== null) === withCounter);
}

/** A provider id as its display name; an id the catalogue does not know prints as it came. */
function providerLabel(id: string): string {
  const named = t(`overview.provider.${id}`);
  return named === `overview.provider.${id}` ? id : named;
}

/** One provider's share of the figure, as the surface prints it. */
interface HeroPart {
  name: string;
  rub: number;
}

/**
 * Row providers as named amounts, each once, in the order the rows came. A row
 * whose `amountRub` is absent names no figure, so it is dropped: the surface
 * prints the parts it can add up, never a name with nothing beside it.
 */
function heroPartsOf(rows: Record<string, unknown>[]): HeroPart[] {
  const parts: HeroPart[] = [];
  for (const row of rows) {
    const rub = finiteRub(row["amountRub"]);
    const id = typeof row["provider"] === "string" ? row["provider"].trim() : "";
    if (rub === null || id === "") continue;
    const name = providerLabel(id);
    if (parts.some((part) => part.name === name)) continue;
    parts.push({ name, rub });
  }
  return parts;
}

/** The parts' own total, in rubles as the payload sent them. */
function partsTotal(parts: HeroPart[]): number {
  return parts.reduce((sum, part) => sum + part.rub, 0);
}

/** The providers whose own counter makes up their row: monthly, and they reset. */
const counterParts = computed<HeroPart[]>(() => heroPartsOf(measuredRows(moneyRows.value, true)));

/** The providers priced from recorded sessions: cumulative, not a monthly counter. */
const sessionParts = computed<HeroPart[]>(() => heroPartsOf(measuredRows(moneyRows.value, false)));

/**
 * Whether the named parts add up to the figure above. `confirmedRub` *is* the
 * sum of the `measured` rows, so this holds by construction for a well-formed
 * payload; it is checked because the two lines below claim an addition, and a
 * payload whose rows disagree with its own total must not be printed as one.
 */
const heroPartsReconcile = computed<boolean>(() => {
  const parts = [...counterParts.value, ...sessionParts.value];
  if (heroRub.value === null || parts.length === 0) return false;
  return Math.abs(partsTotal(parts) - heroRub.value) < 0.005;
});

/** "2026-12-01" -> "01.12.2026": the day in the shape `dayRange` prints a full date. */
function dayLabel(iso: string): string {
  const [year, month, day] = iso.split("-");
  return `${day}.${month}.${year}`;
}

/**
 * The day the counters restart, read from the payload's own clock
 * (`generatedAt`, the stamp `SpendChart` reads as "today") and never from the
 * browser's: a client in another month would name a reset that already passed.
 * `null` when the snapshot carries no readable stamp - the line then states the
 * day of the month and invents no date.
 */
const nextReset = computed<string | null>(() => {
  const stamp = store.data?.["generatedAt"];
  const match = typeof stamp === "string" ? /^(\d{4})-(\d{2})/.exec(stamp) : null;
  if (match === null) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  if (!year || !month || month > 12) return null;
  const next = month === 12 ? { year: year + 1, month: 1 } : { year, month: month + 1 };
  return dayLabel(`${next.year}-${String(next.month).padStart(2, "0")}-01`);
});

/**
 * The hero's line limit under the figure (R4.1): each of the at most two lines
 * is 80 characters or shorter. Measured on the strings the card renders, so a
 * live board cannot pass a line the golden fixture never shows.
 */
const HERO_LINE_MAX = 80;

/** How many provider names one clause lists before it counts the rest. */
const HERO_NAMES_MAX = 2;

/**
 * The providers behind one sum as one addend: `PlusVibe+RouterAI`, capped at
 * `max` names so the clause cannot grow with the number of providers - the rest
 * are counted (`и ещё 2`), never listed.
 */
function heroNames(parts: HeroPart[], max: number): string | null {
  if (max <= 0) return null;
  const names = parts.slice(0, max).map((part) => part.name);
  const rest = parts.length - names.length;
  const joined = names.join("+");
  return rest > 0 ? `${joined} ${t("overview.heroMoreNames", { n: int(rest) })}` : joined;
}

/** The counters' clause: the sum, the providers whose own counter it sums, the reset. */
function heroCountersClause(parts: HeroPart[], max: number, date: string | null): string {
  const sum = money(partsTotal(parts));
  const names = heroNames(parts, max);
  const head = names === null ? t("overview.heroCounterBare", { sum }) : t("overview.heroCounterPart", { sum, names });
  const reset = date === null ? t("overview.heroResetDay") : t("overview.heroResetDate", { date });
  return `${head}, ${reset}`;
}

/**
 * Both parts joined on one line, or `null` when no part can be named. `max` is
 * the name cap, `date` the reset the counters' clause states (`null` when the
 * snapshot carries no readable clock).
 */
function heroPartsLineOf(max: number, date: string | null): string | null {
  const segments: string[] = [];
  if (counterParts.value.length > 0) segments.push(heroCountersClause(counterParts.value, max, date));
  if (sessionParts.value.length > 0) {
    const sum = money(partsTotal(sessionParts.value));
    segments.push(
      segments.length === 0 ? t("overview.heroSessionsAlone", { sum }) : t("overview.heroSessionsPart", { sum }),
    );
  }
  return segments.length === 0 ? null : segments.join(" \u00b7 ");
}

/**
 * The figure's parts, in the open, on **one** line: whose counter the counter
 * part sums with that sum and the day it next restarts, then the part priced
 * from recorded sessions. This is the reconciliation line the spec pins under
 * the figure (`data-hero-recon`, task 2): the two amounts it prints add up to
 * the figure above, so the reader checks the total without leaving the card.
 *
 * The figure above is `confirmedRub` - every `measured` row - and a row priced
 * from recorded sessions is inside it (DeepSeek publishes a balance and no
 * monthly counter, `harness/views/money.py:313-323`). A caption that said
 * "provider counters, month to date" over the whole total therefore named one
 * of its two parts: the reader added PlusVibe and RouterAI, met a 254,38 ₽ gap
 * nothing explained, and read the 1st-of-month reset as money lost. Both parts
 * are now printed, so the total is checkable on the surface.
 *
 * One line and not two, because R4.1 allows at most two lines under the figure
 * and the coverage sentence (`money.heroTasks`, R4.6) is the second. The reset
 * is attached to the counters' clause, so it cannot be read as applying to the
 * session-priced part, which never restarts.
 *
 * `null` beside a dash (an explanation of a number that is not there is noise),
 * and when the rows do not add up to the figure - the card never claims an
 * addition it cannot show.
 *
 * The line is **bounded by construction**, not by hope: the names are capped
 * (`HERO_NAMES_MAX`, then one, then none) and the reset date is the last thing
 * dropped, so no number of providers can push it past `HERO_LINE_MAX`. Without
 * the cap, a live board with three counter-less providers (`deepseek`,
 * `lmstudio`, `opencode` - `harness/views/money.py:313-323`) would print a line
 * the golden fixture never shows.
 */
const heroPartsLine = computed<string | null>(() => {
  if (!heroPartsReconcile.value) return null;
  const date = nextReset.value;
  const tiers: Array<{ names: number; date: string | null }> = [
    { names: HERO_NAMES_MAX, date },
    { names: 1, date },
    { names: 0, date },
    { names: 0, date: null },
  ];
  let shortest: string | null = null;
  for (const tier of tiers) {
    const candidate = heroPartsLineOf(tier.names, tier.date);
    if (candidate === null) return null;
    shortest = candidate;
    if (candidate.length <= HERO_LINE_MAX) return candidate;
  }
  return shortest;
});

/** The "How it is counted" (Как считается) disclosure, closed until the visitor asks (D-8, R4.2). */
const heroOpen = ref(false);

/**
 * The hero's one coverage caption (R4.1, R4.4): the task part of the bill and
 * how many of its rows carry a price - the sentence that says what the figure
 * above actually covers. It never repeats the figure itself (R4.3) and never
 * grows the currency caveat, which now lives behind the details button.
 *
 * The part is read from `overhead.taskRub`, the billed side of the same ledger
 * rows: `cost.totalRub` is null whenever any row's price is unknown, and a null
 * there would silence the caption for a board that does have a coverage to
 * report - which is exactly the golden fixture.
 */
const heroCohout = computed<string | null>(() => {
  if (overhead.value === null) return null;
  const taskRub = finiteRub(overhead.value["taskRub"]);
  const priced = figure(overhead.value["taskPricedRows"]);
  const rows = figure(overhead.value["taskRows"]);
  // Nothing to sign: no measured part and no coverage count either.
  if (taskRub === null && (priced === null || rows === null)) return null;
  return t("money.heroTasks", {
    label: t("money.heroPartTasks"),
    value: money(taskRub),
    priced: int(priced),
    rows: int(rows),
  });
});

/** The caption's tooltip: where the row counts come from, not a second sentence. */
const heroCohoutTitle = computed(() => t("money.recordedVsSpend"));

/**
 * The parts the hero cannot name when their block never arrived (R4.1, the
 * empty table): the figure is a dash and the sentence says which parts are
 * missing, instead of a silent em dash.
 */
const heroMissing = computed<string | null>(() => {
  const missing: string[] = [];
  if (cost.value === null) missing.push(t("money.heroPartTasks"));
  if (overhead.value === null) missing.push(t("money.unlinked"));
  if (missing.length === 0) return null;
  return t("money.heroMissing", { parts: missing.join(", ") });
});

/**
 * Everything the body of the card is not allowed to say, gathered behind the
 * explicit "How it is counted" (Как считается): the unlinked part of the bill, the upper bound, the
 * Kiro estimate and the provider rates (D-8, R4.2, R4.3).
 *
 * The legacy reconciliation sentence (`entities/money`'s
 * `reconciliationLine`) is **not** here: it names the whole figure "confirmed
 * by counters", which was true when the counters were the only `measured` rows
 * and is not true now that DeepSeek's session-priced row is inside it. The
 * split it described is printed in the open, with the amounts, as the
 * `data-hero-recon` line above this button, and the sentence would contradict
 * it one click deeper. The shared function belongs to `/money`, where the row
 * table carries the same split.
 */
const heroDetails = computed<string[]>(() => {
  const details: string[] = [];

  const unlinkedRub = overhead.value === null ? null : finiteRub(overhead.value["totalRub"]);
  if (unlinkedRub !== null) {
    const sessions = overhead.value === null ? null : figure(overhead.value["sessions"]);
    details.push(
      t("money.heroOverhead", {
        label: t("money.unlinked"),
        value: money(unlinkedRub),
        sessions: int(sessions),
        share: `${num(overhead.value?.["shareOfBillPct"], 1)}%`,
      }),
    );
  }

  // R4.3: an upper bound equal to the figure only restates it, so it is not
  // printed at all - not in the body, not in the disclosure.
  const upperBoundRub = moneyBlock.value === null ? null : finiteRub(moneyBlock.value["upperBoundRub"]);
  if (upperBoundRub !== null && upperBoundRub !== heroRub.value) {
    details.push(t("money.heroUpper", { value: money(upperBoundRub) }));
  }

  const estimate = valuationView(credits.value, moneyWarnings.value);
  if (estimate.line !== null) details.push(estimate.line);
  details.push(...estimate.details);

  return details;
});

/* ------------------------------------------------------------------ *
 * The KPI cards, the period line, the specs line.
 * ------------------------------------------------------------------ */

interface KpiCard {
  name: string;
  label: string;
  value: string;
  unit: string | null;
  /**
   * Whether `value` is a figure this card actually measured.
   *
   * A card whose block never arrived prints the dash, and a unit glued to a
   * dash reads as a measurement that did not happen ("— мин" claims a time).
   * The unit is therefore drawn only when the value is real - the same rule
   * the hero applies through `heroMeasured`.
   */
  measured: boolean;
  status: StatusKey;
  /** The word beside the figure; `null` for a card that carries no limit. */
  statusLabel: string | null;
  /** The coverage sentence under the figure - where the number applies to. */
  sub: string;
  title: string;
  /** The block that has to arrive for the figure to mean anything. */
  block: string;
  /** The breakdown the figure itself carries as a tooltip. */
  valueTitle?: string;
  /** The block's error code, when it answered with a failure. */
  failure: string | null;
}

/** A part of the spec price: the figure or the dash, with where it came from. */
function budgetPart(rub: number | null, source: string | null): { value: string; source: string } {
  return { value: money(rub), source: source ?? DASH };
}

/** "tasks 4.00 ₽ (ledger) · credits ... · conductor ..." - the three parts of the price. */
function budgetBreakdown(): string {
  const view = specBudget.value;
  const tasks = budgetPart(view.tasksRub, view.tasksSource);
  const credits = budgetPart(view.creditsRub, view.creditsSource);
  const conductor = budgetPart(view.conductorRub, view.conductorSource);
  const parts = t("overview.specBudgetParts", {
    tasks: tasks.value,
    tasksSource: tasks.source,
    credits: credits.value,
    creditsSource: credits.source,
    conductor: conductor.value,
    conductorSource: conductor.source,
  });
  return view.perMergeRub === null ? `${t("overview.perMergeSpecUnknown")}\n${parts}` : parts;
}

/**
 * The one place the page turns a server status into a chip value (R5.3, R5.4).
 *
 * `red`, `green` and `neutral` are what the server said. `yellow` is not: the
 * server raises it both for "near the limit" and for "too few samples to say"
 * (`harness/domain/limits.py:17-27`), so the figure's own `n` decides between
 * them. A `yellow` whose `n` is absent or `null` proves neither reading, and a
 * card that guessed "near the limit" would be claiming a measurement it does
 * not have - it says `unknown` and still prints the number it did measure.
 */
function classify(status: unknown, n: number | null): StatusKey {
  const word = typeof status === "string" && status !== "" ? status : "unknown";
  if (word !== "yellow") {
    return (["red", "green", "neutral"] as const).find((known) => known === word) ?? "unknown";
  }
  if (n === null) return "unknown";
  return n < MIN_SAMPLE ? "sparse" : "yellow";
}

/** The chip's word beside a figure: the figure's own status, nothing else. */
function statusWord(status: StatusKey): string {
  return t(`status.${status}`);
}

/** The four process cards. A zero here is a real count, so it prints as one. */
const cards = computed<KpiCard[]>(() => {
  const rows = figure(counts.value?.["rows"]);
  const merged = figure(counts.value?.["merged"]);
  const active = figure(counts.value?.["active"]);
  const closed = figure(counts.value?.["closed"]);

  const workValue = figure(work.value?.["value"]);
  const workLimit = figure(work.value?.["limit"]);
  const workStatus = classify(work.value?.["status"], figure(work.value?.["n"]));

  const fixValue = figure(fix.value?.["value"]);
  const fixLimit = figure(fix.value?.["limit"]);
  const fixStatus = classify(fix.value?.["status"], figure(fix.value?.["merged"]));

  const violTotal = figure(violations.value?.["total"]);
  // A zero is good news for this card, and says so in its own word: the chip
  // shows `status.none` ("none") rather than a limit's verdict.
  const violStatus: StatusKey =
    violTotal === 0 ? "neutral" : classify(violations.value?.["status"], null);

  return [
    {
      name: "merged",
      block: "overview.kpi",
      label: t("overview.merged"),
      value: int(merged),
      unit: null,
      // A count is measured when the block sent it; a dash is not a zero.
      measured: merged !== null,
      status: "neutral",
      statusLabel: null,
      sub: t("overview.mergedSub", {
        rows: int(rows),
        merged: int(merged),
        active: int(active),
        closed: int(closed),
      }),
      title: t("overview.mergedTitle"),
      failure: failureOf("overview.kpi"),
    },
    {
      name: "work",
      block: "overview.kpi",
      label: t("overview.workP90"),
      value: num(workValue, 1),
      unit: t("unit.min"),
      measured: workValue !== null,
      status: workStatus,
      statusLabel: statusWord(workStatus),
      // R4.4: the coverage is signed at the figure, not in a paragraph below.
      sub: t("overview.workSub", {
        limit: num(workLimit, 0),
        n: int(work.value?.["n"]),
        rows: int(rows),
      }),
      title: t("overview.workTitle"),
      failure: failureOf("overview.kpi"),
    },
    {
      name: "fix",
      block: "overview.kpi",
      label: t("overview.fixShare"),
      value: num(fixValue, 1),
      unit: "%",
      measured: fixValue !== null,
      status: fixStatus,
      statusLabel: statusWord(fixStatus),
      sub: t("overview.fixSub", {
        withFix: int(fix.value?.["withFix"]),
        merged: int(fix.value?.["merged"]),
        limit: num(fixLimit, 0),
      }),
      title: t("overview.fixTitle"),
      failure: failureOf("overview.kpi"),
    },
    {
      name: "violations",
      block: "overview.violations",
      label: t("overview.violations"),
      value: int(violTotal),
      unit: null,
      // A zero here is a real count, so it is measured; a dash is not.
      measured: violTotal !== null,
      status: violStatus,
      statusLabel: violTotal === 0 ? t("status.none") : statusWord(violStatus),
      // The breakdown, heaviest first; a real zero says nothing was recorded.
      sub: violationSub(),
      title: t("overview.violTitle"),
      failure: failureOf("overview.violations"),
    },
  ];
});

/** The kinds the ledger counted, heaviest first: "rule name 2" per kind. */
function violationSub(): string {
  const byKind = Array.isArray(violations.value?.["byKind"])
    ? (violations.value!["byKind"] as unknown[])
    : [];
  const counted = byKind
    .map((entry) => blockOf(entry))
    .filter((entry): entry is Record<string, unknown> => entry !== null)
    .map((entry) => ({
      kind: typeof entry["kind"] === "string" ? entry["kind"] : "",
      count: figure(entry["count"]),
    }))
    .filter((entry) => entry.kind !== "" && entry.count !== null && entry.count > 0)
    .sort((left, right) => (right.count ?? 0) - (left.count ?? 0));
  if (counted.length === 0) return t("viol.none");
  return counted.map((entry) => `${kindLabel(entry.kind)} \u00b7 ${int(entry.count)}`).join(" \u2014 ");
}

/** The window line: what the numbers above cover, not what today did. */
const periodText = computed(() => {
  const from = window.value?.["from"];
  const to = window.value?.["to"];
  if (typeof from !== "string" || from === "" || typeof to !== "string" || to === "") {
    return t("overview.periodEmpty");
  }
  return t("overview.period", {
    range: dayRange(from, to),
    days: int(window.value?.["days"]),
    rows: int(window.value?.["rows"]),
  });
});

/** The specs-on-disk line; hidden when there are none, as the legacy line was. */
const specsLine = computed<string | null>(() => {
  const count = figure(specsOnDisk.value?.["count"]);
  if (count === null || count <= 0) return null;
  const undispatched = figure(specsOnDisk.value?.["undispatched"]) ?? 0;
  const stale = figure(specsOnDisk.value?.["stale"]);
  const staleCount = stale === null ? 0 : stale;
  if (staleCount > 0) {
    return t("overview.specsOnDiskStale", { count, undispatched, stale: staleCount });
  }
  return t("overview.specsOnDisk", { count, undispatched });
});

/** The stale word colors the line only when the figure is a real one. */
const specsStale = computed(() => (figure(specsOnDisk.value?.["stale"]) ?? 0) > 0);

/** The meta line's failure, from the block that feeds its specs part. */
const metaFailure = computed(() => failureOf("overview.specs"));

/**
 * The per-merge rate, in the meta line rather than in a fifth card: one money
 * figure belongs to the hero, and a second one beside it competes. With no
 * honest rate the line states the reason instead of a bare dash (R4.4, D-4a).
 */
const perMergeText = computed(() => {
  const rub = specBudget.value.perMergeRub;
  if (rub === null) return t("overview.perMergeSpecUnknown");
  return t("overview.perMergeMeta", { value: `\u2248 ${money(rub)}` });
});

/**
 * The coverage the rate is divided by, signed at the figure and not in a
 * paragraph below (R4.4, W-13): the number of merged tasks that carried a
 * price. It exists only beside a real rate - with no honest rate the line
 * states the reason, and the caption never stands in for it.
 */
const perMergeSub = computed<string | null>(() => {
  if (specBudget.value.perMergeRub === null) return null;
  return t("overview.perMergeSub", { n: int(specBudget.value.merged) });
});

/** The rate's own tooltip: the three parts it is divided from. */
const perMergeTitle = computed(() => budgetBreakdown());

/* ------------------------------------------------------------------ *
 * The verdict: the worst measured limit, the checks that failed it, and
 * where the limits come from.
 * ------------------------------------------------------------------ */

interface VerdictView {
  worst: StatusKey;
  /** The names of the checks that are not green - never their measurements. */
  detail: string;
  limitsNote: string;
  limitsSource: string;
}

const verdict = computed<VerdictView>(() => {
  // The verdict reads the statuses the cards already classified (R5.6): it
  // never re-derives them, and it never prints the figures they cover (R5.2).
  const byName = new Map(cards.value.map((card) => [card.name, card.status]));
  const workStatus = byName.get("work") ?? "unknown";
  const fixStatus = byName.get("fix") ?? "unknown";
  const violStatus = byName.get("violations") ?? "unknown";
  const measured = [workStatus, fixStatus, violStatus].filter((status) => status !== "unknown");

  // The worst limit that was actually measured; a board with no measured
  // status at all says "no data" rather than a green chip it never earned.
  let worst: StatusKey = "unknown";
  if (measured.some((status) => status === "red")) worst = "red";
  else if (measured.some((status) => status === "yellow" || status === "sparse")) worst = "yellow";
  else if (measured.length > 0) worst = "green";

  const checks = [
    { status: workStatus, name: t("overview.workP90") },
    { status: fixStatus, name: t("overview.fixShare") },
    { status: violStatus, name: t("overview.violations") },
  ];
  const flagged = checks
    .filter((check) => check.status !== "green" && check.status !== "neutral")
    .map((check) => check.name);
  const allGreen = checks.every((check) => check.status === "green" || check.status === "neutral");
  const detail = flagged.length > 0 ? flagged.join(" \u00b7 ") : allGreen ? t("verdict.allOk") : t("verdict.unknown");

  return {
    worst,
    detail,
    limitsNote: t("verdict.limitsNote", {
      work: num(work.value?.["limit"], 0),
      fix: num(fix.value?.["limit"], 0),
    }),
    limitsSource: t("verdict.limitsSource", {
      work: num(work.value?.["limit"], 0),
      fix: num(fix.value?.["limit"], 0),
    }),
  };
});

/** A card or the verdict that answered with an error frame. */
const verdictFailure = computed(() => failureOf("overview.violations"));

/**
 * Which chart panels' blocks answered with an error frame (R17.3, the
 * "unavailable" row of the states table). The widgets own their `empty` state;
 * the failure line is the page's, because a panel that still holds its last
 * good series must say the source is down without blanking the chart.
 *
 * The key is the panel, the value says whether the block behind it failed:
 * `efficiency`, `spend` and `merged-fix` read `overview.trend`, `activity` reads
 * `overview.activity`, `violations` reads `overview.violations`.
 */
const panelFailures = computed<Record<"efficiency" | "spend" | "activity" | "mergedFix" | "violations", string | null>>(() => {
  const trend = failureOf("overview.trend");
  return {
    efficiency: trend,
    spend: trend,
    activity: failureOf("overview.activity"),
    mergedFix: trend,
    violations: failureOf("overview.violations"),
  };
});
</script>

<style scoped>
/* The page's own pieces: the twelve-column skeleton and the four blocks inside
   it (hero, verdict, cards, meta). Everything visual below reads a foundation
   token - no hex, no hand-tuned shadow - and every state comes from the shared
   chip and empty-state layers rather than a page-local copy of them.

   Vertical rhythm is one value: 16 px between sections (--space-4) and 12 px
   within one (--space-3). A grid gap carries the horizontal rhythm, section
   margins the vertical one, so no block adds its own stray margin. */

.overview {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* The twelve-column skeleton. The panels inside never restate `gap`: they are
   grid items, and their spans are the design's (design.md, "Layout by width"). */
.overview__summary,
.overview__kpi-row,
.overview__split,
.overview__pair {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: var(--space-4);
  align-items: stretch;
}

/* A section that holds panels must not stack their `.panel` bottom margins on
   top of the gap - the gap is the only vertical rhythm here. */
.overview__summary > .panel,
.overview__split > .panel,
.overview__pair > .panel {
  margin: 0;
  min-width: 0;
}

/* ---------- 1. hero + verdict ---------- */

.money-hero {
  grid-column: span 5;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  min-height: 200px;
  /* One low-alpha accent glow behind the figure: light falling on the panel,
   * not a second lime spot - it is 7 % of one hue under an opaque fill, it sits
   * behind the number rather than beside it, and the largest number on the page
   * is the one thing it lights. Text contrast is unaffected: --ink reads 14.1 : 1
   * on the lit part of the fill. */
  background-image:
    radial-gradient(
      520px 260px at 18% 64%,
      color-mix(in srgb, var(--accent) 7%, transparent) 0%,
      color-mix(in srgb, var(--accent) 3%, transparent) 45%,
      transparent 72%
    ),
    var(--panel-gradient);
}

.money-hero__caption {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

/* One figure, the only one of this size on the page. The unit rides the
   baseline at a third of the size: it is a label on the number, not a word. */
/* The figure is a row of two boxes, not one run of text: a gap between flex
   items is layout, so nothing can collapse it. As inline text the unit's
   `margin-left` collapsed against the number and printed `38 209,03₽` as one
   token (measured: unit box starting exactly on the figure's right edge). */
.money-hero__figure {
  display: flex;
  align-items: baseline;
  gap: 0.12em;
  color: var(--ink);
  font-size: var(--type-display-size);
  font-weight: 600;
  line-height: var(--type-display-line);
  letter-spacing: -0.02em;
  margin-top: var(--space-1);
}

/* The unit belongs to the figure, not to the page: a third of its size, on the
   same baseline, in the muted ink so the digits still lead. `align-items:
   baseline` is what puts it *on* the number's baseline instead of floating
   above it. */
.money-hero__figure .unit {
  color: var(--muted);
  font-size: 0.36em;
  font-weight: 400;
  letter-spacing: 0;
  line-height: 1;
}

/* The one coverage sentence under the figure: muted, never louder than the
   caption, and allowed to wrap to a second line but no further (R4.1). It is
   its own paragraph: the composition above it names the parts of the figure,
   this one says what the task part covers, and the gap between them (the row's
   8 px plus 16 more) is much larger than the 2 px that joins the two part
   lines - which is what makes them read as two statements, not four lines. */
.money-hero__cohout {
  margin: var(--space-3) 0 0;
  max-width: 46ch;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

/* The reconciliation line (R4.1): what the figure is made of - the counters'
 * sum with their reset, then the session-priced part. Not dimmed to `--dim`: a
 * reader who saw the total halve overnight has to find the reset without
 * hunting, so this is part of the number's name, at the coverage line's
 * weight. */
.money-hero__part {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.money-hero__cohout.is-missing {
  color: var(--warn);
}

/* The disclosure keeps the card's foot to itself: with the body read as one
 * block under the figure, this `auto` is the only thing that spends the free
 * height, so the button never floats in the middle of the card. */
.money-hero__detail {
  margin-top: auto;
}

.money-hero__detail[aria-expanded="true"] {
  background: var(--raised);
  border-color: var(--line-2);
}

/* The disclosure body: the prose the card no longer carries, on its own
   surface so it reads as an appendix and not as a second headline (D-8). */
.money-hero__more {
  width: 100%;
  padding-top: var(--space-2);
  border-top: 1px dashed var(--line-2);
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

.money-hero__more p {
  margin: 0 0 var(--space-1);
}

.money-hero__more p:last-child {
  margin-bottom: 0;
}

.verdict {
  grid-column: span 7;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 200px;
}

.verdict .panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  margin: 0;
}

.panel__title {
  margin: 0;
  font-size: var(--type-panel-size);
  font-weight: 600;
  line-height: var(--type-panel-line);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--muted);
}

/* The names of the checks that are not green: the page's most important
   sentence, so body size and full ink - but no measurement inside it (R5.2).
   It is pushed away from the title on purpose: the gap between the two is what
   says "headline, then the sentence it leads to". */
.verdict__detail {
  margin: var(--space-3) 0 0;
  color: var(--ink);
  font-size: var(--type-body-size);
  line-height: 1.45;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.verdict__limits {
  margin: auto 0 0;
  padding-top: var(--space-2);
  border-top: 1px solid var(--line-soft);
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

/* ---------- 2. the four cards ---------- */

.kpi-card {
  grid-column: span 3;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-height: 120px;
  margin: 0;
  padding: var(--space-3) var(--space-4) var(--space-2);
}

.kpi-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
  min-height: 20px;
}

/* Two lines at most, so the chip sits beside a title it does not squeeze:
   "Tasks that came back for rework" is a real name, and truncating it would
   cost the reader the only word that tells the cards apart. */
.kpi-card__label {
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  min-width: 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* The figure and its unit are two boxes in a row, for the same reason as the
   hero: an inline unit's gap collapses and `109,3мин` reads as one word.
   `align-items: baseline` keeps «мин» and «%» on the number's baseline, where
   the type scale puts them, instead of letting them sit as a separate line. */
.kpi-card__value {
  display: flex;
  align-items: baseline;
  gap: 0.18em;
  color: var(--ink);
  font-size: var(--type-figure-lg-size);
  font-weight: 600;
  line-height: var(--type-figure-lg-line);
  letter-spacing: -0.01em;
  margin-top: var(--space-2);
}

.kpi-card__value .unit {
  color: var(--muted);
  font-size: 0.38em;
  font-weight: 400;
  letter-spacing: 0;
  line-height: 1;
  white-space: nowrap;
}

.kpi-card__sub {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  overflow-wrap: anywhere;
}

/* ---------- 3. the meta line ---------- */

.overview__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-6);
  margin: 0;
  min-height: 20px;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
}

.overview__meta-item {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-3);
  min-width: 0;
}

.overview__meta-item .is-stale {
  color: var(--warn);
}

/* The coverage caption rides beside the figure it explains, one voice below
 * it: the same micro size the cards sign their figures with, and `--dim` so
 * the rate still leads its own sentence (R4.4, W-13). Not a second line. */
.overview__meta-sub {
  min-width: 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

/* The pointer off the page: a link, not a figure beside the hero's figure.
 * No accent: readability of "this is clickable" is the 1 px underline, and the
 * page's lime belongs to the trend line (design.md, "Чернила: лайм у данных"). */
.overview__meta-link {
  color: var(--ink);
  text-decoration: underline;
  text-decoration-color: var(--line-2);
  text-decoration-thickness: 1px;
  text-underline-offset: 2px;
  white-space: nowrap;
}

.overview__meta-failure {
  flex: 1 1 100%;
}

/* ---------- 4-6. the charts ---------- */

/* The panels keep their own heights on their own BaseChart (260 / 220 / 200 px,
   design.md "Sections 4-6"); the page's wrapper decides how wide each one is,
   and where it cannot reach inside a widget it sets the height on the panel's
   own chart host. Nothing here sets a height on a container that already has
   one - a nested 0 px box is how a chart stops drawing. */
.overview__chart {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.overview__chart > .panel {
  margin: 0;
}

/* A panel with no chart shrinks to its notice. The height is not the page's to
 * remove - `BaseChart` owns its own box and drops it as soon as it has no
 * chart (`empty`/`unavailable`/`loading`) - so the page only sets the width it
 * wants and lets the notice size itself. The collapse is a one-frame layout
 * change on a state the reader did not cause, so it is not animated: a height
 * tween here would be motion for its own sake. */

/* Section 5 is 220 px, section 6 is 200 px (design.md); the efficiency panel
   keeps the BaseChart default of 260 px the design names for it.
 *
 * The height is handed to the chart as a custom property rather than set on
 * `[data-chart-host]`: that element belongs to the widget, and a page's scoped
 * attribute never reaches inside a child component. `BaseChart` reads
 * `--chart-height` when it has one and keeps its 260 px default when it does
 * not, so no page that says nothing changes. */
.overview__split .overview__chart {
  --chart-height: 220px;
}

.overview__pair .overview__chart {
  --chart-height: 200px;
}

/* Both bands take the whole row: the spend chart first, the year under it. The
 * activity panel computes its own box height from its cells (see the widget), so
 * it overrides the 220 px above on its own root. */
.overview__split > .overview__chart {
  grid-column: span 12;
}

.overview__pair > .overview__chart {
  grid-column: span 6;
}

/* ---------- widths (design.md, "Layout by width") ---------- */

/* 1080-1279 px still has twelve columns, but the four cards no longer fit on
   one row of threes: they go two and two, and the hero/verdict row keeps its
   5 + 7 split because the numbers still do. */
@media (max-width: 1279px) {
  .kpi-card {
    grid-column: span 6;
  }
}

/* 640-1079 px: six columns. The hero takes a row of its own, the verdict the
   next, the cards two per row, and every panel the full width. */
@media (max-width: 1079px) {
  .overview__summary,
  .overview__kpi-row,
  .overview__split,
  .overview__pair {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }

  .money-hero,
  .verdict {
    grid-column: span 6;
    min-height: 0;
  }

  .kpi-card {
    grid-column: span 3;
  }

  .overview__split > .overview__chart,
  .overview__pair > .overview__chart {
    grid-column: span 6;
  }

  .overview__meta {
    gap: var(--space-1) var(--space-4);
  }
}

/* < 640 px: one column, and every card its own row. The gap drops to the
   foundation's 12 px at this width so the page keeps its side margin. */
@media (max-width: 639px) {
  .overview {
    gap: var(--space-3);
  }

  .overview__summary,
  .overview__kpi-row,
  .overview__split,
  .overview__pair {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
  }

  .money-hero,
  .verdict,
  .kpi-card,
  .overview__chart {
    grid-column: 1 / -1;
  }

  /* The hero figure steps down one notch on a phone: 48 px fits, but it eats
     the card. The type scale's next stop is the large figure. */
  .money-hero__figure {
    font-size: var(--type-figure-lg-size);
    line-height: var(--type-figure-lg-line);
  }

  .money-hero__cohout,
  .money-hero__part {
    max-width: none;
  }

  .overview__meta {
    gap: var(--space-1) 0;
  }

  .overview__meta-item {
    flex: 1 1 100%;
  }
}
</style>
