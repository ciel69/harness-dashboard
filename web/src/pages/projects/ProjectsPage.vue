<!--
  The «Проекты» page (frontend-vue item 20), a port of the legacy projects
  view (`renderProjects` + `renderProjectSpecsOnDisk` + `renderProjectChart`
  in `src/main.js`), now behind the router the legacy hash rewriting promised:

    * `/projects` - the index: one card per project, money from priced rows
      only, a dash where nothing was priced;
    * `/projects/<repo>` - the project's own page: the four KPI cards, the
      specs in the ledger, the specs on disk, the per-day merges chart;
    * `/projects/<repo>/spec/<name>` - the same page with that spec's card
      opened at the top, the destination the deep link addresses.

  An unknown repo keeps the legacy's honest fallback: a caption saying the
  ledger has no such project, with every project still on screen. The route
  param carries the whole tail (`:repo(.*)?`), because the addresses share one
  route record - the page splits the `/spec/` segment itself, exactly as the
  legacy read it off `location.hash`.

  Every figure goes through the `shared/lib` formatters and `null` prints as
  the dash (Requirement 4.5); a `<volatile>` stamp is not a date and not a
  status, so it prints the dash or no marker at all, never a sentinel string.
-->
<template>
  <div v-if="pending" class="empty-state" data-projects-pending>
    <p>{{ pendingText }}</p>
  </div>

  <template v-else>
    <!-- The index: no repo in the address, or a repo the ledger does not know. -->
    <div v-if="!project" data-projects-index>
      <p v-if="repoName" class="caption" data-projects-missing>{{ missingText }}</p>
      <p class="caption">{{ captionText }}</p>
      <div v-if="projects.length" class="projects-grid" data-projects-grid>
        <RouterLink
          v-for="item in projectCards"
          :key="item.repo"
          class="project-card"
          :to="cardHref(item.repo)"
          :title="item.spendTitle || undefined"
        >
          <div class="pc-head">
            <span class="pc-name">{{ item.repo }}</span>
            <span class="pc-go" aria-hidden="true">→</span>
          </div>
          <div class="pc-spend">{{ item.spend }}</div>
          <div class="pc-row"><span>{{ tasksKpiText }}</span><span class="mono">{{ int(item.tasks) }}</span></div>
          <div class="pc-row"><span>{{ perMergeText }}</span><span class="mono">{{ item.perMerge }}</span></div>
          <div class="pc-row">
            <span>{{ pricedKpiText }}</span>
            <span class="mono">{{ int(item.priced) }} / {{ int(item.tasks) }}</span>
          </div>
          <div v-if="item.overheadCompact" class="pc-row dim">
            <span>{{ overheadLabelText }}</span>
            <span class="mono">{{ item.overheadCompact }}</span>
          </div>
          <div class="pc-row dim">
            <span>{{ item.specsInfo }}</span>
            <span class="mono">{{ item.tokens === null ? DASH : compactNum(item.tokens) }}</span>
          </div>
        </RouterLink>
      </div>
      <p v-else class="empty-cell">{{ projectsEmptyText }}</p>
    </div>

    <!-- The detail: a repo the ledger knows. -->
    <div v-else data-project-detail>
      <div class="project-head">
        <RouterLink class="back-link" to="/projects">{{ backText }}</RouterLink>
        <span class="muted" data-project-meta>{{ metaText }}</span>
      </div>
      <h2 class="project-title" data-project-title>{{ project.repo }}</h2>

      <!-- The deep route's destination: one spec's card, above the fold. -->
      <section v-if="specName" class="panel spec-card" data-spec-card>
        <header class="panel-head">
          <h2>{{ specCardHeadText }}</h2>
          <span class="head-right muted mono" data-spec-card-name>{{ specCard.name }}</span>
        </header>
        <template v-if="specCard.onDisk">
          <div class="spec-card__facts">
            <span class="spec-card__fact" :title="colProgressText">
              <span class="dim">{{ colProgressText }}:</span>
              <span class="mono" :class="{ strong: (specCard.inProgress ?? 0) > 0 }">
                {{ int(specCard.done) }}/{{ int(specCard.total) }}
              </span>
            </span>
            <span class="spec-card__fact" :title="colModeText">
              <span class="dim">{{ colModeText }}:</span>
              <span class="mono">{{ specCard.mode === null ? DASH : specCard.mode }}</span>
            </span>
            <span class="spec-card__fact" :title="colMtimeText">
              <span class="dim">{{ colMtimeText }}:</span>
              <span class="mono">{{ specCard.mtime }}</span>
            </span>
          </div>
          <div v-if="specCard.markers.length" class="spec-markers">
            <span
              v-for="marker in specCard.markers"
              :key="marker.text"
              class="spec-marker"
              :class="marker.cls"
            >{{ marker.text }}</span>
          </div>
          <table v-if="specCard.money" class="spec-card__money">
            <tbody>
              <tr>
                <td class="dim">{{ colTasksText }}</td>
                <td class="num">{{ int(specCard.money.tasks) }}</td>
                <td class="dim">{{ colMergedText }}</td>
                <td class="num">{{ int(specCard.money.merged) }}</td>
                <td class="dim">{{ colPricedText }}</td>
                <td class="num" :class="{ dim: !((specCard.money.priced ?? 0) > 0) }">{{ int(specCard.money.priced) }}</td>
                <td class="dim">{{ colSpentText }}</td>
                <td class="num" :class="{ dim: specCard.money.costRub === null }" :title="specCard.money.spentTitle">
                  {{ specCard.money.costRub === null ? DASH : moneyCell(specCard.money.costRub) }}
                </td>
                <td class="dim">{{ colTokensText }}</td>
                <td class="num dim">{{ specCard.money.tokens === null ? DASH : compactNum(specCard.money.tokens) }}</td>
              </tr>
            </tbody>
          </table>
        </template>
        <p v-else class="empty-cell">{{ specCardNotFoundText }}</p>
      </section>

      <div class="kpi-grid kpi-grid-4" data-project-kpis>
        <div v-for="card in kpiCards" :key="card.label" class="kpi" data-status="neutral" :title="card.valueTitle ?? undefined">
          <div class="kpi-head"><span class="kpi-label">{{ card.label }}</span></div>
          <div class="kpi-value">{{ card.value }}<small v-if="card.unit">{{ card.unit }}</small></div>
          <div class="kpi-sub">{{ card.sub }}</div>
        </div>
      </div>
      <p v-if="overheadLineText" class="project-overhead" :class="{ dim: overheadIsQuiet }" :title="overheadTitle ?? undefined" data-project-overhead>
        {{ overheadLineText }}
      </p>

      <section class="panel">
        <header class="panel-head">
          <h2>{{ specsHeadText }}</h2>
          <span v-if="specRows.length" class="muted" data-project-specs-count>{{ projectSpecsCountText }}</span>
        </header>
        <div v-if="specRows.length" class="table-wrap" data-project-specs>
          <table>
            <thead>
              <tr>
                <th>{{ colSpecText }}</th>
                <th class="num">{{ colTasksText }}</th>
                <th class="num">{{ colMergedText }}</th>
                <th class="num">{{ colPricedText }}</th>
                <th class="num">{{ colSpentText }}</th>
                <th class="num">{{ colPerMergeText }}</th>
                <template v-if="budgetColumns">
                  <th class="num">{{ colFullPriceText }}</th>
                  <th class="num">{{ colConductorText }}</th>
                  <th class="num">{{ colCreditsText }}</th>
                </template>
                <th class="num">{{ colTokensText }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in specRows" :key="row.name">
                <td class="strong">{{ row.name }}</td>
                <td class="num">{{ int(row.tasks) }}</td>
                <td class="num">{{ int(row.merged) }}</td>
                <td class="num" :class="{ dim: !((row.priced ?? 0) > 0) }">{{ int(row.priced) }}</td>
                <td class="num" :class="{ dim: row.spent === null }" :title="row.spentTitle ?? undefined">
                  {{ row.spent === null ? DASH : row.spent }}
                </td>
                <td class="num" :class="{ dim: row.perMerge === null }">{{ row.perMerge === null ? DASH : row.perMerge }}</td>
                <template v-if="budgetColumns">
                  <td
                    class="num"
                    :class="{ dim: row.budget === null || row.budget.total === null }"
                    :title="row.budget?.totalTitle ?? undefined"
                    data-budget-total
                  >
                    {{ row.budget?.total ?? DASH }}
                  </td>
                  <td
                    class="num"
                    :class="{ dim: row.budget === null || row.budget.conductorQuiet }"
                    :title="row.budget?.conductorTitle ?? undefined"
                    data-budget-conductor
                  >
                    {{ row.budget?.conductor ?? DASH }}
                    <span
                      v-if="row.budget?.loopTitle"
                      class="spec-marker loop"
                      :title="row.budget.loopTitle"
                      data-budget-loop
                    >{{ loopBadgeText }}</span>
                  </td>
                  <td class="num" :class="{ dim: row.budget === null || row.budget.credits === null }" data-budget-credits>
                    {{ row.budget?.credits ?? DASH }}
                  </td>
                </template>
                <td class="num dim">{{ row.tokens === null ? DASH : compactNum(row.tokens) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="empty-cell">{{ specsEmptyText }}</p>
      </section>

      <section v-if="diskRows.length" class="panel">
        <header class="panel-head">
          <h2>{{ specsDiskHeadText }}</h2>
          <span class="muted" data-project-specs-disk-count>{{ specsDiskCountText }}</span>
        </header>
        <div class="table-wrap" data-project-specs-disk>
          <table>
            <thead>
              <tr>
                <th>{{ colSpecText }}</th>
                <th class="num">{{ colProgressText }}</th>
                <th>{{ colModeText }}</th>
                <th>{{ colMtimeText }}</th>
                <th>{{ colStatusText }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in diskRows" :key="row.spec">
                <td class="strong">{{ row.spec }}</td>
                <td class="num">
                  <span :class="{ strong: row.inProgress > 0 }">{{ int(row.done) }}/{{ int(row.total) }}</span>
                </td>
                <td>{{ row.mode === null ? DASH : row.mode }}</td>
                <td class="mono dim">{{ row.mtime }}</td>
                <td>
                  <div v-if="row.markers.length" class="spec-markers">
                    <span
                      v-for="marker in row.markers"
                      :key="marker.text"
                      class="spec-marker"
                      :class="marker.cls"
                    >{{ marker.text }}</span>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <ProjectChart
        :rows="projectRows"
        :repo="projectRepo"
        :merged="projectMerged"
        :tasks="projectTasks"
        :size="chartSize"
      />
    </div>
  </template>
</template>

<script setup lang="ts">
// Like the Money page: pure function of the store, every block through the
// guards, derived fields in view rows and never written back into `ledger[]`.
// The one addition is the route: the repo (and the spec inside it) arrive as
// one param, because all three addresses share a single route record.
import { computed } from "vue";
import { useRoute } from "vue-router";

import { useAppState, asArray, asNumber, isVolatile } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { compactNum, DASH, int, money, moneyCell, num } from "@/shared/lib";
import type { ChartSize } from "@/shared/ui/chart";
import { ProjectChart } from "@/widgets/money-charts";

export interface ProjectsPageProps {
  /** Fixed chart dimensions for jsdom tests; production follows the layout. */
  chartSize?: ChartSize;
}

const props = defineProps<ProjectsPageProps>();

const board = useAppState();
const route = useRoute();

/** A payload block as a record, or `null` for every other shape. */
function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A whole number, or `null`; counts print through `int`, which dashes nulls. */
function count(value: unknown): number | null {
  return asNumber(value);
}

/*
 * The page is on `/api/live` (live-dashboard task 15): every figure it prints
 * comes from one of the three blocks its slice declares, and a path is read
 * only when the block whose `carries` names it has arrived - `store.has`, not
 * `store.data !== null`. A block that has not reached the client leaves its
 * section in the empty state it always had on a board without the figure,
 * never a sibling block's number standing in for it.
 */

/** The block that carries `summary.projects` and `summary.specs`. */
const PROJECTS_BLOCK = "projects.list";
/** The block that carries `summary.specsOnDisk`. */
const SPECS_ON_DISK_BLOCK = "overview.specs";
/** The block that carries the top-level `ledger`. */
const LEDGER_BLOCK = "tasks.rows";
/** The block that carries `summary.specBudget`: the full price of each spec. */
const BUDGET_BLOCK = "budget.summary";

const summary = computed(() => asRecord(board.data?.["summary"]));

/** Whether the named block has arrived (boot or live) - requirement 5.9. */
const projectsCarried = computed(() => board.has([PROJECTS_BLOCK]));
const diskCarried = computed(() => board.has([SPECS_ON_DISK_BLOCK]));
const ledgerCarried = computed(() => board.has([LEDGER_BLOCK]));
const budgetCarried = computed(() => board.has([BUDGET_BLOCK]));

/** Nothing this page owns has arrived yet: the quiet first-paint state. */
const pending = computed(() => !projectsCarried.value);
const pendingText = computed(() => t("page.projects.pending"));

/* ------------------------------------------------------------------ *
 * The address: `/projects`, `/projects/<repo>`, `/projects/<repo>/spec/<name>`. *
 * ------------------------------------------------------------------ */

/** The whole tail the route's single param carries, decoded by the router. */
const repoParam = computed(() => {
  const value = route.params.repo;
  if (Array.isArray(value)) return value[0] ?? "";
  return typeof value === "string" ? value : "";
});

/** `demo-showcase/spec/demo-green` -> repo `demo-showcase`, spec `demo-green`. */
const repoName = computed(() => {
  const tail = repoParam.value;
  const cut = tail.indexOf("/spec/");
  return cut === -1 ? tail : tail.slice(0, cut);
});

const specName = computed(() => {
  const tail = repoParam.value;
  const cut = tail.indexOf("/spec/");
  return cut === -1 ? null : tail.slice(cut + "/spec/".length);
});

/* --------------------------------------------- *
 * The projects index.                            *
 * --------------------------------------------- */

interface ProjectCard {
  repo: string;
  spend: string;
  spendTitle: string;
  tasks: number | null;
  perMerge: string;
  priced: number | null;
  overheadCompact: string | null;
  specsInfo: string;
  tokens: number | null;
}

/** The project records, in the payload's own order. */
const projects = computed<Array<Record<string, unknown>>>(() =>
  !projectsCarried.value
    ? []
    : asArray(summary.value?.["projects"]).flatMap((raw) => {
        const record = asRecord(raw);
        return record !== null && typeof record["repo"] === "string" ? [record] : [];
      }),
);

/** The project the address names, or `null` when the ledger does not know it. */
const project = computed<Record<string, unknown> | null>(() => {
  const repo = repoName.value;
  if (repo === "") return null;
  return projects.value.find((item) => item["repo"] === repo) ?? null;
});

/** The project's own fields the chart's caption and accessible name read. */
const projectRepo = computed(() => String(project.value?.["repo"] ?? DASH));
const projectMerged = computed(() => asNumber(project.value?.["merged"]));
const projectTasks = computed(() => asNumber(project.value?.["tasks"]));

/** The index card's spend line and its tooltip, the legacy's two-rule read. */
function cardSpend(item: Record<string, unknown>): { spend: string; title: string } {
  const total = asNumber(item["totalRub"]);
  const cost = asNumber(item["costRub"]);
  const credits = asNumber(item["creditsRub"]);
  const overheadRub = asNumber(item["overheadRub"]);
  if (total !== null) {
    const parts = [
      cost !== null ? `OpenCode ${moneyCell(cost)} ${t("unit.rub")}` : `OpenCode ${t("money.notMeasured")}`,
      overheadRub !== null
        ? `${t("projects.overheadLabel")} ${moneyCell(overheadRub)} ${t("unit.rub")}`
        : `${t("projects.overheadLabel")} ${t("money.notMeasured")}`,
      credits !== null ? `Kiro \u2248 ${moneyCell(credits)} ${t("unit.rub")}` : `Kiro ${t("money.notMeasured")}`,
    ];
    return { spend: `\u2248 ${moneyCell(total)} ${t("unit.rub")}`, title: parts.join(" \u00b7 ") };
  }
  if (cost !== null) return { spend: `${moneyCell(cost)} ${t("unit.rub")}`, title: "" };
  return { spend: DASH, title: "" };
}

/** This repo's specs on disk, for the card's "(n not dispatched)" note. */
function diskItemsOf(repo: string): unknown[] {
  if (!diskCarried.value) return [];
  const items = asArray(asRecord(summary.value?.["specsOnDisk"])?.["items"]);
  return items.filter((raw) => asRecord(raw)?.["repo"] === repo);
}

/** The card's spec note: the count, with the undispatched ones called out. */
function specsInfoOf(repo: string): string {
  const items = diskItemsOf(repo);
  const undispatched = items.filter((raw) => asRecord(raw)?.["dispatched"] !== true).length;
  return items.length > 0 && undispatched > 0
    ? ` (${undispatched} ${t("projects.specNotDispatched").toLowerCase()})`
    : items.length > 0
      ? ` (${items.length})`
      : "";
}

const projectCards = computed<ProjectCard[]>(() =>
  projects.value.flatMap((item) => {
    const repo = String(item["repo"] ?? DASH);
    const spend = cardSpend(item);
    const perMerged = asNumber(item["perMergedRub"]);
    const credits = asNumber(item["creditsRub"]);
    const overheadRub = asNumber(item["overheadRub"]);
    const overheadCredits = asNumber(item["overheadCredits"]);
    const tokens = asNumber(item["tokens"]);
    return [
      {
        repo,
        spend: spend.spend,
        spendTitle: spend.title,
        tasks: count(item["tasks"]),
        perMerge:
          perMerged === null
            ? DASH
            : credits !== null
              ? `\u2248 ${moneyCell(perMerged)} ${t("unit.rub")}`
              : `${moneyCell(perMerged)} ${t("unit.rub")}`,
        priced: count(item["priced"]),
        overheadCompact:
          overheadRub !== null || overheadCredits !== null
            ? overheadRub !== null
              ? `${moneyCell(overheadRub)} ${t("unit.rub")}`
              : `${num(overheadCredits, 2)} ${t("unit.credits")}`
            : null,
        specsInfo: `${t("projects.specsCount", { n: int(count(item["specs"])) })}${specsInfoOf(repo)}`,
        tokens,
      },
    ];
  }),
);

/** The link to a project's page, percent-encoded as the legacy links were. */
function cardHref(repo: string): string {
  return `/projects/${encodeURIComponent(repo)}`;
}

const captionText = computed(() => t("projects.caption"));
const projectsEmptyText = computed(() => t("projects.empty"));
const missingText = computed(() => t("projects.missing", { repo: repoName.value }));
const tasksKpiText = computed(() => t("projects.tasksKpi"));
const perMergeText = computed(() => t("projects.perMerge"));
const pricedKpiText = computed(() => t("projects.pricedKpi"));
const overheadLabelText = computed(() => t("projects.overheadLabel"));

/* --------------------------------------------- *
 * The spec card the deep route opens.            *
 * --------------------------------------------- */

interface SpecMarker {
  text: string;
  cls: string;
}

interface SpecCardMoney {
  tasks: number | null;
  merged: number | null;
  priced: number | null;
  costRub: number | null;
  spentTitle: string;
  tokens: number | null;
}

interface SpecCard {
  name: string;
  onDisk: boolean;
  done: number | null;
  total: number | null;
  inProgress: number | null;
  mode: string | null;
  /** The day stamp or the dash: a `<volatile>` mtime is not a date. */
  mtime: string;
  markers: SpecMarker[];
  money: SpecCardMoney | null;
}

/** The disk-spec markers, in the legacy order; unknown states say nothing. */
function markersOf(item: Record<string, unknown>): SpecMarker[] {
  const markers: SpecMarker[] = [];
  if (item["dispatched"] !== true) markers.push({ text: t("projects.specNotDispatched"), cls: "not-dispatched" });
  if (item["stale"] === true) markers.push({ text: t("projects.specStale"), cls: "stale" });
  if ((asNumber(item["inProgress"]) ?? 0) > 0) {
    markers.push({ text: t("projects.specInProgress"), cls: "in-progress" });
  }
  return markers;
}

/** `YYYY-MM-DD` of the stamp, or the dash; never a slice of the sentinel. */
function dayOf(value: unknown): string {
  if (typeof value !== "string" || isVolatile(value) || value === "") return DASH;
  const day = value.slice(0, 10);
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : DASH;
}

const specCard = computed<SpecCard>(() => {
  const name = specName.value ?? "";
  // The card renders only inside a detail view, where the project was found
  // by this very repo name - so the name is the disk items' repo too.
  const disk = diskItemsOf(repoName.value).find(
    (raw) => asRecord(raw)?.["spec"] === name,
  );
  const ledgerSpec = projectsCarried.value
    ? asArray(summary.value?.["specs"]).find(
        (raw) => asRecord(raw)?.["name"] === name && asRecord(raw)?.["repo"] === repoName.value,
      )
    : undefined;
  if (disk === undefined) {
    return {
      name,
      onDisk: false,
      done: null,
      total: null,
      inProgress: null,
      mode: null,
      mtime: DASH,
      markers: [],
      money: null,
    };
  }
  const spec = asRecord(disk)!;
  const costRub = ledgerSpec !== undefined ? asNumber(asRecord(ledgerSpec)?.["costRub"]) : null;
  return {
    name,
    onDisk: true,
    done: count(spec["done"]),
    total: count(spec["total"]),
    inProgress: count(spec["inProgress"]),
    mode: typeof spec["mode"] === "string" && spec["mode"] !== "" ? spec["mode"] : null,
    mtime: dayOf(spec["mtime"]),
    markers: markersOf(spec),
    money:
      ledgerSpec !== undefined
        ? {
            tasks: asNumber(asRecord(ledgerSpec)?.["tasks"]),
            merged: asNumber(asRecord(ledgerSpec)?.["merged"]),
            priced: asNumber(asRecord(ledgerSpec)?.["priced"]),
            costRub,
            spentTitle: costRub === null ? t("value.notPriced") : money(costRub),
            tokens: asNumber(asRecord(ledgerSpec)?.["tokens"]),
          }
        : null,
  };
});

const specCardHeadText = computed(() => t("projects.specCardHead"));
const specCardNotFoundText = computed(() => t("projects.specNotFound", { name: specName.value ?? DASH }));
const colSpecText = computed(() => t("projects.colSpec"));
const colTasksText = computed(() => t("money.colTasks"));
const colMergedText = computed(() => t("money.colMerged"));
const colPricedText = computed(() => t("money.colPricedShort"));
const colSpentText = computed(() => t("projects.colSpent"));
const colTokensText = computed(() => t("money.colTokensShort"));
const colProgressText = computed(() => t("projects.colProgress"));
const colModeText = computed(() => t("projects.colMode"));
const colMtimeText = computed(() => t("projects.colMtime"));
const colStatusText = computed(() => t("projects.colStatus"));
const colPerMergeText = computed(() => t("money.colPerMergeShort"));
const colFullPriceText = computed(() => t("projects.colFullPrice"));
const colConductorText = computed(() => t("projects.colConductor"));
const colCreditsText = computed(() => t("projects.colCredits"));
const loopBadgeText = computed(() => t("projects.loopBadge"));

/* --------------------------------------------- *
 * The project detail.                            *
 * --------------------------------------------- */

interface KpiCard {
  label: string;
  value: string;
  unit: string | null;
  sub: string;
  valueTitle: string | null;
}

/** The four cards, ported from `projectTotals` with its two-rule spend read. */
const kpiCards = computed<KpiCard[]>(() => {
  const item = project.value ?? {};
  const total = asNumber(item["totalRub"]);
  const cost = asNumber(item["costRub"]);
  const credits = asNumber(item["creditsRub"]);
  const perMerged = asNumber(item["perMergedRub"]);
  let spend: string | null = null;
  let spendTitle: string | null = null;
  if (total !== null) {
    spend = `\u2248 ${moneyCell(total)}`;
    const parts: string[] = [];
    if (cost !== null) parts.push(`OpenCode ${moneyCell(cost)} \u20bd`);
    if (credits !== null) parts.push(`Kiro \u2248 ${moneyCell(credits)} \u20bd`);
    spendTitle = parts.join(" \u00b7 ");
  } else if (cost !== null) {
    spend = moneyCell(cost);
  }
  return [
    {
      label: t("projects.total"),
      value: spend === null ? DASH : spend,
      unit: spend === null ? null : t("unit.rub"),
      sub: t("projects.totalSubOne", { specs: int(count(item["specs"])) }),
      valueTitle: spendTitle,
    },
    {
      label: t("projects.perMerge"),
      value: perMerged === null ? DASH : credits !== null ? `\u2248 ${moneyCell(perMerged)}` : moneyCell(perMerged),
      unit: perMerged === null ? null : t("unit.rub"),
      sub: t("projects.perMergeSub", { n: int(count(item["pricedMerged"])) }),
      valueTitle: perMerged === null ? t("money.notMeasured") : t("overview.perMergeTitle"),
    },
    {
      label: t("projects.tasksKpi"),
      value: int(count(item["tasks"])),
      unit: null,
      sub: t("projects.tasksSub", { merged: int(count(item["merged"])), specs: int(count(item["specs"])) }),
      valueTitle: null,
    },
    {
      label: t("projects.pricedKpi"),
      value: int(count(item["priced"])),
      unit: null,
      sub: t("projects.pricedSub", { priced: int(count(item["priced"])), tasks: int(count(item["tasks"])) }),
      valueTitle: null,
    },
  ];
});

/** The overhead line, ported from `projectOverheadLine`. */
const overheadLineText = computed(() => {
  const item = project.value ?? {};
  const sessions = count(item["overheadSessions"]);
  const rub = asNumber(item["overheadRub"]);
  const credits = asNumber(item["overheadCredits"]);
  if (sessions === null && rub === null && credits === null) {
    return t("projects.overheadNoData");
  }
  const parts: string[] = [];
  if (rub !== null) parts.push(`${moneyCell(rub)} ${t("unit.rub")}`);
  if (credits !== null) parts.push(`${num(credits, 2)} ${t("unit.credits")}`);
  if (sessions !== null) parts.push(`${int(sessions)} ${t("projects.sessions")}`);
  return `${t("projects.overheadLabel")}: ${parts.join(" \u00b7 ")}`;
});

/** The no-data overhead line is quiet, exactly as the legacy rendered it. */
const overheadIsQuiet = computed(() => overheadLineText.value === t("projects.overheadNoData"));

const overheadTitle = computed(() => {
  const item = project.value ?? {};
  const sessions = count(item["overheadSessions"]);
  if (sessions === null) return null;
  return t("projects.overheadTitle", {
    priced: int(count(item["overheadPricedSessions"])),
    sessions: int(sessions),
  });
});

const metaText = computed(() => {
  const item = project.value ?? {};
  return t("projects.meta", {
    tasks: int(count(item["tasks"])),
    merged: int(count(item["merged"])),
    specs: int(count(item["specs"])),
  });
});

const backText = computed(() => t("projects.back"));
const specsHeadText = computed(() => t("projects.specsHead"));
const specsDiskHeadText = computed(() => t("projects.specsDiskHead"));
const specsEmptyText = computed(() => t("projects.specsEmpty"));

/** The specs in the ledger for this repo, the legacy `projectSpecs(repo)`. */
interface SpecRow {
  name: string;
  tasks: number | null;
  merged: number | null;
  priced: number | null;
  spent: string | null;
  spentTitle: string | null;
  perMerge: string | null;
  tokens: number | null;
  budget: SpecBudgetCells | null;
}

/** The three `budget.summary` cells of one spec row, already formatted. */
interface SpecBudgetCells {
  total: string | null;
  totalTitle: string;
  conductor: string;
  conductorQuiet: boolean;
  conductorTitle: string;
  credits: string | null;
  loopTitle: string | null;
}

/** The join key of `budget.summary`: the server lowers both halves. */
function budgetKey(repo: unknown, spec: unknown): string {
  return `${String(repo ?? "").trim().toLowerCase()}\u0000${String(spec ?? "").trim().toLowerCase()}`;
}

/** This block's items by `(repo, spec)`; empty until the block has arrived. */
const budgetItems = computed<Map<string, Record<string, unknown>>>(() => {
  const items = new Map<string, Record<string, unknown>>();
  if (!budgetCarried.value) return items;
  for (const raw of asArray(asRecord(summary.value?.["specBudget"])?.["items"])) {
    const item = asRecord(raw);
    if (item !== null) items.set(budgetKey(item["repo"], item["spec"]), item);
  }
  return items;
});

/** `2026-11-27T21:30:36Z` -> `2026-11-27 21:30`; anything else is the dash. */
function stampOf(value: unknown): string {
  if (typeof value !== "string" || isVolatile(value)) return DASH;
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})/.exec(value);
  return match === null ? DASH : `${match[1]} ${match[2]}`;
}

/** A ruble figure, or the dash for a `null`: unknown is never printed as 0. */
function rubOrDash(value: number | null): string {
  return value === null ? DASH : `${moneyCell(value)} ${t("unit.rub")}`;
}

function budgetCellsOf(item: Record<string, unknown>): SpecBudgetCells {
  const total = asNumber(item["totalRub"]);
  const tasks = asNumber(item["tasksRub"]);
  const credits = asNumber(item["tasksCreditsRub"]);
  const conductor = asNumber(item["conductorRub"]);
  const perMerge = asNumber(item["perMergeRub"]);
  const gates = asNumber(item["gates"]);
  const status = item["conductorStatus"];
  const provenance = asRecord(item["provenance"]) ?? {};
  const source = (key: string): string => String(provenance[key] ?? DASH);
  const since = stampOf(item["runningSince"]);
  const complete = item["totalComplete"] === true;

  let conductorText: string;
  let conductorQuiet = false;
  let window: string;
  if (status === "running") {
    conductorText = t("projects.conductorRunning", { since });
    window = t("projects.conductorWindowOpen", { since });
  } else {
    window = t("projects.conductorWindowClosed", { source: source("conductor") });
    if (status === "unmarked") {
      conductorText = t("projects.conductorUnmarked");
      conductorQuiet = true;
      window = t("projects.conductorWindowNone", { source: source("conductor") });
    } else if (status === "unknown") {
      conductorText = t("projects.conductorUnknown");
      conductorQuiet = true;
    } else if (status === "partial") {
      conductorText = `${rubOrDash(conductor)} \u00b7 ${t("projects.conductorPartial")}`;
    } else {
      conductorText = rubOrDash(conductor);
      conductorQuiet = conductor === null;
    }
  }

  const parts = t("projects.totalParts", {
    tasks: rubOrDash(tasks),
    tasksSource: source("tasks"),
    credits: rubOrDash(credits),
    creditsSource: source("credits"),
    conductor: rubOrDash(conductor),
    conductorSource: source("conductor"),
  });
  const perMergeLine = perMerge === null ? DASH : t("projects.totalPerMerge", { n: moneyCell(perMerge) });
  const totalTitle = [complete ? null : t("projects.totalIncomplete"), parts, perMergeLine]
    .filter((line): line is string => line !== null)
    .join("\n");

  return {
    total: total === null ? null : `${complete ? "" : "\u2265 "}${moneyCell(total)} ${t("unit.rub")}`,
    totalTitle,
    conductor: conductorText,
    conductorQuiet,
    conductorTitle: `${t("projects.conductorWindow", { window })}${
      conductor === null ? "" : ` \u00b7 ${rubOrDash(conductor)}`
    }`,
    credits: credits === null ? null : `\u2248 ${moneyCell(credits)} ${t("unit.rub")}`,
    loopTitle: gates !== null && gates > 3 ? t("projects.loopBadgeTitle", { n: int(gates) }) : null,
  };
}

/** The budget columns exist only when at least one spec of this repo has a row. */
const budgetColumns = computed(() => specRows.value.some((row) => row.budget !== null));

const specRows = computed<SpecRow[]>(() => {
  const repo = repoName.value;
  if (!projectsCarried.value) return [];
  return asArray(summary.value?.["specs"]).flatMap((raw) => {
    const spec = asRecord(raw);
    if (spec === null || spec["repo"] !== repo) return [];
    const total = asNumber(spec["totalRub"]);
    const cost = asNumber(spec["costRub"]);
    const credits = asNumber(spec["creditsRub"]);
    const perMerged = asNumber(spec["perMergedRub"]);
    let spent: string | null;
    let spentTitle: string | null;
    if (total !== null) {
      spent = `\u2248 ${moneyCell(total)}`;
      const parts: string[] = [];
      if (cost !== null) parts.push(`OpenCode ${moneyCell(cost)} \u20bd`);
      if (credits !== null) parts.push(`Kiro \u2248 ${moneyCell(credits)} \u20bd`);
      spentTitle = parts.join(" \u00b7 ");
    } else if (cost !== null) {
      spent = moneyCell(cost);
      spentTitle = "";
    } else {
      spent = null;
      spentTitle = "";
    }
    return [
      {
        name: String(spec["name"] ?? t("money.noSpec")),
        tasks: asNumber(spec["tasks"]),
        merged: asNumber(spec["merged"]),
        priced: asNumber(spec["priced"]),
        spent,
        spentTitle: spentTitle === "" ? null : spentTitle,
        perMerge:
          perMerged === null
            ? null
            : credits !== null
              ? `\u2248 ${moneyCell(perMerged)}`
              : moneyCell(perMerged),
        tokens: asNumber(spec["tokens"]),
        budget: (() => {
          const item = budgetItems.value.get(budgetKey(spec["repo"], spec["name"]));
          return item === undefined ? null : budgetCellsOf(item);
        })(),
      },
    ];
  });
});

const projectSpecsCountText = computed(() =>
  t("projects.specsCount", { n: int(specRows.value.length) }),
);

/** The specs on disk for this repo, with the volatile fields read as absent. */
interface DiskRow {
  spec: string;
  done: number | null;
  total: number | null;
  inProgress: number;
  mode: string | null;
  mtime: string;
  markers: SpecMarker[];
}

const diskRows = computed<DiskRow[]>(() =>
  diskItemsOf(String(project.value?.["repo"] ?? repoName.value)).flatMap((raw) => {
    const spec = asRecord(raw);
    if (spec === null) return [];
    return [
      {
        spec: String(spec["spec"] ?? DASH),
        done: count(spec["done"]),
        total: count(spec["total"]),
        inProgress: count(spec["inProgress"]) ?? 0,
        mode: typeof spec["mode"] === "string" && spec["mode"] !== "" ? spec["mode"] : null,
        mtime: dayOf(spec["mtime"]),
        markers: markersOf(spec),
      },
    ];
  }),
);

const specsDiskCountText = computed(() => t("projects.specsCount", { n: int(diskRows.value.length) }));

/** This repo's ledger rows, for the chart; the payload itself is untouched. */
const projectRows = computed(() => {
  if (!ledgerCarried.value) return [];
  const repo = repoName.value;
  return asArray(board.data?.["ledger"]).filter((raw) => asRecord(raw)?.["repo"] === repo);
});
</script>

<style scoped>
/* The index cards and the detail chrome, ported from the legacy `styles.css`
   (the incumbent visual system) so the page is self-sufficient when the
   legacy stylesheet goes away (task 23). Same names, same values; the hover
   states are pointer-gated and the transition rides the shared tokens. */
.projects-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 12px;
  margin-top: 10px;
}

.project-card {
  display: block;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 14px 16px;
  color: var(--text);
  text-decoration: none;
  box-shadow: var(--lift);
  transition: border-color var(--dur-fast) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .project-card:hover { border-color: var(--line-2); background: var(--panel-2); }
}

.project-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* The shell turns its own colour transitions off under reduced motion
   (`base.css`); the page's one transition follows the same rule. */
@media (prefers-reduced-motion: reduce) {
  .project-card { transition: none; }
}

.pc-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.pc-name { font-weight: 600; }
.pc-go { color: var(--muted); }

.pc-spend {
  font-family: var(--mono);
  font-size: 22px;
  letter-spacing: -0.02em;
  margin: 6px 0 10px;
}

.pc-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
  color: var(--muted);
  padding: 3px 0;
  border-top: 1px solid var(--line-soft);
}

.pc-row .mono { color: var(--text); }
.pc-row.dim .mono { color: var(--muted); }

.project-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 4px;
}

.back-link { color: var(--accent); text-decoration: none; font-size: 12.5px; }
.back-link:hover { text-decoration: underline; }

.project-title {
  font-size: 18px;
  letter-spacing: -0.01em;
  color: var(--text);
  margin: 2px 0 12px;
  text-transform: none;
}

.spec-markers { display: inline-flex; gap: 6px; flex-wrap: wrap; }
.spec-marker { font-size: 11px; color: var(--muted); }
.spec-marker.not-dispatched { color: var(--yellow); }
.spec-marker.stale { color: var(--warn); }
.spec-marker.in-progress { color: var(--accent); }
.spec-marker.loop { color: var(--warn); margin-left: 6px; white-space: nowrap; }

.spec-card__facts { display: flex; flex-wrap: wrap; gap: 6px 18px; margin-bottom: 8px; }
.spec-card__fact { font-size: 12.5px; }
.spec-card__money { margin-top: 8px; }

.project-overhead { margin: 0 0 14px; font-size: 12.5px; }

/* The KPI cards, ported from the legacy `styles.css` - the same block the
   Money page carries, because a shared component is not this task's to add. */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 8px;
}

@media (max-width: 1080px) {
  .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

.kpi-grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }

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
</style>
