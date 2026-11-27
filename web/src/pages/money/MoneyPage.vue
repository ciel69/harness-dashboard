<!--
  The «Деньги» page (frontend-vue item 20), a port of the legacy money view
  (`renderMoney` + `renderProjectSpend` + `renderSpecs` in `src/main.js`).

  The contract, in the legacy's own order:

    * the hero - the part the providers' counters confirm, its two parts, the
      upper bound apart and marked, the Kiro estimate in its own line, and the
      reconciliation line (`reconciliationLine`, task 11) under the number;
    * the KPI cards from `summary.cost` / `summary.credits` /
      `summary.overhead` - or, when no task is priced (the golden's own
      state), the legacy empty state that says the bill is unknown rather
      than zero;
    * the spend-per-period chart (`CostChart`), which carries the provider
      caption (`providerBlockView`, task 11) under it;
    * the spend distribution over projects (`summary.spendByProject`);
    * the cost per spec (`summary.specs`);
    * the top-10 paid tasks (`ledger` rows the producer priced).

  Every figure goes through `entities/money` and the `shared/lib` formatters,
  and `null` prints as the dash (Requirement 4.5): a number the payload did
  not send is never a zero here. Derived row fields (`isPriced`, the gate
  sum) are computed into view rows, never written back into `ledger[]`
  (Requirement 4.6).

  The page is on `/api/live` (live-dashboard task 16): `index.ts` declares the
  five blocks it draws from, the shell subscribes them, and each read below is
  gated by `store.has(id)` rather than by "is there a board at all"
  (Requirement 5.9). A block that has not arrived leaves its own section in
  the empty state it already had - which is what the slow-lane
  `money.by-project` needs: the rest of the page draws on the first paint, and
  the spend distribution fills in when its frame lands. `sources.pricing` is
  not a page block: `meta.shell` carries the whole `sources` root and the
  shell always subscribes it.
-->
<template>
  <div v-if="pending" class="empty-state" data-money-pending>
    <p>{{ pendingText }}</p>
  </div>

  <template v-else>
    <div class="kpi-grid kpi-grid-hero">
      <div class="kpi kpi-hero" data-status="neutral" data-money-hero>
        <div class="kpi-head">
          <span class="kpi-label" :title="heroTitleText">{{ heroLabelText }}</span>
        </div>
        <div class="kpi-hero-body">
          <div class="kpi-value">
            <template v-if="confirmedRub !== null">{{ moneyCell(confirmedRub) }}<small>{{ rubUnit }}</small></template>
            <template v-else>{{ DASH }}</template>
          </div>
          <ul class="kpi-lines">
            <li>{{ heroTasksLine }}</li>
            <li>{{ heroOverheadLine }}</li>
            <li v-if="heroMissingLine" class="is-missing">{{ heroMissingLine }}</li>
            <li v-if="heroUpperLine" class="is-estimate">{{ heroUpperLine }}</li>
            <li v-if="valuation.line" :class="valuation.kind === 'problem' ? 'is-problem' : 'is-estimate'" :title="valuation.title ?? undefined">
              {{ valuation.line }}
            </li>
          </ul>
        </div>
        <p class="kpi-recon" data-money-recon>{{ reconLine }}</p>
        <details v-if="valuation.details.length" class="kpi-detail">
          <summary>{{ detailSummaryText }}</summary>
          <p v-for="(line, index) in valuation.details" :key="index">{{ line }}</p>
        </details>
      </div>
    </div>

    <p v-if="rolesCaption" class="caption kpi-group-caption" data-roles-caption>{{ rolesCaption }}</p>

    <div v-if="pricedAny" class="kpi-grid kpi-grid-3" data-money-kpis>
      <div v-for="card in roleCards" :key="card.label" class="kpi" data-status="neutral">
        <div class="kpi-head"><span class="kpi-label">{{ card.label }}</span></div>
        <div class="kpi-value">{{ card.value }}<small>{{ rubUnit }}</small></div>
        <div class="kpi-sub">{{ card.sub }}</div>
      </div>
    </div>
    <div v-else class="kpi-grid kpi-grid-3" data-money-kpis>
      <div class="empty-state money-page__cost-empty">
        <h3>{{ moneyEmptyText }}</h3>
        <p>{{ moneyEmptyBodyText }}</p>
      </div>
    </div>

    <p v-if="noteText" class="caption" data-money-note>{{ noteText }}</p>

    <template v-if="specTotalCards !== null">
      <p class="caption kpi-group-caption" data-spec-total-caption>{{ t("money.specTotalCaption") }}</p>
      <div class="kpi-grid kpi-grid-4" data-spec-total>
        <div
          v-for="card in specTotalCards"
          :key="card.name"
          class="kpi"
          data-status="neutral"
          :data-spec-total-part="card.name"
        >
          <div class="kpi-head"><span class="kpi-label">{{ card.label }}</span></div>
          <div class="kpi-value" :title="card.title">
            {{ card.value }}<small v-if="card.unit">{{ card.unit }}</small>
          </div>
          <div class="kpi-sub">{{ card.sub }}</div>
        </div>
      </div>
    </template>

    <CostChart :size="chartSize" />

    <section class="panel">
      <header class="panel-head">
        <h2>{{ projectsTitleText }}</h2>
        <span v-if="projectCountText" class="muted" data-projects-count>{{ projectCountText }}</span>
      </header>
      <div v-if="projectRows.length" class="table-wrap" data-projects-table>
        <table>
          <thead>
            <tr>
              <th>{{ colProjectText }}</th>
              <th class="num">{{ colSessionsText }}</th>
              <th class="num">{{ colTokensText }}</th>
              <th class="num">{{ rubUnit }}</th>
              <th class="num">$</th>
              <th class="num">{{ colRubText }}</th>
              <th class="num">{{ colShareText }}</th>
              <th>{{ colSortText }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in projectRows" :key="row.project">
              <td class="strong">{{ row.project }}</td>
              <td class="num" :title="row.unpricedTitle ?? undefined">{{ row.sessions }}</td>
              <td class="num" :class="{ dim: row.tokens === null }" :title="row.tokensTitle ?? undefined">
                {{ row.tokens === null ? DASH : compactNum(row.tokens) }}
              </td>
              <td class="num">{{ row.rubPart }}</td>
              <td class="num">{{ row.usdPart }}</td>
              <td class="num" :class="{ dim: row.rub === null }" :title="row.rubTitle">
                {{ row.rub === null ? DASH : moneyCell(row.rub) }}
              </td>
              <td class="num" :class="{ dim: row.allocated === null }">
                {{ row.allocated === null ? DASH : moneyCell(row.allocated) }}
              </td>
              <td class="dim">{{ row.kind }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-cell">{{ projectsEmptyText }}</p>
      <p v-if="allocText" class="caption" data-projects-alloc>{{ allocText }}</p>
      <p v-if="residualText" class="caption" data-projects-residual>{{ residualText }}</p>
      <p v-if="unknownText" class="caption" data-projects-unknown>{{ unknownText }}</p>
    </section>

    <section class="panel">
      <header class="panel-head">
        <h2>{{ topTitleText }}</h2>
        <span v-if="pricedAny" class="muted" data-top-count>{{ topCountText }}</span>
      </header>
      <p class="caption">{{ topCaptionText }}</p>
      <div v-if="topRows.length" class="table-wrap" data-top-table>
        <table>
          <thead>
            <tr>
              <th>{{ colTaskText }}</th>
              <th>{{ colRepoText }}</th>
              <th>{{ colOutcomeText }}</th>
              <th class="num">{{ colTotalText }}</th>
              <th class="num">{{ colWorkText }}</th>
              <th class="num">{{ colGateText }}</th>
              <th class="num">{{ colTokensInText }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in topRows" :key="row.key" tabindex="0">
              <td class="strong">{{ row.task }}</td>
              <td class="dim">{{ row.repo }}</td>
              <td><span class="chip" :class="`chip-${row.outcomeClass}`">{{ row.outcome }}</span></td>
              <td class="num" :title="row.costTitle">{{ moneyCell(row.costRub) }}</td>
              <td class="num dim">{{ moneyCell(row.work) }}</td>
              <td class="num dim">{{ moneyCell(row.gates) }}</td>
              <td class="num dim">{{ row.tokens === null ? DASH : compactNum(row.tokens) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-cell">{{ moneyEmptyText }}</p>
    </section>

    <section class="panel">
      <header class="panel-head">
        <h2>{{ specsTitleText }}</h2>
        <span v-if="specRows.length" class="muted" data-specs-count>{{ specsCountText }}</span>
      </header>
      <p v-if="specRows.length" class="caption" data-specs-note>{{ specsNoteText }}</p>
      <div v-if="specRows.length" class="table-wrap" data-specs-table>
        <table>
          <thead>
            <tr>
              <th>{{ colSpecText }}</th>
              <th class="num">{{ colTasksText }}</th>
              <th class="num">{{ colMergedText }}</th>
              <th class="num">{{ colPricedText }}</th>
              <th class="num">{{ colSpentText }}</th>
              <th class="num">{{ colPerMergeText }}</th>
              <th class="num">{{ colTokensText }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in specRows" :key="`${row.repo}/${row.name}`">
              <td class="strong spec-name-cell">
                <div>{{ row.name }}</div>
                <div class="dim spec-repo">{{ row.repo }}</div>
              </td>
              <td class="num">{{ int(row.tasks) }}</td>
              <td class="num">{{ int(row.merged) }}</td>
              <td class="num" :class="{ dim: !((row.priced ?? 0) > 0) }">{{ int(row.priced) }}</td>
              <td class="num" :class="{ dim: row.costRub === null }" :title="row.spentTitle">
                {{ row.costRub === null ? DASH : moneyCell(row.costRub) }}
              </td>
              <td class="num" :class="{ dim: row.perMergedRub === null }" :title="colPerMergeText">
                {{ row.perMergedRub === null ? DASH : moneyCell(row.perMergedRub) }}
              </td>
              <td class="num dim">{{ row.tokens === null ? DASH : compactNum(row.tokens) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-cell">{{ specsEmptyText }}</p>
    </section>
  </template>
</template>

<script setup lang="ts">
// The page's own view logic: every block of the board is read through the
// store's guards, so a payload whose sections are absent, `null` or the
// `<volatile>` sentinel renders dashes and empty states, never an exception
// (Requirement 4.5). Nothing is fetched here - the shell owns the read, and
// the page is a pure function of the store.
//
// Presence, not content, is what the guards add on top of `null`-safety: a
// block that has not arrived must not let a sibling's figure stand in for its
// own, and the slow `money.by-project` must not hold the page back. Each read
// below names the block whose `carries` (design's registry table) holds its
// path, and `store.has(id)` decides whether that path is read at all
// (Requirement 5.9).
import { computed } from "vue";

import { useAppState, asArray, asNumber } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import { finiteRub, reconciliationLine, specBudgetView } from "@/entities/money";
import { message, t } from "@/shared/i18n";
import { compactNum, DASH, exactNum, int, money, moneyCell, moneyExact, num } from "@/shared/lib";
import type { ChartSize } from "@/shared/ui/chart";
import { CostChart } from "@/widgets/money-charts";

export interface MoneyPageProps {
  /** Fixed chart dimensions for jsdom tests; production follows the layout. */
  chartSize?: ChartSize;
}

const props = defineProps<MoneyPageProps>();

const board = useAppState();

/** A payload block as a record, or `null` for every other shape. */
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** The six blocks the page declares (`index.ts`), in registry order. */
const PAGE_BLOCKS = [
  "overview.money",
  "overview.trend",
  "projects.list",
  "money.by-project",
  "tasks.rows",
  "budget.summary",
] as const;

/** Whether a block has arrived - boot or live (Requirement 5.9). */
function arrived(id: string): boolean {
  return board.has([id]);
}

/** The board: `null` before the first block, so the page has a quiet state. */
const payload = computed<StatePayload | null>(() => board.data ?? null);

/** `summary`, or `null` for a board without one. */
const summary = computed(() => asRecord(payload.value?.["summary"]));

/**
 * A `summary` path, only while the block whose `carries` names it has arrived
 * (Requirement 5.9). A block that is still in flight leaves the path
 * unreadable here, so the section prints the dash or the empty state it always
 * printed for a number the payload does not carry.
 */
function carried(blockId: string, key: string): unknown {
  return arrived(blockId) ? summary.value?.[key] : undefined;
}

/**
 * `summary.cost`. A missing or corrupt block reads as empty here (the legacy
 * `EMPTY_COST` rule): the page then shows dashes and the empty state instead
 * of throwing - a server older than the block is not an error.
 */
const cost = computed(() => asRecord(carried("overview.money", "cost")) ?? {});
const overhead = computed(() => asRecord(carried("overview.money", "overhead")) ?? {});
const credits = computed(() => asRecord(carried("overview.money", "credits")) ?? {});
const moneyBlock = computed(() => asRecord(carried("overview.money", "money")));
/**
 * The slow lane's block. Until its frame lands the record is empty, which is
 * the distribution's own empty state - the rest of the page is already drawn.
 */
const spendByProject = computed(
  () => asRecord(carried("money.by-project", "spendByProject")) ?? {},
);

/**
 * "итог по трём частям": `summary.specBudget.totals` as four cards - tasks,
 * credits, conductor and their total. `null` until `budget.summary` has
 * arrived, so the section is simply absent rather than a row of invented
 * zeros; inside it a part the payload calls unknown prints the dash.
 */
interface SpecTotalCard {
  name: "tasks" | "credits" | "conductor" | "total";
  label: string;
  value: string;
  unit: string | null;
  sub: string;
  title: string | undefined;
}

const specTotalCards = computed<SpecTotalCard[] | null>(() => {
  if (!arrived("budget.summary")) return null;
  const view = specBudgetView(carried("budget.summary", "specBudget"));
  const part = (name: SpecTotalCard["name"], rub: number | null, source: string | null, approx: boolean): SpecTotalCard => ({
    name,
    label: t(`money.specTotal.${name}`),
    value: rub === null ? DASH : `${approx ? "\u2248 " : ""}${moneyCell(rub)}`,
    unit: rub === null ? null : rubUnit.value,
    sub: name === "total" ? (view.complete ? t("money.specTotalComplete") : t("money.specTotalIncomplete")) : (source ?? DASH),
    title: rub === null ? t("money.notMeasured") : undefined,
  });
  return [
    part("tasks", view.tasksRub, view.tasksSource, false),
    part("credits", view.creditsRub, view.creditsSource, true),
    part("conductor", view.conductorRub, view.conductorSource, false),
    part("total", view.totalRub, null, !view.complete),
  ];
});

/** The task rows: `tasks.rows` carries the document's top-level `ledger`. */
const ledgerRows = computed<unknown[]>(() =>
  arrived("tasks.rows") ? asArray(payload.value?.["ledger"]) : [],
);

/** `sources` is carried whole by `meta.shell`, which the shell always subscribes. */
const sources = computed(() => (arrived("meta.shell") ? asRecord(payload.value?.["sources"]) : null));

/** The warnings of the page's blocks (and the shell's), as the store keeps them. */
const warnings = computed(() => board.warnings(["meta.shell", ...PAGE_BLOCKS]));

/** The quiet state before the first block; a live page waits on the socket. */
const pending = computed(() => !PAGE_BLOCKS.some((id) => arrived(id)));
const pendingText = computed(() => t("page.money.pending"));

const rubUnit = computed(() => t("unit.rub"));

/* ------------------------------------------------------------------ *
 * The hero: the confirmed total, its parts, the bound, the estimate. *
 * ------------------------------------------------------------------ */

/** `finiteRub` from task 11: the strict rule every hero figure passes through. */
const confirmedRub = computed(() => finiteRub(moneyBlock.value?.["confirmedRub"]));
const upperBoundRub = computed(() => finiteRub(moneyBlock.value?.["upperBoundRub"]));

/** The task bill and the spend no task record owns, from the two blocks. */
const taskRub = computed(() => asNumber(cost.value["totalRub"]));
const unlinkedRub = computed(() => asNumber(overhead.value["totalRub"]));

const measuredTotal = computed<number | null>(() => {
  const task = taskRub.value;
  const unlinked = unlinkedRub.value;
  if (task === null && unlinked === null) return null;
  return (task ?? 0) + (unlinked ?? 0);
});

/** Priced overhead sessions over all measured ones, as the hero line spells it. */
const sessionsText = computed(() => {
  const total = asNumber(overhead.value["sessions"]) ?? 0;
  const covered = asNumber(overhead.value["coveredSessions"]) ?? 0;
  const measured = total - covered;
  return measured > 0 ? `${int(asNumber(overhead.value["pricedSessions"]))}/${int(measured)}` : DASH;
});

/** The share is computed from the two numbers printed beside it. */
const sharePct = computed(() => {
  const total = measuredTotal.value;
  const unlinked = unlinkedRub.value;
  return total !== null && total > 0 && unlinked !== null
    ? `${num((100 * unlinked) / total, 1)}%`
    : DASH;
});

const heroTasksLine = computed(() =>
  t("money.heroTasks", {
    label: t("money.heroPartTasks"),
    value: money(taskRub.value),
    priced: int(asNumber(overhead.value["taskPricedRows"])),
    rows: int(asNumber(overhead.value["taskRows"])),
  }) + ` \u2014 ${t("money.recordedVsSpend")}`,
);

const heroOverheadLine = computed(() =>
  t("money.heroOverhead", {
    label: t("money.unlinked"),
    value: money(unlinkedRub.value),
    sessions: sessionsText.value,
    share: sharePct.value,
  }),
);

/** Which parts of the total the payload could not name, in the hero's words. */
const heroMissingLine = computed(() => {
  const missing: string[] = [];
  if (taskRub.value === null) missing.push(t("money.heroPartTasks"));
  if (unlinkedRub.value === null) missing.push(t("money.unlinked"));
  return missing.length ? t("money.heroMissing", { parts: missing.join(", ") }) : null;
});

const heroUpperLine = computed(() =>
  upperBoundRub.value !== null ? t("money.heroUpper", { value: money(upperBoundRub.value) }) : null,
);

/* The Kiro estimate, ported with its own honesty: a rate file that is missing
   or invalid is a state, not a fault, and the line still names the file. */

const PRICING_FILE_HINT = "%USERPROFILE%\\.config\\opencode\\state\\harness-credits-pricing.json";
const PRICING_INVALID_PREFIX = "credits-pricing-invalid:";

/** `credits-pricing-invalid:<field>` becomes `{ field }`; the field may be empty. */
function pricingInvalidWarning(warnings: readonly unknown[]): { field: string | null } | null {
  const hit = warnings.find(
    (item) => typeof item === "string" && item.startsWith(PRICING_INVALID_PREFIX),
  );
  if (hit === undefined) return null;
  return { field: String(hit).slice(PRICING_INVALID_PREFIX.length).trim() || null };
}

/** The reason as the dictionary spells it; an unknown id stays as it came. */
function reasonLabel(reason: unknown): string {
  const key = `money.reason.${String(reason)}`;
  return message(key) ?? String(reason);
}

/** "no rate for the date: 12 row(s), no date: 1 row(s)" from `valuation.unpriced`. */
function unpricedReasonList(valuation: Record<string, unknown>): string[] {
  const counts = new Map<string, number>();
  for (const raw of asArray(valuation["unpriced"])) {
    const row = asRecord(raw);
    const reason = typeof row?.["unpricedReason"] === "string" && row["unpricedReason"] !== ""
      ? row["unpricedReason"]
      : "unknown";
    counts.set(reason, (counts.get(reason) ?? 0) + 1);
  }
  return [...counts.entries()].map(([reason, count]) =>
    t("money.heroReason", { reason: reasonLabel(reason), n: count }),
  );
}

/** What the hero says about the Kiro credits, and what the detail folds out. */
interface ValuationView {
  line: string | null;
  kind: "estimate" | "problem" | null;
  title: string | null;
  details: string[];
}

const valuation = computed<ValuationView>(() => {
  const status = typeof credits.value["valuationStatus"] === "string" ? credits.value["valuationStatus"] : "missing";
  const path =
    typeof sources.value?.["pricing"] === "string" && sources.value["pricing"] !== ""
      ? sources.value["pricing"]
      : PRICING_FILE_HINT;
  const view: ValuationView = { line: null, kind: null, title: null, details: [] };

  if (status === "invalid") {
    const problem = pricingInvalidWarning(warnings.value);
    view.kind = "problem";
    view.line =
      problem?.field !== null && problem !== null
        ? t("money.valuationInvalid", { path, field: problem.field })
        : t("money.valuationInvalidNoField", { path });
    return view;
  }
  if (status !== "ok") {
    view.kind = "estimate";
    view.line = t("money.valuationMissing", { path });
    return view;
  }

  const valuationBlock = asRecord(credits.value["valuation"]);
  const estimatedCredits = asNumber(valuationBlock?.["estimatedCredits"]);
  const creditsTotal = asNumber(valuationBlock?.["credits"]);
  if (valuationBlock === null || creditsTotal === null || creditsTotal <= 0) return view;
  const reasons = unpricedReasonList(valuationBlock);

  view.kind = "estimate";
  view.details.push(t("money.valuationScope"));
  const scope = t("money.valuationScopeShort");

  const estimatedRub = asNumber(valuationBlock["estimatedRub"]);
  if (estimatedRub === null) {
    view.line =
      t("money.heroEstimateNone", {
        credits: num(creditsTotal, 1),
        rows: int(asNumber(valuationBlock["rows"])),
      }) + ` \u00b7 ${scope}` + (reasons.length ? ` \u00b7 ${reasons.join(", ")}` : "");
    return view;
  }

  view.line =
    t("money.heroEstimate", {
      value: money(estimatedRub),
      estimated: num(estimatedCredits, 0),
      credits: num(creditsTotal, 1),
      estRows: int(asNumber(valuationBlock["estimatedRows"])),
      rows: int(asNumber(valuationBlock["rows"])),
    }) + ` \u00b7 ${scope}`;

  // Rates are shown only when the server sent them; nothing is reconstructed.
  const tooltip: string[] = [];
  for (const raw of asArray(valuationBlock["rateRefs"])) {
    const ref = asRecord(raw);
    if (ref === null) continue;
    const usdPerCredit = asNumber(ref["usdPerCredit"]);
    const rubPerUsd = asNumber(ref["rubPerUsd"]);
    const tierValidFrom = typeof ref["tierValidFrom"] === "string" ? ref["tierValidFrom"] : "";
    const fxValidFrom = typeof ref["fxValidFrom"] === "string" ? ref["fxValidFrom"] : "";
    if (usdPerCredit === null || rubPerUsd === null || tierValidFrom === "" || fxValidFrom === "") {
      continue;
    }
    view.details.push(
      t("money.detailRate", {
        usd: String(usdPerCredit),
        tierDate: tierValidFrom,
        fx: String(rubPerUsd),
        fxDate: fxValidFrom,
        credits: num(asNumber(ref["credits"]), 0),
        rub: money(asNumber(ref["rub"])),
      }),
    );
    tooltip.push(
      `${String(ref["rateRef"] ?? "")} \u00b7 ${t("money.tipRate", {
        usd: String(usdPerCredit),
        tierDate: tierValidFrom,
        fx: String(rubPerUsd),
        fxDate: fxValidFrom,
      })}`,
    );
  }
  if (tooltip.length) view.title = tooltip.join(" | ");
  const unpricedCredits = asNumber(valuationBlock["unpricedCredits"]) ?? 0;
  if (unpricedCredits > 0) {
    view.details.push(
      t("money.detailUnpriced", {
        credits: num(unpricedCredits, 0),
        n: asArray(valuationBlock["unpriced"]).length,
      }) + (reasons.length ? ` \u00b7 ${reasons.join(", ")}` : ""),
    );
  }
  return view;
});

/** The one line under the hero (task 11): counters, estimate, no-counter names. */
const reconLine = computed(() => reconciliationLine(moneyBlock.value));

const heroTitleText = computed(() => t("money.heroTitle"));
const heroLabelText = computed(() => t("money.heroLabel"));
const detailSummaryText = computed(() => t("money.detailSummary"));

/* ------------------------------------------------------- *
 * The KPI cards from summary.cost, credits and overhead.  *
 * ------------------------------------------------------- */

/** Whether any task is priced: the legacy's fork between cards and empty state. */
const pricedAny = computed(() => (asNumber(cost.value["pricedTasks"]) ?? 0) > 0);

const totalRub = computed(() => asNumber(cost.value["totalRub"]));

/** A share of the task bill, or the dash when either side is unknown. */
function pctOf(value: unknown): string {
  const part = asNumber(value);
  const total = totalRub.value;
  return part !== null && total !== null && total > 0
    ? `${num((100 * part) / total, 0)}%`
    : DASH;
}

interface RoleCard {
  label: string;
  value: string;
  sub: string;
}

const roleCards = computed<RoleCard[]>(() => {
  const deepSharePct = asNumber(cost.value["deepSharePct"]);
  return [
    {
      label: t("money.work"),
      value: moneyCell(asNumber(cost.value["workRub"])),
      sub: `${pctOf(cost.value["workRub"])} \u00b7 ${t("eff.legendWork")}`,
    },
    {
      label: t("money.gateRoutine"),
      value: moneyCell(asNumber(cost.value["gateRoutineRub"])),
      sub: `${pctOf(cost.value["gateRoutineRub"])} \u00b7 ${t("eff.legendGate")}`,
    },
    {
      label: t("money.gateDeep"),
      value: moneyCell(asNumber(cost.value["gateDeepRub"])),
      sub: t("money.deepSub", {
        pct: deepSharePct === null ? DASH : `${num(deepSharePct, 0)}%`,
      }),
    },
  ];
});

const rolesCaption = computed(() =>
  pricedAny.value
    ? t("money.rolesCaption", {
        total: money(totalRub.value),
        priced: int(asNumber(cost.value["pricedTasks"])),
        rows: int(asNumber(cost.value["tasksWithCostField"])),
        unpriced: int(asNumber(cost.value["unpricedTasks"])),
      }) + ` \u2014 ${t("money.recordedVsSpend")}`
    : null,
);

/** The note line: credits, unfiltered requests, overhead days, the account. */
const noteText = computed(() => {
  if (!pricedAny.value) return null;
  const items: string[] = [];
  if ((asNumber(credits.value["tasksWithCredits"]) ?? 0) > 0) {
    items.push(
      t("money.creditsNote", { value: `${num(credits.value["total"], 2)} ${t("unit.credits")}` }),
    );
  }
  if ((asNumber(cost.value["unfilteredTasks"]) ?? 0) > 0) {
    const requests = asNumber(cost.value["unfilteredRequests"]);
    items.push(
      t("money.unfilteredNote", {
        tasks: int(asNumber(cost.value["unfilteredTasks"])),
        req: requests === null ? DASH : int(requests),
      }),
    );
  }
  if ((asNumber(overhead.value["pricedDays"]) ?? 0) > 0) {
    items.push(t("money.overheadNote", { priced: int(asNumber(overhead.value["pricedDays"])) }));
  }
  const account = asRecord(overhead.value["account"]);
  if (account !== null) {
    items.push(
      t("money.overheadAccount", {
        balance: moneyCell(asNumber(account["balanceRub"])),
        date: typeof account["at"] === "string" && account["at"] !== "" ? account["at"] : DASH,
        total: moneyCell(asNumber(account["providerTotalRub"])),
      }),
    );
  }
  return items.length ? items.join(" ") : null;
});

const moneyEmptyText = computed(() => t("money.empty"));
const moneyEmptyBodyText = computed(() => t("money.emptyBody"));

/* --------------------------------------------- *
 * The spend distribution over projects.         *
 * --------------------------------------------- */

interface ProjectSpendRow {
  project: string;
  sessions: string;
  tokens: number | null;
  tokensTitle: string | null;
  rubPart: string;
  usdPart: string;
  rub: number | null;
  rubTitle: string;
  allocated: number | null;
  kind: string;
  unpricedTitle: string | null;
}

/** `part(value, symbol)` from the legacy: a figure with its sign, or the dash. */
function partText(value: unknown, symbol: string): string {
  const n = asNumber(value);
  return n === null ? DASH : `${moneyCell(n)} ${symbol}`;
}

const projectRows = computed<ProjectSpendRow[]>(() =>
  asArray(spendByProject.value["rows"]).flatMap((raw) => {
    const row = asRecord(raw);
    if (row === null) return [];
    const parts = asRecord(row["parts"]) ?? {};
    const rub = asNumber(row["rub"]);
    const tokens = asNumber(row["tokens"]);
    const unpriced = asNumber(row["unpricedSessions"]) ?? 0;
    const kind = typeof row["kind"] === "string" && row["kind"] !== "" ? row["kind"] : DASH;
    return [
      {
        project: String(row["project"] ?? DASH),
        sessions: int(asNumber(row["sessions"])),
        tokens,
        tokensTitle: tokens !== null && tokens > 0 ? exactNum(tokens) : null,
        rubPart: partText(parts["RUB"], t("unit.rub")),
        usdPart: partText(parts["USD"], "$"),
        rub,
        rubTitle: rub === null ? t("value.notPriced") : moneyExact(rub),
        allocated: asNumber(row["allocatedRub"]),
        // The kind is a vocabulary id: translated when the dictionary knows
        // it, as itself when it does not - never the key with its prefix.
        kind: message(`money.projKind.${kind}`) ?? kind,
        unpricedTitle: unpriced > 0 ? t("money.projUnpriced", { n: unpriced }) : null,
      },
    ];
  }),
);

const projectCountText = computed(() =>
  projectRows.value.length > 0 ? t("money.projCount", { n: projectRows.value.length }) : null,
);

const allocText = computed(() => {
  const allocation = asRecord(spendByProject.value["allocation"]);
  const bill = asNumber(allocation?.["billRub"]);
  if (allocation === null || bill === null) return null;
  return t("money.projAlloc", {
    bill: money(bill),
    window: typeof allocation["window"] === "string" && allocation["window"] !== "" ? allocation["window"] : DASH,
    source:
      typeof allocation["weightSource"] === "string" && allocation["weightSource"] !== ""
        ? allocation["weightSource"]
        : DASH,
  });
});

const residualText = computed(() => {
  const residual = asRecord(spendByProject.value["residual"]);
  const unexplained = asNumber(residual?.["unexplainedRub"]);
  const confirmed = asNumber(residual?.["confirmedRub"]);
  if (residual === null || unexplained === null || confirmed === null) return null;
  return t("money.projResidual", {
    value: money(unexplained),
    total: money(confirmed),
    note: typeof residual["note"] === "string" && residual["note"] !== "" ? residual["note"] : DASH,
  });
});

const unknownText = computed(() => {
  const currencyUnknown = asRecord(spendByProject.value["currencyUnknown"]);
  const amount = asNumber(currencyUnknown?.["amount"]);
  if (currencyUnknown === null || amount === null || amount <= 0) return null;
  return t("money.projUnknown", { amount: moneyCell(amount), n: int(asNumber(currencyUnknown["sessions"])) });
});

const projectsTitleText = computed(() => t("money.projTitle"));
const projectsEmptyText = computed(() => t("money.projEmpty"));
const colProjectText = computed(() => t("money.projColProject"));
const colSessionsText = computed(() => t("money.projColSessions"));
const colTokensText = computed(() => t("money.colTokensShort"));
const colRubText = computed(() => t("money.projColRub"));
const colShareText = computed(() => t("money.projColShare"));
const colSortText = computed(() => t("money.projColSort"));

/* --------------------------------------------- *
 * The top-10 paid tasks.                         *
 * --------------------------------------------- */

interface TopRow {
  key: string;
  task: string;
  repo: string;
  outcome: string;
  outcomeClass: string;
  costRub: number | null;
  costTitle: string;
  work: number | null;
  gates: number | null;
  tokens: number | null;
}

/** The legacy outcome chips: a colour per outcome, neutral for the unknown. */
function outcomeClass(outcome: string): string {
  const classes: Record<string, string> = {
    merged: "green",
    closed: "neutral",
    active: "blue",
    open: "yellow",
  };
  return classes[outcome] ?? "neutral";
}

const topRows = computed<TopRow[]>(() => {
  // Derived per row and never written back (Requirement 4.6): the priced flag
  // and the gate sum live in the view rows only.
  const rows: TopRow[] = ledgerRows.value.flatMap((raw) => {
    const row = asRecord(raw);
    if (row === null) return [];
    if ((asNumber(row["costReported"]) ?? 0) <= 0) return [];
    const outcome = String(row["outcome"] ?? "unknown");
    return [
      {
        key: String(row["key"] ?? ""),
        task: String(row["task"] ?? DASH),
        repo: String(row["repo"] ?? DASH),
        outcome,
        outcomeClass: outcomeClass(outcome),
        costRub: asNumber(row["costRub"]),
        costTitle: moneyExact(asNumber(row["costRub"])),
        work: asNumber(row["costWorkRub"]),
        gates:
          (asNumber(row["costGateRoutineRub"]) ?? 0) + (asNumber(row["costGateDeepRub"]) ?? 0),
        tokens: asNumber(row["tokensIn"]),
      },
    ];
  });
  return rows
    .sort((left, right) => (right.costRub ?? 0) - (left.costRub ?? 0))
    .slice(0, 10);
});

const topTitleText = computed(() => t("money.top"));
const topCaptionText = computed(() => t("money.topCaption"));
const topCountText = computed(() => t("money.topCount", { n: int(asNumber(cost.value["pricedTasks"])) }));
const colTaskText = computed(() => t("money.colTask"));
const colRepoText = computed(() => t("money.colRepo"));
const colOutcomeText = computed(() => t("money.colOutcome"));
const colTotalText = computed(() => t("money.colTotal"));
const colWorkText = computed(() => t("money.colWork"));
const colGateText = computed(() => t("money.colGate"));
const colTokensInText = computed(() => t("money.colTokens"));

/* --------------------------------------------- *
 * The cost per spec.                             *
 * --------------------------------------------- */

interface SpecRow {
  name: string;
  repo: string;
  tasks: number | null;
  merged: number | null;
  priced: number | null;
  costRub: number | null;
  spentTitle: string;
  perMergedRub: number | null;
  tokens: number | null;
}

const specRows = computed<SpecRow[]>(() =>
  asArray(carried("projects.list", "specs")).flatMap((raw) => {
    const spec = asRecord(raw);
    if (spec === null) return [];
    return [
      {
        name: String(spec["name"] ?? t("money.noSpec")),
        repo: String(spec["repo"] ?? DASH),
        tasks: asNumber(spec["tasks"]),
        merged: asNumber(spec["merged"]),
        priced: asNumber(spec["priced"]),
        costRub: asNumber(spec["costRub"]),
        spentTitle: asNumber(spec["costRub"]) === null ? t("value.notPriced") : moneyExact(asNumber(spec["costRub"])),
        perMergedRub: asNumber(spec["perMergedRub"]),
        tokens: asNumber(spec["tokens"]),
      },
    ];
  }),
);

const specsTitleText = computed(() => t("money.specsTitle"));
const specsEmptyText = computed(() => t("money.specsEmpty"));
const specsCountText = computed(() => {
  const tasks = specRows.value.reduce((sum, row) => sum + (row.tasks ?? 0), 0);
  return t("money.specsCount", { tasks: int(tasks), specs: int(specRows.value.length) });
});
const specsNoteText = computed(() => {
  const priced = specRows.value.filter((row) => row.costRub !== null);
  const totalPriced = priced.reduce((sum, row) => sum + (row.costRub ?? 0), 0);
  return t("money.specsCaption", {
    priced: int(priced.length),
    specs: int(specRows.value.length),
    avg: priced.length ? money(totalPriced / priced.length) : DASH,
  });
});
const colSpecText = computed(() => t("money.colSpec"));
const colTasksText = computed(() => t("money.colTasks"));
const colMergedText = computed(() => t("money.colMerged"));
const colPricedText = computed(() => t("money.colPricedShort"));
const colSpentText = computed(() => t("money.colSpent"));
const colPerMergeText = computed(() => t("money.colPerMergeShort"));
</script>

<style scoped>
/* The KPI cards and the hero, ported from the legacy `styles.css` (the
   incumbent visual system) so the page is self-sufficient when the legacy
   stylesheet goes away (task 23). Same names, same values. */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 8px;
}

@media (max-width: 1200px) {
  .kpi-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}

@media (max-width: 760px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

.kpi-grid-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.kpi-grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.kpi-grid-hero { grid-template-columns: minmax(0, 1fr); }

.kpi {
  background: var(--panel);
  border: 1px solid var(--line);
  border-left: 3px solid var(--line-2);
  border-radius: var(--radius);
  padding: 12px 14px 13px;
  min-width: 0;
  box-shadow: var(--lift);
}

.kpi-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.kpi-label { color: var(--muted); font-size: 11.5px; letter-spacing: 0.02em; }

.kpi-value {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: 25px;
  line-height: 1.15;
  margin: 6px 0 2px;
  letter-spacing: -0.02em;
  white-space: nowrap;
}

.kpi-value small {
  font-size: 0.55em;
  color: inherit;
  opacity: 0.75;
  margin-left: 0.25em;
  letter-spacing: 0;
  vertical-align: baseline;
}

.kpi-sub { color: var(--muted); font-size: 11.5px; min-height: 16px; overflow-wrap: anywhere; }

.kpi-hero { grid-column: 1 / -1; padding: 16px 18px 14px; }
.kpi-hero .kpi-label { font-size: 12.5px; }
.kpi-hero .kpi-value { font-size: 38px; margin: 4px 0 0; flex: 0 0 auto; }
.kpi-hero-body { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 36px; }

.kpi-lines {
  list-style: none;
  margin: 0;
  padding: 0;
  flex: 1 1 340px;
  min-width: 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.5;
}

.kpi-lines li { overflow-wrap: anywhere; }
.kpi-lines .is-estimate { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--line-2); }
.kpi-lines .is-missing,
.kpi-lines .is-problem { color: var(--yellow); }

.kpi-recon {
  margin: 8px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--line-2);
  color: var(--muted);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.kpi-detail { margin-top: 10px; color: var(--muted); font-size: 12px; }
.kpi-detail summary { cursor: pointer; width: fit-content; }
.kpi-detail summary:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
  border-radius: 3px;
}
.kpi-detail p { margin: 6px 0 0; line-height: 1.5; overflow-wrap: anywhere; }

.kpi-group-caption { margin: 14px 0 8px; }

/* The empty state spans the grid the cards would have filled. */
.money-page__cost-empty { grid-column: 1 / -1; }

.spec-name-cell { white-space: normal; max-width: 340px; }
.spec-repo { font-size: 11px; }
</style>
