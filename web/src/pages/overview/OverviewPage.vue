<!--
  The "Обзор" page (frontend-vue item 19): the KPI row with the one money
  headline first, the verdict strip that names the limit it is talking about,
  and the five charts the `overview-charts` widget owns - spend, efficiency,
  activity, merged-vs-fix, violations.

  Every read goes through the store's board and its guards, so a golden
  payload whose blocks are `<volatile>` - or absent, or of the wrong type -
  renders dashes and empty states instead of throwing (Requirement 4.5). The
  numbers print through `shared/lib/format`, byte-identical to the legacy
  board; the sentences are the legacy keys, carried by the legacy catalogue
  the app's single loader registers.

  The verdict's own addition over the legacy strip: a board with no measured
  status at all says "no data" instead of falling through to a green "healthy"
  chip it never earned - a missing block is an absence, not a pass.
-->
<template>
  <div class="overview">
    <div class="kpi-grid">
      <!-- The one money headline spans the row: an estimate never enters a
           sum with a measured figure, and the per-merge average stays a small
           card because it is a rate, not a second total. -->
      <section class="kpi kpi-hero" data-status="neutral" data-hero>
        <div class="kpi-head">
          <span class="kpi-label" :title="t('money.heroTitle')">{{ t("money.heroLabel") }}</span>
        </div>
        <div class="kpi-hero-body">
          <div class="kpi-value">
            {{ heroValue }}
            <small v-if="heroValue !== DASH">{{ t("unit.rub") }}</small>
          </div>
          <ul class="kpi-lines">
            <li
              v-for="(line, index) in heroLines"
              :key="index"
              :class="line.cls"
              :title="line.title ?? undefined"
            >
              {{ line.text }}
            </li>
          </ul>
        </div>
        <p class="kpi-recon" data-hero-recon>{{ heroRecon }}</p>
        <details v-if="heroDetails.length > 0" class="kpi-detail">
          <summary>{{ t("money.detailSummary") }}</summary>
          <p v-for="(detail, index) in heroDetails" :key="index">{{ detail }}</p>
        </details>
      </section>

      <section
        v-for="card in cards"
        :key="card.name"
        class="kpi"
        :data-status="card.status"
        :data-kpi="card.name"
      >
        <div class="kpi-head">
          <span class="kpi-label" :title="card.title">{{ card.label }}</span>
          <span
            v-if="card.statusLabel !== null"
            class="chip"
            :class="`chip-${card.status}`"
          >{{ card.statusLabel }}</span>
        </div>
        <div class="kpi-value" :title="card.valueTitle">
          {{ card.value }}
          <small v-if="card.unit !== null">{{ card.unit }}</small>
        </div>
        <div class="kpi-sub">
          <template v-for="(part, index) in card.sub" :key="index">
            <span v-if="index > 0">&nbsp;·&nbsp;</span>
            <span v-if="part.mono" class="mono">{{ part.text }}</span>
            <span v-else>{{ part.text }}</span>
          </template>
          <span v-if="card.sub.length === 0">{{ card.plainSub }}</span>
        </div>
      </section>
    </div>

    <p class="caption kpi-period" data-period>{{ periodText }}</p>
    <p v-if="specsLine !== null" class="overview-specs-line" data-specs>
      <span :class="{ warn: specsStale }">{{ specsLine }}</span>
      <a href="#/projects">{{ t("overview.specsLink") }}</a>
    </p>

    <section class="panel panel-verdict" data-verdict>
      <div class="panel-head">
        <h2>{{ t("overview.verdict") }}</h2>
        <span class="chip" :class="`chip-${verdict.worst}`">{{ t(`verdict.${verdict.worst}`) }}</span>
      </div>
      <p class="verdict-detail" data-verdict-detail>{{ verdict.detail }}</p>
      <div class="chip-legend">
        <span v-for="status in LEGEND" :key="status" class="legend-item">
          <i class="swatch" :class="`swatch-${status}`" />{{ t(`legend.${status}`) }}
        </span>
      </div>
      <p class="caption" data-verdict-limits :title="verdict.limitsSource">{{ verdict.limitsNote }}</p>
    </section>

    <EfficiencyTrend />
    <SpendChart />
    <ActivityHeatmap />

    <div class="panel-grid">
      <MergedFixChart />
      <ViolationsChart />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { finiteRub, reconciliationLine, specBudgetView, type ReconciliationBlock } from "@/entities/money";
import { DASH, dayRange, int, money, moneyCell, num } from "@/shared/lib";
import { t } from "@/shared/i18n";
import {
  ActivityHeatmap,
  EfficiencyTrend,
  MergedFixChart,
  SpendChart,
  ViolationsChart,
} from "@/widgets/overview-charts";

/** The legend's three words, in the order the strip always showed them. */
const LEGEND = ["red", "yellow", "green"] as const;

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
/** The warnings the opened page's blocks carry (the shell's union, requirement 5.4). */
const blockWarnings = computed<string[]>(() => store.warnings(Object.keys(store.blockStates)));

/**
 * A `summary` path only when the block whose `carries` names it has arrived
 * (requirement 5.9). Every figure on this page comes from exactly one block -
 * the registry's own table - so a block that has not delivered leaves its paths
 * `null` and the card, the hero or the verdict prints the dash the empty state
 * always printed (`DASH`), never a sibling block's number standing in for a
 * figure the golden payload does not carry.
 *
 * `summary.limits` is carried by `overview.kpi` too; the verdict reads the two
 * numbers straight off `workP90`/`fixShare` (same block, same values), so the
 * limit sentence names the block that measured it.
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

/** The status word the legacy chip carried; an unknown status says so. */
function statusWord(status: unknown): string {
  const key = typeof status === "string" && status !== "" ? status : "unknown";
  const word = t(`status.${key}`);
  return word === `status.${key}` ? t("status.unknown") : word;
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

/** The estimate as the headline shows it, or the dash when no estimate exists. */
const heroValue = computed(() => {
  const confirmed = moneyBlock.value === null ? null : finiteRub(moneyBlock.value["confirmedRub"]);
  return confirmed === null ? DASH : moneyCell(confirmed);
});

/** The hero's own lines: the two parts of the measured total, the missing
 *  parts, the upper bound apart, and the estimate marked as one. */
const heroLines = computed(() => {
  const taskRub = cost.value === null ? null : finiteRub(cost.value["totalRub"]);
  const unlinkedRub = overhead.value === null ? null : finiteRub(overhead.value["totalRub"]);
  const measuredTotal = taskRub === null && unlinkedRub === null ? null : (taskRub ?? 0) + (unlinkedRub ?? 0);

  const overheadSessions = overhead.value === null ? null : figure(overhead.value["sessions"]);
  const coveredSessions = overhead.value === null ? null : figure(overhead.value["coveredSessions"]);
  const pricedSessions = overhead.value === null ? null : figure(overhead.value["pricedSessions"]);
  const measured = overheadSessions !== null && coveredSessions !== null ? overheadSessions - coveredSessions : null;
  const sessions = measured !== null && measured > 0 ? `${pricedSessions ?? 0}/${measured}` : DASH;
  const sharePct =
    measuredTotal !== null && measuredTotal > 0 && unlinkedRub !== null
      ? `${num((100 * unlinkedRub) / measuredTotal, 1)}%`
      : DASH;

  const lines: Array<{ cls: string; text: string; title?: string }> = [
    {
      cls: "",
      text:
        t("money.heroTasks", {
          label: t("money.heroPartTasks"),
          value: money(taskRub),
          priced: int(overhead.value?.["taskPricedRows"]),
          rows: int(overhead.value?.["taskRows"]),
        }) + ` \u2014 ${t("money.recordedVsSpend")}`,
    },
    {
      cls: "",
      text: t("money.heroOverhead", {
        label: t("money.unlinked"),
        value: money(unlinkedRub),
        sessions,
        share: sharePct,
      }),
    },
  ];

  const missing: string[] = [];
  if (taskRub === null) missing.push(t("money.heroPartTasks"));
  if (unlinkedRub === null) missing.push(t("money.unlinked"));
  if (missing.length > 0) {
    lines.push({ cls: "is-missing", text: t("money.heroMissing", { parts: missing.join(", ") }) });
  }

  const moneyRow = moneyBlock.value;
  const upperBoundRub = moneyRow === null ? null : finiteRub(moneyRow["upperBoundRub"]);
  if (upperBoundRub !== null) {
    lines.push({ cls: "is-estimate", text: t("money.heroUpper", { value: money(upperBoundRub) }) });
  }

  const view = valuationView(credits.value, blockWarnings.value);
  if (view.line !== null) {
    lines.push({
      cls: view.kind === "problem" ? "is-problem" : "is-estimate",
      text: view.line,
      title: view.title,
    });
  }
  return lines;
});

/** The one line under the hero: confirmed, estimate, and who publishes no counter. */
const heroRecon = computed(() =>
  reconciliationLine(moneyBlock.value as ReconciliationBlock | null),
);

/** The expandable part: the overhead title when there is one, then the rates. */
const heroDetails = computed(() => {
  const unlinkedRub = overhead.value === null ? null : finiteRub(overhead.value["totalRub"]);
  const details = unlinkedRub !== null ? [t("money.overheadTitle")] : [];
  return [...details, ...valuationView(credits.value, blockWarnings.value).details];
});

/* ------------------------------------------------------------------ *
 * The KPI cards, the period line, the specs line.
 * ------------------------------------------------------------------ */

interface KpiCard {
  name: string;
  label: string;
  value: string;
  unit: string | null;
  status: string;
  statusLabel: string | null;
  /** The sub line as parts; a mono part keeps the figure in the tabular face. */
  sub: Array<{ text: string; mono?: boolean }>;
  plainSub: string;
  title: string;
  /** The breakdown the figure itself carries as a tooltip. */
  valueTitle?: string;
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

/** The four counting cards plus the per-merge rate, in the legacy order. */
const cards = computed<KpiCard[]>(() => {
  const rows = figure(counts.value?.["rows"]);
  const merged = figure(counts.value?.["merged"]);
  const active = figure(counts.value?.["active"]);
  const closed = figure(counts.value?.["closed"]);

  const workValue = figure(work.value?.["value"]);
  const workLimit = figure(work.value?.["limit"]);
  const workStatus = typeof work.value?.["status"] === "string" ? work.value["status"] : "unknown";

  const fixValue = figure(fix.value?.["value"]);
  const fixLimit = figure(fix.value?.["limit"]);
  const fixStatus = typeof fix.value?.["status"] === "string" ? fix.value["status"] : "unknown";

  const violTotal = figure(violations.value?.["total"]);
  const violStatus = typeof violations.value?.["status"] === "string" ? violations.value["status"] : "unknown";

  const perMergeRub = specBudget.value.perMergeRub;

  const list: KpiCard[] = [
    {
      name: "merged",
      label: t("overview.merged"),
      value: int(merged),
      unit: null,
      status: "neutral",
      statusLabel: null,
      sub: [],
      plainSub: t("overview.mergedSub", { rows: int(rows), merged: int(merged), active: int(active), closed: int(closed) }),
      title: t("overview.mergedTitle"),
    },
    {
      name: "work",
      label: t("overview.workP90"),
      value: num(workValue, 1),
      unit: t("unit.min"),
      status: workStatus,
      statusLabel: null,
      sub: [],
      plainSub: t("overview.workSub", { limit: num(workLimit, 0), n: int(work.value?.["n"]), rows: int(rows) }),
      title: t("overview.workTitle"),
    },
    {
      name: "fix",
      label: t("overview.fixShare"),
      value: num(fixValue, 1),
      unit: "%",
      status: fixStatus,
      statusLabel: null,
      sub: [],
      plainSub: t("overview.fixSub", {
        withFix: int(fix.value?.["withFix"]),
        merged: int(fix.value?.["merged"]),
        limit: num(fixLimit, 0),
      }),
      title: t("overview.fixTitle"),
    },
    {
      name: "violations",
      label: t("overview.violations"),
      value: int(violTotal),
      unit: null,
      status: violStatus,
      statusLabel: violTotal === 0 ? t("status.none") : statusWord(violStatus),
      sub: violationSub(),
      plainSub: t("viol.none"),
      title: t("overview.violTitle"),
    },
    {
      name: "perMerge",
      label: t("overview.perMerge"),
      value: perMergeRub === null ? DASH : `\u2248 ${moneyCell(perMergeRub)}`,
      unit: perMergeRub === null ? null : t("unit.rub"),
      status: "neutral",
      statusLabel: null,
      sub: [],
      plainSub: t("overview.perMergeSpecSub", { n: int(specBudget.value.merged) }),
      title: t("overview.perMergeSpecTitle"),
      valueTitle: budgetBreakdown(),
    },
  ];
  return list;
});

/** The kinds the ledger counted, heaviest first, each with its figure in mono. */
function violationSub(): Array<{ text: string; mono?: boolean }> {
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
  return counted.map((entry) => ({
    // The label is catalogue text, the count is the figure; interpolation
    // escapes both, so the parts stay plain strings.
    text: `${kindLabel(entry.kind)} ${entry.count}`,
    mono: true,
  }));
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

/* ------------------------------------------------------------------ *
 * The verdict: the worst measured limit, the checks that failed it, and
 * where the limits come from.
 * ------------------------------------------------------------------ */

interface VerdictView {
  worst: "red" | "yellow" | "green" | "unknown";
  detail: string;
  limitsNote: string;
  limitsSource: string;
}

const verdict = computed<VerdictView>(() => {
  const workStatus = typeof work.value?.["status"] === "string" ? work.value["status"] : null;
  const fixStatus = typeof fix.value?.["status"] === "string" ? fix.value["status"] : null;
  const violStatus = typeof violations.value?.["status"] === "string" ? violations.value["status"] : null;
  const statuses = [workStatus, fixStatus, violStatus];
  const measured = statuses.filter((status): status is string => status !== null);

  // The worst limit that was actually measured; a board with no measured
  // status at all says "no data" rather than a green chip it never earned.
  let worst: VerdictView["worst"] = "unknown";
  if (measured.some((status) => status === "red")) worst = "red";
  else if (measured.some((status) => status === "yellow")) worst = "yellow";
  else if (measured.length > 0) worst = "green";

  const checks = [
    {
      status: workStatus,
      text: t("verdict.listWork", { value: num(work.value?.["value"], 1), limit: num(work.value?.["limit"], 0) }),
    },
    {
      status: fixStatus,
      text: t("verdict.listFix", { value: num(fix.value?.["value"], 1), limit: num(fix.value?.["limit"], 0) }),
    },
    {
      status: violStatus,
      text: t("verdict.listViol", { value: int(violations.value?.["total"]) }),
    },
  ];
  const flagged = checks.filter((check) => check.status !== "green");
  const detail = flagged.length > 0 ? flagged.map((check) => check.text).join(" \u00b7 ") : t("verdict.allOk");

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
</script>

<style scoped>
/* The KPI row and the verdict strip, ported from the legacy page stylesheet:
   the incumbent look is the authority here, restated scoped so the page owns
   its own pieces. */

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin: 14px 0 0;
}

.kpi {
  background: var(--panel);
  border: 1px solid var(--line-soft);
  border-left: 3px solid var(--line-2);
  border-radius: var(--radius);
  padding: 10px 12px 9px;
  min-width: 0;
  box-shadow: var(--lift);
}

.kpi[data-status="red"] {
  border-left-color: var(--red);
}
.kpi[data-status="yellow"] {
  border-left-color: var(--yellow);
}
.kpi[data-status="green"] {
  border-left-color: var(--green);
}
.kpi[data-status="unknown"],
.kpi[data-status="neutral"] {
  border-left-color: var(--line-2);
}

.kpi-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.kpi-label {
  color: var(--muted);
  font-size: 11.5px;
  letter-spacing: 0.02em;
}

.kpi-value {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: 26px;
  margin: 4px 0 2px;
  letter-spacing: -0.01em;
}

.kpi-value small {
  font-size: 0.55em;
  color: inherit;
  opacity: 0.75;
  margin-left: 0.25em;
  letter-spacing: 0;
  vertical-align: baseline;
}

.kpi-sub {
  color: var(--muted);
  font-size: 11.5px;
  min-height: 16px;
  overflow-wrap: anywhere;
}

.kpi-hero {
  grid-column: 1 / -1;
  padding: 16px 18px 14px;
}

.kpi-hero .kpi-label {
  font-size: 12.5px;
}

.kpi-hero .kpi-value {
  font-size: 38px;
  margin: 4px 0 0;
  flex: 0 0 auto;
}

.kpi-hero-body {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 36px;
}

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

.kpi-lines li {
  overflow-wrap: anywhere;
}

.kpi-lines .is-estimate {
  margin-top: 6px;
  padding-top: 6px;
  border-top: 1px dashed var(--line-2);
}

.kpi-lines .is-missing,
.kpi-lines .is-problem {
  color: var(--yellow);
}

.kpi-recon {
  margin: 8px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--line-2);
  color: var(--muted);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.kpi-detail {
  margin-top: 10px;
  color: var(--muted);
  font-size: 12px;
}

.kpi-detail summary {
  cursor: pointer;
  width: fit-content;
}

.kpi-detail summary:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
  border-radius: 3px;
}

.kpi-detail p {
  margin: 6px 0 0;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.kpi-period {
  margin: -4px 0 14px;
  color: var(--muted);
}

.overview-specs-line {
  margin: -10px 0 14px;
  color: var(--muted);
  font-size: 12px;
}

.overview-specs-line .warn {
  color: var(--warn);
}

.overview-specs-line a {
  color: var(--accent);
  text-decoration: none;
}

@media (hover: hover) and (pointer: fine) {
  .overview-specs-line a:hover {
    text-decoration: underline;
  }
}

.panel-verdict .panel-head {
  margin-bottom: 6px;
}

.verdict-detail {
  margin: 0 0 8px;
  color: var(--text);
  font-size: 12.5px;
  overflow-wrap: anywhere;
}

.chip-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  color: var(--dim);
  font-size: 11.5px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.swatch {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
}

.swatch-red {
  background: var(--red);
}
.swatch-yellow {
  background: var(--yellow);
}
.swatch-green {
  background: var(--green);
}

.panel-grid {
  margin-top: 0;
}

@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
