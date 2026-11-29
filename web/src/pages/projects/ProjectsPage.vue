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
    <div v-if="!isDetail" data-projects-index>
      <p v-if="repoName" class="caption" data-projects-missing>{{ missingText }}</p>
      <!-- The order is stated, not offered: R10.1 fixes one order, so a control
           that cannot change anything would be a lie. The sentence is a `p`,
           which is also what the owner test binds to. -->
      <div class="projects-index__head">
        <p class="caption">{{ captionText }}</p>
        <p v-if="projects.length" class="projects-sort" data-projects-sort>{{ sortText }}</p>
      </div>
      <div v-if="projects.length" class="projects-grid" data-projects-grid>
        <RouterLink
          v-for="item in projectCards"
          :key="item.repo"
          class="project-card"
          :to="cardHref(item.repo)"
          :title="item.spendTitle || undefined"
          data-project-card
        >
          <div class="pc-head">
            <span class="pc-name">{{ item.repo }}</span>
            <span class="pc-go" aria-hidden="true">→</span>
          </div>
          <!-- The one big figure of the card: the same `totalRub` that decides
               the order above, so the reader can see the rule working. -->
          <div class="pc-spend">{{ item.spend }}</div>
          <div class="pc-row"><span>{{ tasksKpiText }}</span><span class="mono">{{ int(item.tasks) }}</span></div>
          <div class="pc-row"><span>{{ perMergeText }}</span><span class="mono">{{ item.perMerge }}</span></div>
          <div class="pc-row">
            <span>{{ pricedKpiText }}</span>
            <span class="mono">{{ int(item.priced) }} / {{ int(item.tasks) }}</span>
          </div>
          <div class="pc-row">
            <span>{{ overheadLabelText }}</span>
            <span class="mono" :class="{ dim: item.overheadCompact === null }">
              {{ item.overheadCompact ?? DASH }}
            </span>
          </div>
          <div class="pc-row pc-row--note"><span>{{ item.specsInfo }}</span></div>
          <div class="pc-row">
            <span>{{ tokensLabelText }}</span>
            <span class="mono">{{ item.tokens === null ? DASH : compactNum(item.tokens) }}</span>
          </div>
        </RouterLink>
      </div>
      <p v-else class="empty-cell">{{ projectsEmptyText }}</p>
      <BlockError v-if="projectsFailure !== null" :code="projectsFailure" />
    </div>

    <!-- The detail: a repo the ledger knows. -->
    <div v-else data-project-detail>
      <div class="project-head">
        <RouterLink class="back-link" to="/projects">{{ backText }}</RouterLink>
        <span class="muted" data-project-meta>{{ metaText }}</span>
      </div>
      <h2 class="project-title" data-project-title>{{ projectTitle }}</h2>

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
          <div v-if="specCard.money" class="spec-card__money-wrap">
            <table class="spec-card__money">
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
          </div>
          <!-- The three cells the seven-column table moved out of it (R10.4);
               this card is the "always expanded" row for one spec, so it shows
               them without a click. Their own hooks, not the row's. -->
          <div v-if="specCard.budget" class="spec-card__budget">
            <span class="spec-card__budget-item">
              <span class="dim">{{ colFullPriceText }}</span>
              <span
                class="mono"
                :class="{ dim: specCard.budget.total === null }"
                :title="specCard.budget.totalTitle"
                data-spec-budget="total"
              >
                {{ specCard.budget.total ?? DASH }}
              </span>
            </span>
            <span class="spec-card__budget-item">
              <span class="dim">{{ colConductorText }}</span>
              <span
                class="mono"
                :class="{ dim: specCard.budget.conductorQuiet }"
                :title="specCard.budget.conductorTitle"
                data-spec-budget="conductor"
              >
                {{ specCard.budget.conductor }}
              </span>
            </span>
            <span class="spec-card__budget-item">
              <span class="dim">{{ colCreditsText }}</span>
              <span
                class="mono"
                :class="{ dim: specCard.budget.credits === null }"
                data-spec-budget="credits"
              >
                {{ specCard.budget.credits ?? DASH }}
              </span>
            </span>
          </div>
        </template>
        <p v-else class="empty-cell">{{ specCardNotFoundText }}</p>
        <BlockError v-if="specCardFailure !== null" :code="specCardFailure" />
      </section>

      <div class="kpi-grid kpi-grid-4" data-project-kpis>
        <div
          v-for="card in kpiCards"
          :key="card.label"
          class="kpi"
          :data-status="kpiStatus"
          :title="card.valueTitle ?? undefined"
        >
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
                <th class="num">{{ colTokensText }}</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="row in specRows" :key="row.name">
                <tr
                  class="spec-row"
                  :class="{ 'spec-row--open': isOpen(row) }"
                  :tabindex="row.budget === null ? undefined : 0"
                  :aria-expanded="row.budget === null ? undefined : isOpen(row) ? 'true' : 'false'"
                  @click="toggleRow(row)"
                  @keydown.enter.prevent="toggleRow(row)"
                  @keydown.space.prevent="toggleRow(row)"
                >
                  <td class="strong">{{ row.name }}</td>
                  <td class="num">{{ int(row.tasks) }}</td>
                  <td class="num">{{ int(row.merged) }}</td>
                  <td class="num" :class="{ dim: !((row.priced ?? 0) > 0) }">{{ int(row.priced) }}</td>
                  <td class="num" :class="{ dim: row.spent === null }" :title="row.spentTitle ?? undefined">
                    {{ row.spent === null ? DASH : row.spent }}
                  </td>
                  <td class="num" :class="{ dim: row.perMerge === null }">{{ row.perMerge === null ? DASH : row.perMerge }}</td>
                  <td class="num dim">{{ row.tokens === null ? DASH : compactNum(row.tokens) }}</td>
                </tr>
                <!-- The three budget cells that left the seven-column table
                     (R10.4). Instant `v-if`, no height animation: on a table of
                     forty rows an animated disclosure reads as trembling. -->
                <tr v-if="row.budget !== null && isOpen(row)" class="spec-row__detail">
                  <td colspan="7">
                    <div class="spec-row__budget">
                      <span class="spec-row__budget-cell">
                        <span class="spec-row__budget-label">{{ colFullPriceText }}</span>
                        <span
                          class="num"
                          :class="{ dim: row.budget.total === null }"
                          :title="row.budget.totalTitle"
                          data-budget-total
                        >{{ row.budget.total ?? DASH }}</span>
                      </span>
                      <span class="spec-row__budget-cell">
                        <span class="spec-row__budget-label">{{ colConductorText }}</span>
                        <span
                          class="num"
                          :class="{ dim: row.budget.conductorQuiet }"
                          :title="row.budget.conductorTitle"
                          data-budget-conductor
                        >
                          {{ row.budget.conductor }}
                          <span
                            v-if="row.budget.loopTitle"
                            class="spec-marker loop"
                            :title="row.budget.loopTitle"
                            data-budget-loop
                          >{{ loopBadgeText }}</span>
                        </span>
                      </span>
                      <span class="spec-row__budget-cell">
                        <span class="spec-row__budget-label">{{ colCreditsText }}</span>
                        <span
                          class="num"
                          :class="{ dim: row.budget.credits === null }"
                          data-budget-credits
                        >{{ row.budget.credits ?? DASH }}</span>
                      </span>
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
        <p v-else class="empty-cell">{{ specsEmptyText }}</p>
        <BlockError
          v-for="failure in specPanelFailures"
          :key="failure.block"
          :code="failure.code"
        />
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
        :unavailable="ledgerFailure !== null"
      />
    </div>
  </template>
</template>

<script setup lang="ts">
// Like the Money page: pure function of the store, every block through the
// guards, derived fields in view rows and never written back into `ledger[]`.
// The one addition is the route: the repo (and the spec inside it) arrive as
// one param, because all three addresses share a single route record.
import { computed, ref } from "vue";
import { useRoute } from "vue-router";

import { useAppState, asArray, asNumber, isVolatile } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { compactNum, DASH, int, money, moneyCell, num } from "@/shared/lib";
import type { ChartSize } from "@/shared/ui/chart";
import { BlockError } from "@/shared/ui/empty";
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

/**
 * The failure code of a block, or `null`. `blockError` knows a block that never
 * arrived as well as one that arrived and later failed, so a page can say "this
 * figure is unavailable" while `has()` stays false (requirement 17.3).
 */
const projectsFailure = computed(() => board.blockError(PROJECTS_BLOCK)?.code ?? null);
const diskFailure = computed(() => board.blockError(SPECS_ON_DISK_BLOCK)?.code ?? null);
const ledgerFailure = computed(() => board.blockError(LEDGER_BLOCK)?.code ?? null);
const budgetFailure = computed(() => board.blockError(BUDGET_BLOCK)?.code ?? null);

/**
 * The codes the two spec sections answer for, in page order: the ledger table
 * reads `projects.list` + `budget.summary`, the disk panel reads `overview.specs`
 * and has no panel of its own to fail in, so its code lands on the table above it.
 */
const specPanelFailures = computed<Array<{ block: string; code: string }>>(() =>
  [
    { block: PROJECTS_BLOCK, code: projectsFailure.value },
    { block: SPECS_ON_DISK_BLOCK, code: diskFailure.value },
    { block: BUDGET_BLOCK, code: budgetFailure.value },
  ].flatMap((entry) => (entry.code === null ? [] : [{ block: entry.block, code: entry.code }])),
);

/** The deep route's card reads all three: the first failure names itself there. */
const specCardFailure = computed(() => specPanelFailures.value[0]?.code ?? null);

/**
 * Nothing this page owns has arrived yet: the quiet first-paint state.
 *
 * A block that answered with an `error` is not "pending" - the page must stop
 * saying "Reading the board…" and show the empty state with the code instead.
 * The sentence belongs to the index only: a deep link names a repo, and the
 * page owes that address its own view (in dashes) rather than a whole-screen
 * "reading" notice over a route the reader asked for by name.
 */
const pending = computed(
  () => !projectsCarried.value && projectsFailure.value === null && repoName.value === "",
);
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
  /** The one figure the card leads with, and the field the order is built on. */
  totalRub: number | null;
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

/**
 * Which of the page's two views the address asks for.
 *
 * A repo with no projects list behind it is not "an unknown repo": the ledger
 * has not spoken yet, so the page still owes the route its own view, in dashes,
 * instead of claiming the repo does not exist. An `error` on that block is the
 * one case where the index says so - there is no data to draw a detail from and
 * the code beside the empty state is the honest answer.
 */
const isDetail = computed(() => {
  if (repoName.value === "") return false;
  if (project.value !== null) return true;
  return !projectsCarried.value && projectsFailure.value === null;
});

/** The project's own fields the chart's caption and accessible name read. */
const projectRepo = computed(() => String(project.value?.["repo"] ?? DASH));
const projectMerged = computed(() => asNumber(project.value?.["merged"]));
const projectTasks = computed(() => asNumber(project.value?.["tasks"]));

/** The heading: the record's repo, or the one the address asked for. */
const projectTitle = computed(() => String(project.value?.["repo"] ?? repoName.value));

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

/**
 * The index's cards, in the order the page declares: descending by the figure
 * the card prints, `null` last, ties by repo name in the reader's locale.
 *
 * The field is `totalRub`, the same one `cardSpend` prints - the order and the
 * big number are one decision, not two (R10.1, R10.2). A repo with no total
 * sorts to the end even when it has a priced cost: the number it prints then is
 * not the number the order is built on, and pretending otherwise would move a
 * card while its figure claims nothing.
 */
const projectCards = computed<ProjectCard[]>(() => {
  const cards = projects.value.flatMap((item) => {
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
        totalRub: asNumber(item["totalRub"]),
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
  });
  return cards.sort((left, right) => {
    if (left.totalRub === null && right.totalRub === null) return left.repo.localeCompare(right.repo, "ru");
    if (left.totalRub === null) return 1;
    if (right.totalRub === null) return -1;
    if (right.totalRub !== left.totalRub) return right.totalRub - left.totalRub;
    return left.repo.localeCompare(right.repo, "ru");
  });
});

/** The link to a project's page, percent-encoded as the legacy links were. */
function cardHref(repo: string): string {
  return `/projects/${encodeURIComponent(repo)}`;
}

const captionText = computed(() => t("projects.caption"));
const sortText = computed(() => t("projects.sortSpend"));
const projectsEmptyText = computed(() => t("projects.empty"));
const missingText = computed(() => t("projects.missing", { repo: repoName.value }));
const tasksKpiText = computed(() => t("projects.tasksKpi"));
const perMergeText = computed(() => t("projects.perMerge"));
const pricedKpiText = computed(() => t("projects.pricedKpi"));
const overheadLabelText = computed(() => t("projects.overheadLabel"));
const tokensLabelText = computed(() => t("money.colTokensShort"));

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
  /** The three cells the seven-column table gave up, or `null` without the block. */
  budget: SpecBudgetCells | null;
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
      budget: null,
    };
  }
  const spec = asRecord(disk)!;
  const costRub = ledgerSpec !== undefined ? asNumber(asRecord(ledgerSpec)?.["costRub"]) : null;
  const budgetItem = budgetItems.value.get(budgetKey(repoName.value, name));
  return {
    name,
    onDisk: true,
    done: count(spec["done"]),
    total: count(spec["total"]),
    inProgress: count(spec["inProgress"]),
    mode: typeof spec["mode"] === "string" && spec["mode"] !== "" ? spec["mode"] : null,
    mtime: dayOf(spec["mtime"]),
    markers: markersOf(spec),
    budget: budgetItem === undefined ? null : budgetCellsOf(budgetItem),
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

/**
 * The KPI cards' status: `unknown` when the project record never arrived, so a
 * card of dashes says "no data" instead of borrowing the neutral grey of a
 * measured zero (foundation, `[data-status]`).
 */
const kpiStatus = computed(() => (project.value === null ? "unknown" : "neutral"));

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

/**
 * The open rows of the ledger table, by spec name.
 *
 * A `ref` of a fresh `Set` on every change, not a mutated one: Vue compares the
 * reference, and a row that mutates its own set would never re-render. Nothing
 * is animated (design.md "Движение"): the row's detail is a `v-if`, and an
 * animated height on a table of forty rows reads as trembling.
 */
const openRows = ref<Set<string>>(new Set());

function isOpen(row: SpecRow): boolean {
  return openRows.value.has(row.name);
}

/** A row without a budget has nothing to disclose, so it does not react at all. */
function toggleRow(row: SpecRow): void {
  if (row.budget === null) return;
  const next = new Set(openRows.value);
  if (next.has(row.name)) next.delete(row.name);
  else next.add(row.name);
  openRows.value = next;
}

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
/* The index and the detail chrome, on the foundation's scale: every size,
 * gap and radius is a token, and the page declares no `--r-*` of its own
 * (tokens.css owns the ladder). The hover states are pointer-gated and the
 * transitions ride the shared motion tokens. */

/* ---------- 1. the index: a card grid with a stated order ---------- */

/* The caption and the order sit on one row, baseline-aligned: the sentence
 * explains the columns, the second line answers "in what order", and neither
 * is a control - R10.1 fixes one order, so there is nothing to press. */
.projects-index__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  flex-wrap: wrap;
  margin: var(--space-2) 0 var(--space-4);
}

.projects-index__head .caption {
  margin: 0;
  max-width: 76ch;
}

.projects-sort {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  white-space: nowrap;
}

/* `auto-fill`, not `auto-fit`: one project is one card of card width, not a
 * card stretched across the whole row (design.md "Индекс: сетка").
 *
 * The floor is 272, not the design's 280, for a measured reason: at a 1440
 * window the shell's 224 px rail, 24 px paddings and the 10 px scrollbar leave
 * 1158 px of content, and four 280 px cards plus three 16 px gaps need 1168.
 * 280 therefore drew three 375 px cards - the opposite of the design's
 * "285-292 px, four across". At 272 the same window draws four of 277 px, and
 * from 1488 up the content caps at 1192 and the cards are 286 px, exactly the
 * design's number. */
.projects-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(272px, 1fr));
  gap: var(--space-4);
}

.project-card {
  display: block;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: var(--space-4);
  color: var(--text);
  text-decoration: none;
  transition: background-color var(--dur-fast) var(--ease-out);
}

@media (hover: hover) and (pointer: fine) {
  .project-card:hover { background: var(--raised); }
}

.project-card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* The shell turns its own colour transitions off under reduced motion
   (`base.css`); the page's one transition follows the same rule. */
@media (prefers-reduced-motion: reduce) {
  .project-card { transition: none; }
}

.pc-head { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); }
.pc-name { font-size: var(--type-body-size); font-weight: 600; }
.pc-go { color: var(--muted); }

/* The card's one hero number: `totalRub`, the field the order is built on.
 * Nothing else on the card reaches this size (R10.2). */
.pc-spend {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: var(--type-figure-lg-size);
  line-height: var(--type-figure-lg-line);
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: var(--space-1) 0 var(--space-2);
}

/* Six secondary rows, one hairline between the figure and them and none
 * inside the run: at 12 px a rule under every row is a ladder, not a table. */
.pc-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--type-small-size);
  line-height: 1.4;
  color: var(--muted);
  padding: 3px 0;
}

.pc-spend + .pc-row {
  padding-top: var(--space-2);
  border-top: 1px solid var(--line-soft);
}

.pc-row .mono { color: var(--text); white-space: nowrap; }
.pc-row .dim, .pc-row.dim .mono { color: var(--muted); }
.pc-row--note { color: var(--dim); }

/* ---------- 2. the project's own head ---------- */

.project-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-1);
}

.back-link { color: var(--accent); text-decoration: none; font-size: var(--type-small-size); }
.back-link:hover { text-decoration: underline; }

.project-title {
  font-size: var(--type-title-size);
  line-height: var(--type-title-line);
  letter-spacing: -0.01em;
  color: var(--ink);
  margin: 0 0 var(--space-3);
  text-transform: none;
}

/* ---------- 3. the spec card ---------- */

.spec-markers { display: inline-flex; gap: 6px; flex-wrap: wrap; }
.spec-marker { font-size: var(--type-micro-size); color: var(--muted); }
.spec-marker.not-dispatched { color: var(--yellow); }
.spec-marker.stale { color: var(--warn); }
.spec-marker.in-progress { color: var(--accent); }
.spec-marker.loop { color: var(--warn); margin-left: 6px; white-space: nowrap; }

.spec-card__facts { display: flex; flex-wrap: wrap; gap: 6px var(--space-4); margin-bottom: var(--space-2); }
.spec-card__fact { font-size: var(--type-small-size); }

/* The ledger's five-fact strip is one long row of `nowrap` cells (634 px at
 * 390), so it needs its own scroll box: without it the table widened the panel's
 * content box and the whole page scrolled sideways by 282 px. Measured at 390. */
.spec-card__money-wrap {
  overflow-x: auto;
  margin-top: var(--space-2);
}

.spec-card__money { margin-top: 0; }

/* The three cells the ledger table gave up: label above value, so three items
 * of very different lengths stay readable on a phone. */
.spec-card__budget {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-6);
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--line-soft);
}

.spec-card__budget-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-size: var(--type-small-size);
}

.spec-card__budget-item .mono { overflow-wrap: anywhere; }

.project-overhead { margin: 0 0 var(--space-3); font-size: var(--type-small-size); }

/* ---------- 4. the ledger table's disclosure ---------- */

/* The shared sheet pins the sticky header 64 px down (`top: var(--top-bar-h)`)
 * inside the table's own scroll box, where nothing scrolls vertically - so the
 * header floats over the first rows instead of under the app bar. Measured on
 * this page at 1440: the header sat between the first and the second row.
 * Pinned back to the box's top, which is where an unscrolled header belongs.
 * The shared sheet and the other pages are the sweep's business, not this one's. */
.table-wrap thead th { top: 0; }

/* The whole row is the control, so it takes the accent ring the shared sheet
 * gives `tr[tabindex]`, and the pointer when there is something to open. */
tr.spec-row[tabindex] { cursor: pointer; }

/* The zebra is off for this table on purpose: a disclosure row is a second
 * `<tr>`, and its insertion would flip the stripe of every row below it while
 * the row is open. One table of a few wide rows does not need the stripes. */
.spec-row td,
.spec-row__detail td {
  background-color: transparent;
}

@media (hover: hover) and (pointer: fine) {
  .spec-row:hover td { background-color: rgba(255, 255, 255, 0.035); }
}

/* The open row and its detail are one raised block: rounded at the two outer
 * corners of each half, square where they meet. */
.spec-row--open td,
.spec-row__detail td {
  background-color: var(--raised);
}

.spec-row--open td:first-child { border-top-left-radius: var(--r-sm); }
.spec-row--open td:last-child { border-top-right-radius: var(--r-sm); }

.spec-row__detail td {
  padding-top: var(--space-1);
  padding-bottom: var(--space-3);
  border-top: 0;
  white-space: normal;
}

.spec-row__detail td:first-child { border-bottom-left-radius: var(--r-sm); }
.spec-row__detail td:last-child { border-bottom-right-radius: var(--r-sm); }

.spec-row__budget {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-8);
}

.spec-row__budget-cell {
  display: inline-flex;
  align-items: baseline;
  gap: var(--space-2);
  min-width: 0;
  font-size: var(--type-small-size);
}

.spec-row__budget-label { color: var(--dim); }

/* ---------- 5. the KPI band ---------- */

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}

@media (max-width: 1080px) {
  .kpi-grid, .kpi-grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}

@media (max-width: 639px) {
  .kpi-grid, .kpi-grid-4 { grid-template-columns: minmax(0, 1fr); }
}

/* A card is a surface like a panel: fill, hairline ring, the ladder's middle
 * step - and no accent stripe down one side, which is the loudest tell there
 * is. The inner glint is the panel's own light, at the radius inside the ring. */
.kpi {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--r-md);
  padding: var(--space-3) var(--space-4) var(--space-2);
  min-width: 0;
}

.kpi::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: calc(var(--r-md) - 1px);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.06);
  pointer-events: none;
}

.kpi-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  min-height: 18px;
}

.kpi-label {
  color: var(--muted);
  font-size: var(--type-micro-size);
  letter-spacing: 0.02em;
  min-width: 0;
  overflow-wrap: anywhere;
}

.kpi-value {
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: var(--type-figure-lg-size);
  font-weight: 600;
  line-height: var(--type-figure-lg-line);
  letter-spacing: -0.02em;
  margin-top: var(--space-1);
  white-space: nowrap;
  min-width: 0;
}

.kpi-value small {
  font-size: 0.38em;
  color: var(--muted);
  font-weight: 400;
  margin-left: 0.2em;
  letter-spacing: 0;
  vertical-align: baseline;
}

.kpi-sub {
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  min-height: 16px;
  overflow-wrap: anywhere;
}

/* ---------- 6. radii: nothing on this page keeps a square corner ---------- */

/* Written here, scoped, and not in `base.css`: the shared sheet is every
 * page's, and restyling five other screens is the sweep's job. A parent's
 * scope attribute reaches a child component's root, so one rule rounds the
 * page's panels - the tables' and the chart widget's included. */
.panel { border-radius: var(--r-md); }
.table-wrap { border-radius: var(--r-md); }
.project-card { border-radius: var(--r-md); }
.kpi { border-radius: var(--r-md); }

/* The hover wash runs across the row's cells, so its corners are the first and
 * the last cell's outer corners - rounded, or the highlight reads as a
 * rectangle pasted over a rounded table. */
@media (hover: hover) and (pointer: fine) {
  .spec-row:hover td:first-child {
    border-top-left-radius: var(--r-sm);
    border-bottom-left-radius: var(--r-sm);
  }

  .spec-row:hover td:last-child {
    border-top-right-radius: var(--r-sm);
    border-bottom-right-radius: var(--r-sm);
  }
}
</style>
