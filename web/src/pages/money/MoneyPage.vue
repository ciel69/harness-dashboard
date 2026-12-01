<!--
  The «Деньги» page, rebuilt to `redesign-money`: one figure, one KPI band, one
  secondary surface, one chart, two tables and a pointer to the specs.

  Six sections, in this order and no other (design.md "Сетка страницы на
  1440×900"):

    1. `.money__hero`        - the one figure, its coverage caption, and the
                               "Как считается" disclosure behind a button;
    2. `.money__kpi-band`    - four cards on one adaptive grid: three roles and
                               the credit estimate, each in its own unit;
    3. `.money__spec-total`  - the secondary "Только спеки" surface, with the
                               one line that says why it is smaller;
    4. `CostChart`           - the interval chart, with the provider caption;
    5. `.money__projects`    - spend by project, eight columns;
    6. `.money__bottom`      - the top-10 tasks beside the specs summary.

  Three rules decide most of the markup:

  * **One figure per screen.** `summary.money.confirmedRub` is the only number
    of display size; the spec total is secondary and says so. The task bill and
    the spec-task bill are two different numbers, so each carries its own name
    ("задачи" in the hero caption, "Задачи спек" in section 3) and neither is
    ever printed as a bare word (R7.6).
  * **Caveats live behind the disclosure, coverage in the open** (D-8). The
    hero body carries one coverage sentence; the upper bound, the unlinked
    part, the Kiro estimate and the per-provider rows sit behind "Как
    считается" (R7.7, R8.1). A remark that changes a decision - a part of the
    spec price nobody marked - stays visible without opening anything (R8.3).
  * **Credits are a unit of their own** (R7.4): `num(…, 2)` plus `span.unit`
    with `unit.credits`, never through `money()`/`moneyCell()`, and the rule
    that they are not added to rubles stands beside them.

  Every figure goes through `entities/money` and the `shared/lib` formatters,
  and `null` prints as the dash: a number the payload did not send is never a
  zero here. Derived row fields are computed into view rows, never written back
  into `ledger[]`.

  The page is on `/api/live`: `index.ts` declares the six blocks it draws from,
  the shell subscribes them, and each read is gated by `store.has(id)`
  (Requirement 5.9). A block that has not arrived leaves its own section in the
  empty state it already had - which is what the slow-lane `money.by-project`
  needs: the rest of the page draws on the first paint. `sources.pricing` is
  not a page block: `meta.shell` carries the whole `sources` root.

  Two hooks are deliberately not the design's spelling:

  * the hero's disclosure is `data-hero-detail`, not `data-provider-block` -
    the latter stays on the chart's provider caption (`CostChart.vue`), and
    three tests find the chart's caption as the first match on the page;
  * there is no `data-specs-table` here at all: the seven-column table lives on
    `/projects/:repo` (D-14, R9.1), and this page only counts and links.
-->
<template>
  <div v-if="pending" class="empty-state" data-money-pending>
    <p>{{ pendingText }}</p>
  </div>

  <div v-else class="money">
    <!-- 1. The one figure, and what it covers. -->
    <section class="panel money-hero" :data-status="heroStatus" data-money-hero>
      <div class="money-hero__head">
        <p class="money-hero__caption" :title="heroTitleText">{{ heroLabelText }}</p>
        <Chip v-if="!heroMeasured" status="unknown">{{ t("money.notMeasured") }}</Chip>
      </div>
      <div class="money-hero__body">
        <div class="money-hero__figure mono">
          <span class="money-hero__number">{{ heroValue }}</span><span
            v-if="heroMeasured"
            class="unit"
          >{{ rubUnit }}</span>
        </div>
        <div class="money-hero__side">
          <p v-if="heroCohout !== null" class="money-hero__cohout" :title="heroCohoutTitle">
            {{ heroCohout }}
          </p>
          <p v-if="heroMissingLine !== null" class="money-hero__cohout is-missing">
            {{ heroMissingLine }}
          </p>
          <button
            v-if="heroDetailRows.length > 0"
            type="button"
            class="btn money-hero__detail"
            :aria-expanded="heroOpen"
            aria-controls="money-hero-detail"
            @click="heroOpen = !heroOpen"
          >
            {{ detailSummaryText }}
          </button>
        </div>
      </div>
      <div
        v-if="heroOpen && heroDetailRows.length > 0"
        id="money-hero-detail"
        class="money-hero__more"
        data-hero-detail
      >
        <p v-for="(detail, index) in heroDetailRows" :key="index" class="money-hero__line">
          {{ detail }}
        </p>
        <p class="money-hero__recon" data-money-recon>{{ reconLine }}</p>
      </div>
      <BlockError v-if="heroFailure !== null" :code="heroFailure">
        {{ t("page.money.blockError", { code: heroFailure }) }}
      </BlockError>
    </section>

    <!-- 2. Four cards, one grid: three roles and the credits that are not rubles. -->
    <p v-if="rolesCaption !== null" class="caption money__caption" data-roles-caption>
      {{ rolesCaption }}
    </p>
    <div class="kpi-grid money__kpi-band" data-money-kpis>
      <template v-if="pricedAny">
        <div
          v-for="card in kpiBandCards"
          :key="card.name"
          class="kpi"
          :data-status="card.status"
          :data-kpi="card.name"
        >
          <div class="kpi-head">
            <span class="kpi-label" :title="card.title">{{ card.label }}</span>
          </div>
          <div class="kpi-value" :title="card.valueTitle">
            <span class="kpi-number">{{ card.value }}</span><span
              v-if="card.unit !== null && card.measured"
              class="unit"
            >{{ card.unit }}</span>
          </div>
          <p class="kpi-sub">{{ card.sub }}</p>
        </div>
      </template>
      <div v-else class="panel money-page__cost-empty">
        <EmptyState kind="empty" for="overview.money">
          <template #title>{{ moneyEmptyText }}</template>
          <template #body>{{ moneyEmptyBodyText }}</template>
        </EmptyState>
      </div>
    </div>
    <BlockError v-if="kpiFailure !== null" :code="kpiFailure">
      {{ t("page.money.blockError", { code: kpiFailure }) }}
    </BlockError>

    <!--
      The spec total has no section to hang an error line on when its block
      failed: the section exists only while the block has answered, so the code
      is shown here in the page's flow, where the section would have been. The
      cell belongs to task 7 and the requirements' table - "the section is
      absent, the code shows in the page's own block error".
    -->
    <BlockError v-if="specTotalCards === null && specTotalFailure !== null" :code="specTotalFailure">
      {{ t("page.money.blockError", { code: specTotalFailure }) }}
    </BlockError>

    <!-- 3. The secondary figure, and the sentence that keeps it secondary. -->
    <section v-if="specTotalCards !== null" class="panel money-spec-total" data-spec-total>
      <header class="money-spec-total__head">
        <h2 class="money-spec-total__title">{{ specTotalTitle }}</h2>
        <span
          class="money-spec-total__meta"
          data-spec-total-caption
          :class="{ 'is-incomplete': !specTotalComplete }"
        >
          {{ specTotalComplete ? t("money.specTotalComplete") : t("money.specTotalIncomplete") }}
        </span>
      </header>
      <p class="money-spec-total__why" data-spec-total-why>{{ t("money.specTotalWhySmaller") }}</p>
      <div class="money-spec-total__parts">
        <div
          v-for="part in specTotalRows"
          :key="part.name"
          class="money-spec-total__part"
          :class="{ 'is-total': part.name === 'total' }"
          :data-spec-total-part="part.name"
        >
          <span class="money-spec-total__label">{{ part.label }}</span>
          <span class="money-spec-total__value mono" :title="part.title">
            <span class="money-spec-total__number">{{ part.value }}</span><span
              v-if="part.unit !== null"
              class="unit"
            >{{ part.unit }}</span>
          </span>
          <span v-if="part.note !== undefined" class="money-spec-total__note">{{ part.note }}</span>
        </div>
      </div>
    </section>

    <!-- 4. Intervals, with the provider caption under the plot. -->
    <div class="money__chart">
      <CostChart :size="chartSize" />
    </div>

    <!-- 5. Spend by project, eight columns, full width. -->
    <section class="panel money__projects">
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
      <p v-if="projectRows.length" class="money__scroll-hint">{{ t("money.tableScrollHint") }}</p>
      <BlockError v-if="projectsFailure !== null" :code="projectsFailure">
        {{ t("page.money.blockError", { code: projectsFailure }) }}
      </BlockError>
      <p v-if="allocText" class="caption" data-projects-alloc>{{ allocText }}</p>
      <p v-if="residualText" class="caption" data-projects-residual>{{ residualText }}</p>
      <p v-if="unknownText" class="caption" data-projects-unknown>{{ unknownText }}</p>
    </section>

    <!-- 6. The top-10 on the left, the specs summary and its link on the right. -->
    <div class="money__bottom">
      <section class="panel money__top">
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
                <td><Chip :status="outcomeStatus(row.outcome)">{{ row.outcome }}</Chip></td>
                <td class="num" :title="row.costTitle">{{ moneyCell(row.costRub) }}</td>
                <td class="num dim">{{ moneyCell(row.work) }}</td>
                <td class="num dim">{{ moneyCell(row.gates) }}</td>
                <td class="num dim">{{ row.tokens === null ? DASH : compactNum(row.tokens) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="empty-cell">{{ moneyEmptyText }}</p>
        <BlockError v-if="topFailure !== null" :code="topFailure">
          {{ t("page.money.blockError", { code: topFailure }) }}
        </BlockError>
        <p v-if="topRows.length" class="money__scroll-hint">{{ t("money.tableScrollHint") }}</p>
      </section>

      <!--
        The specs summary, not the table: the seven columns live on
        `/projects/:repo` (D-14). `money.specsEmpty` answers a block that has
        not arrived as well as an empty one - requirements.md owns this cell and
        design.md's "no section at all" loses to it.
      -->
      <section class="panel money__specs">
        <header class="panel-head">
          <h2>{{ specsTitleText }}</h2>
          <span v-if="specRows.length" class="muted" data-specs-count>{{ specsCountText }}</span>
        </header>
        <template v-if="specRows.length">
          <p class="caption money__specs-note" data-specs-note>{{ specsNoteText }}</p>
        </template>
        <p v-else class="empty-cell">{{ specsEmptyText }}</p>
        <BlockError v-if="specsFailure !== null" :code="specsFailure">
          {{ t("page.money.blockError", { code: specsFailure }) }}
        </BlockError>
        <!-- The pointer stays at every row count (task 9): an empty summary is
             still the place the seven columns are described, and the table is
             one click away. -->
        <p class="money__specs-link-row">
          <a class="btn" href="#/projects">{{ t("overview.specsLink") }}</a>
        </p>
      </section>
    </div>
  </div>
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
import { computed, ref } from "vue";

import { useAppState, asArray, asNumber } from "@/entities/app-state";
import type { StatePayload } from "@/entities/app-state";
import {
  finiteRub,
  providerName,
  reconciliationLine,
  specBudgetView,
  type ReconciliationBlock,
} from "@/entities/money";
import { message, t } from "@/shared/i18n";
import { compactNum, DASH, exactNum, int, money, moneyCell, moneyExact, num } from "@/shared/lib";
import type { ChartSize } from "@/shared/ui/chart";
import { BlockError, EmptyState } from "@/shared/ui/empty";
import { Chip, type StatusKey } from "@/shared/ui/status";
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
 * "Только спеки": `summary.specBudget` as the addends of one total - the spec
 * tasks, the credit estimate when the payload states one, the conductor - and
 * the sum (design.md "Секция 3"). The raw credit count keeps its own unit in the
 * KPI band (R7.4); this row carries only the rubles the total was summed from,
 * because a total whose addends cannot all be seen cannot be sized.
 *
 * `null` until `budget.summary` arrives, so the section is absent rather than a
 * row of invented zeros; a part the payload leaves unknown prints the dash.
 */
interface SpecTotalPart {
  name: "tasks" | "credits" | "conductor" | "total";
  label: string;
  value: string;
  unit: string | null;
  title: string | undefined;
  /** The one line that names what a total is made of; only the total carries it. */
  note?: string;
}

const specTotalView = computed(() => specBudgetView(carried("budget.summary", "specBudget")));

/**
 * The addends the payload actually carries, in the order it sums them.
 *
 * The credit part is left out when `tasksCreditsRub` is `null`: the server keeps
 * "no Kiro work" as `null` (never `0`) and adds nothing to the total for it
 * (`harness/views/spec_budget.py`), so a dash labelled "not measured" would
 * invent an unknown addend where there is none - and it would sit beside a total
 * that calls itself complete. Nothing printed, nothing claimed.
 */
const specTotalParts = computed<SpecTotalPart[]>(() => {
  const view = specTotalView.value;
  const parts: SpecTotalPart[] = [
    { name: "tasks", label: t("money.specTasks"), ...specTotalValue(view.tasksRub, false) },
  ];
  if (view.creditsRub !== null) {
    parts.push({
      name: "credits",
      label: t("money.specTotal.credits"),
      ...specTotalValue(view.creditsRub, false),
    });
  }
  parts.push({
    name: "conductor",
    label: t("money.specTotal.conductor"),
    ...specTotalValue(view.conductorRub, false),
  });
  return parts;
});

/**
 * Whether the row may call itself complete.
 *
 * Both sides decide: the payload's `totalComplete` (a running or partially
 * measured conductor keeps a known figure while the sum is still a lower bound)
 * **and** the printed row - no dash may sit under a "every part is known". The
 * payload's flag alone is not enough, because it calls a total complete while
 * its credit part is absent.
 */
const specTotalComplete = computed(
  () => specTotalView.value.complete && specTotalParts.value.every((part) => part.unit !== null),
);

/** Whether the section is drawn at all: its own block, nothing else. */
const specTotalCards = computed<SpecTotalPart[] | null>(() => {
  if (!arrived("budget.summary")) return null;
  const hasCredits = specTotalParts.value.some((part) => part.name === "credits");
  return [
    ...specTotalParts.value,
    {
      name: "total",
      label: t("money.specTotal.total"),
      ...specTotalValue(specTotalView.value.totalRub, !specTotalComplete.value),
      // The composition sentence follows the row: it names the credit estimate
      // only when that addend is printed.
      note: t(hasCredits ? "money.specTotalIncludes" : "money.specTotalIncludesNoCredits"),
    },
  ];
});

/** One part's figure: the dash, or the number with its ruble sign and `≈`. */
function specTotalValue(
  rub: number | null,
  approx: boolean,
): { value: string; unit: string | null; title: string | undefined } {
  return {
    value: rub === null ? DASH : `${approx ? "\u2248 " : ""}${moneyCell(rub)}`,
    unit: rub === null ? null : rubUnit.value,
    title: rub === null ? t("money.notMeasured") : undefined,
  };
}

/** A block that answered with an error frame, while the section itself is absent. */
const specTotalFailure = computed(() => board.blockError("budget.summary")?.code ?? null);
/** The panel's own heading, shortened from `money.specTotalCaption`: the value
 *  of the key still names the parts, and the panel says only its name. */
const specTotalTitle = computed(() => t("money.specTotalShort"));

/** The row as it is printed: the addends that exist plus the total. */
const specTotalRows = computed(() => specTotalCards.value ?? []);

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
 * The hero: the one figure, its coverage caption, the disclosure.     *
 * ------------------------------------------------------------------ */

/** `finiteRub` from task 11: the strict rule every hero figure passes through. */
const confirmedRub = computed(() => finiteRub(moneyBlock.value?.["confirmedRub"]));
const upperBoundRub = computed(() => finiteRub(moneyBlock.value?.["upperBoundRub"]));

/** Whether the figure is a real one, so the unit is only printed beside a number. */
const heroMeasured = computed(() => confirmedRub.value !== null);

/** The hero's own severity: a measured figure is `neutral`, an absent one `unknown`. */
const heroStatus = computed<StatusKey>(() => (heroMeasured.value ? "neutral" : "unknown"));

/** The figure as the hero prints it: a number, or the dash - never a zero. */
const heroValue = computed(() => (confirmedRub.value === null ? DASH : moneyCell(confirmedRub.value)));

/** The block that answered with an error frame still owns the code the line prints. */
const heroFailure = computed(() => board.blockError("overview.money")?.code ?? null);

/** The "Как считается" disclosure, closed until the visitor asks (D-8, R8.1). */
const heroOpen = ref(false);

/** The task bill and the spend no task record owns, from the two blocks. */
const taskRub = computed(() => asNumber(cost.value["totalRub"]));
const unlinkedRub = computed(() => asNumber(overhead.value["totalRub"]));

/**
 * The base of the unlinked share: the task bill plus the unlinked part - the sum
 * the fraction is actually over. It is not the hero figure (that one is the
 * providers' counter total), so the sentence prints it; with either addend
 * unknown the fraction would collapse to 100 %, which is not a measurement, and
 * the share is left out instead.
 */
const shareBase = computed<number | null>(() => {
  const task = taskRub.value;
  const unlinked = unlinkedRub.value;
  return task !== null && unlinked !== null ? task + unlinked : null;
});

const sharePct = computed<string | null>(() => {
  const base = shareBase.value;
  const unlinked = unlinkedRub.value;
  return base !== null && base > 0 && unlinked !== null
    ? `${num((100 * unlinked) / base, 1)}%`
    : null;
});

/** Priced overhead sessions over all measured ones, as the disclosure spells it. */
const sessionsText = computed(() => {
  const total = asNumber(overhead.value["sessions"]) ?? 0;
  const covered = asNumber(overhead.value["coveredSessions"]) ?? 0;
  const measured = total - covered;
  return measured > 0 ? `${int(asNumber(overhead.value["pricedSessions"]))}/${int(measured)}` : DASH;
});

/**
 * The hero's one coverage caption (R8.1): the task part of the bill and how
 * many of its rows carry a price. It is one sentence with no trailing caveat -
 * "может отличаться от трат…" moved behind the disclosure, where a method
 * remark belongs (D-8); its tooltip still spells the rule for a reader who
 * wants it without opening anything.
 */
const heroCohout = computed<string | null>(() => {
  const task = taskRub.value;
  // The sentence is the coverage of its own figure: with no task bill there is
  // nothing to cover, and "priced 0 of 0 rows" beside a dash is a zero nobody
  // measured - the same rule the tables follow (R7.5).
  if (task === null) return null;
  const priced = asNumber(overhead.value["taskPricedRows"]);
  const rows = asNumber(overhead.value["taskRows"]);
  return t("money.heroTasks", {
    label: t("money.heroPartTasks"),
    value: money(task),
    priced: int(priced),
    rows: int(rows),
  });
});

const heroCohoutTitle = computed(() => t("money.recordedVsSpend"));

/**
 * The parts the hero cannot name (R7.5): the figure is a dash and this sentence
 * says which parts are missing, instead of a silent em dash whose reason only
 * the payload knows.
 */
const heroMissingLine = computed<string | null>(() => {
  const missing: string[] = [];
  if (taskRub.value === null) missing.push(t("money.heroPartTasks"));
  if (unlinkedRub.value === null) missing.push(t("money.unlinked"));
  return missing.length ? t("money.heroMissing", { parts: missing.join(", ") }) : null;
});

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

/**
 * Everything the hero's body is not allowed to say, gathered behind the
 * explicit "Как считается" (R7.7, R8.1): the per-provider rows of
 * `summary.money.rows[]` first - they are the parts the figure is actually
 * summed from - then the unlinked part of the bill, the upper bound when it
 * differs from the figure, the Kiro estimate and its rates.
 */
const heroDetailRows = computed<string[]>(() => {
  // Nothing to explain without a figure: the hero already says what is
  // missing, and a disclosure that opens onto "the source did not answer"
  // would be a second copy of the dash above it (R7.5).
  if (!heroMeasured.value) return [];

  const details: string[] = [];

  // R7.7: a reader who sees "задачи …" and "не привязано …" under one figure
  // adds them up and gets a different number; the provider rows say the rest.
  // Only priced rows get a line each - the live block names thirteen
  // providers and prices three, and eight lines of "not measured" is a wall,
  // not an explanation. The unpriced ones are counted in one sentence, the
  // same way the provider caption under the chart treats them.
  const unpriced: string[] = [];
  for (const raw of asArray(moneyBlock.value?.["rows"])) {
    const row = asRecord(raw);
    if (row === null) continue;
    const provider = String(row["provider"] ?? DASH);
    const amount = asNumber(row["amountRub"]);
    if (amount === null) {
      unpriced.push(providerName(provider));
      continue;
    }
    const counted = asNumber(row["counter"]) !== null;
    details.push(providerRowText(provider, amount, counted, row));
  }
  if (unpriced.length > 0) {
    details.push(t("money.providerUnmeasured", { providers: unpriced.join(", ") }));
  }

  const unlinked = unlinkedRub.value;
  if (unlinked !== null) {
    const share = sharePct.value;
    const base = shareBase.value;
    details.push(
      share !== null && base !== null
        ? t("money.heroOverheadBase", {
            label: t("money.unlinked"),
            value: money(unlinked),
            sessions: sessionsText.value,
            share,
            base: money(base),
          })
        : t("money.heroOverheadNoShare", {
            label: t("money.unlinked"),
            value: money(unlinked),
            sessions: sessionsText.value,
          }),
    );
  }

  // An upper bound equal to the figure only restates it (R4.3 parent).
  if (upperBoundRub.value !== null && upperBoundRub.value !== confirmedRub.value) {
    details.push(t("money.heroUpper", { value: money(upperBoundRub.value) }));
  }

  if (valuation.value.line !== null) {
    details.push(valuation.value.line);
    details.push(...valuation.value.details);
  }

  // The method remark is worth showing only beside a figure it explains: with
  // no block at all the hero has already said what is missing, and an empty
  // disclosure that opens onto one sentence is noise.
  details.push(t("money.recordedVsSpend"));

  if (noteText.value !== null) details.push(noteText.value);

  return details;
});

/** The one line of reconciliation, in the disclosure where the method lives. */
const reconLine = computed(() =>
  reconciliationLine(moneyBlock.value as ReconciliationBlock | null),
);

/**
 * One priced provider row as the disclosure spells it: the name, the figure,
 * and how the figure was arrived at - its own counter for the current month,
 * or the sum of every recorded session. Two readings, two sentences, never one.
 */
function providerRowText(
  provider: string,
  amount: number,
  counted: boolean,
  row: Record<string, unknown>,
): string {
  const currency = String(row["currency"] ?? DASH);
  // Both readings say what the printed figure is denominated in: the counter is
  // already rubles, the sessions are converted from their own currency - and a
  // session bill that was recorded in rubles says so instead of "converted from
  // RUB".
  const scope = counted
    ? t("money.providerScopeCounter")
    : currency === "RUB"
      ? t("money.providerScopeSessionsRub")
      : t("money.providerScopeSessions", { currency });
  return `${providerName(provider)}: ${money(amount)} \u00b7 ${scope}`;
}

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

interface KpiBandCard {
  name: "work" | "gate-routine" | "gate-deep" | "credits";
  label: string;
  value: string;
  unit: string | null;
  /** Whether `value` is a figure the card measured: a unit never rides a dash. */
  measured: boolean;
  status: StatusKey;
  /** Where the figure comes from, for a label too long to explain itself. */
  title: string;
  sub: string;
  valueTitle?: string;
}

/**
 * The band's four cards (design.md "Секция 2"): the three roles of the task
 * bill and the credit estimate. The credits moved here from the spec total
 * because R7.3 asks for one four-column grid and a three-card group would have
 * left the fourth cell empty - the hole W-19 named. They are still a unit of
 * their own (R7.4): `num(…, 2)` plus `unit.credits`, never a ruble formatter,
 * and the sentence that says they are not rubles stands in the caption.
 */
const kpiBandCards = computed<KpiBandCard[]>(() => {
  const workRub = asNumber(cost.value["workRub"]);
  const routineRub = asNumber(cost.value["gateRoutineRub"]);
  const deepRub = asNumber(cost.value["gateDeepRub"]);
  const deepSharePct = asNumber(cost.value["deepSharePct"]);
  const creditsTotal = asNumber(credits.value["total"]);

  return [
    {
      name: "work",
      label: t("money.work"),
      value: moneyCell(workRub),
      unit: rubUnit.value,
      measured: workRub !== null,
      status: "neutral",
      title: t("money.workTitle"),
      sub: `${pctOf(workRub)} \u00b7 ${t("eff.legendWork")}`,
    },
    {
      name: "gate-routine",
      label: t("money.gateRoutine"),
      value: moneyCell(routineRub),
      unit: rubUnit.value,
      measured: routineRub !== null,
      status: "neutral",
      title: t("money.gateRoutineTitle"),
      sub: `${pctOf(routineRub)} \u00b7 ${t("eff.legendGate")}`,
    },
    {
      name: "gate-deep",
      label: t("money.gateDeep"),
      value: moneyCell(deepRub),
      unit: rubUnit.value,
      measured: deepRub !== null,
      status: "neutral",
      title: t("money.gateDeepTitle"),
      sub: t("money.deepSub", {
        pct: deepSharePct === null ? DASH : `${num(deepSharePct, 0)}%`,
      }),
    },
    {
      name: "credits",
      label: t("money.creditsLabel"),
      // R7.4: the credit estimate never goes through a ruble formatter.
      value: num(creditsTotal, 2),
      unit: t("unit.credits"),
      measured: creditsTotal !== null,
      status: "neutral",
      title: t("money.creditsTitle"),
      sub: t("money.creditsNote"),
    },
  ];
});

/** A block that answered with an error frame says so under the band. */
const kpiFailure = computed(() => board.blockError("overview.money")?.code ?? null);

/**
 * The caption over the band (R7.2): the task bill and its own coverage, in
 * `ledger` rows. Its denominator is deliberately its own - the hero's caption
 * counts the same rows through `overhead`, and the two are spoken of
 * separately rather than forced to agree (W-18: they measure different things).
 */
const rolesCaption = computed(() =>
  pricedAny.value
    ? t("money.rolesCaption", {
        total: money(totalRub.value),
        priced: int(asNumber(cost.value["pricedTasks"])),
        rows: int(asNumber(cost.value["tasksWithCostField"])),
        unpriced: int(asNumber(cost.value["unpricedTasks"])),
      })
    : null,
);

/**
 * The method remarks that follow the estimate in the disclosure: how many tasks
 * carried credits, which requests had no model, which days the overhead
 * residual covers, and the account line. The credits themselves moved to the
 * band's fourth card (R7.4), so this no longer repeats their figure.
 */
const noteText = computed(() => {
  if (!pricedAny.value) return null;
  const items: string[] = [];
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
        unpricedTitle: unpriced > 0 ? t("money.projUnpriced", { n: int(unpriced) }) : null,
      },
    ];
  }),
);

const projectCountText = computed(() =>
  projectRows.value.length > 0 ? t("money.projCount", { n: int(projectRows.value.length) }) : null,
);

const allocText = computed(() => {
  const allocation = asRecord(spendByProject.value["allocation"]);
  const bill = asNumber(allocation?.["billRub"]);
  if (allocation === null || bill === null) return null;
  const source =
    typeof allocation["weightSource"] === "string" && allocation["weightSource"] !== ""
      ? allocation["weightSource"]
      : DASH;
  return t("money.projAlloc", {
    bill: money(bill),
    window: typeof allocation["window"] === "string" && allocation["window"] !== "" ? allocation["window"] : DASH,
    source: projectVocable("weight", source),
  });
});

/**
 * A payload id said in the interface's own words (R8.2).
 *
 * `weightSource` arrives as `tokens` / `ccusage` and the residual carries
 * `kiro-credits-and-bills` - server identifiers, not sentences. The page's own
 * catalogue translates the ones it knows and prints an unknown id as it came,
 * so a new source shows up as itself rather than as nothing.
 */
function projectVocable(kind: "weight" | "note", id: string): string {
  return message(`money.proj${kind === "weight" ? "Weight" : "Note"}.${id}`) ?? id;
}

const residualText = computed(() => {
  const residual = asRecord(spendByProject.value["residual"]);
  const unexplained = asNumber(residual?.["unexplainedRub"]);
  const confirmed = asNumber(residual?.["confirmedRub"]);
  if (residual === null || unexplained === null || confirmed === null) return null;
  const note = typeof residual["note"] === "string" && residual["note"] !== "" ? residual["note"] : "";
  return t("money.projResidual", {
    value: money(unexplained),
    total: money(confirmed),
    note: note === "" ? DASH : projectVocable("note", note),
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
/** A block that answered with an error frame says so under the table. */
const projectsFailure = computed(() => board.blockError("money.by-project")?.code ?? null);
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
  costRub: number | null;
  costTitle: string;
  work: number | null;
  gates: number | null;
  tokens: number | null;
}

/**
 * The outcome chips: the foundation's six values, one per outcome. A word the
 * scale does not know is `unknown` - the chip prints its caption rather than an
 * empty pill.
 */
function outcomeStatus(outcome: string): StatusKey {
  const mapping: Record<string, StatusKey> = {
    merged: "green",
    closed: "neutral",
    active: "neutral",
    open: "yellow",
  };
  return mapping[outcome] ?? "unknown";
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
/** A block that answered with an error frame says so under the table. */
const topFailure = computed(() => board.blockError("tasks.rows")?.code ?? null);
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
  costRub: number | null;
  tasks: number | null;
}

/**
 * `projects.list` → `summary.specs`, kept as a summary rather than as a table
 * (R9.1): the count, the average price of a priced spec and the repo they come
 * from. The seven-column table is on `/projects/:repo`; nothing here recreates
 * `data-specs-table`.
 */
const specRows = computed<SpecRow[]>(() =>
  asArray(carried("projects.list", "specs")).flatMap((raw) => {
    const spec = asRecord(raw);
    if (spec === null) return [];
    return [
      {
        name: String(spec["name"] ?? t("money.noSpec")),
        repo: String(spec["repo"] ?? DASH),
        costRub: asNumber(spec["costRub"]),
        tasks: asNumber(spec["tasks"]),
      },
    ];
  }),
);

const specsTitleText = computed(() => t("money.specsTitle"));
const specsEmptyText = computed(() => t("money.specsEmpty"));
/** A block that answered with an error frame says so under the panel title. */
const specsFailure = computed(() => board.blockError("projects.list")?.code ?? null);

/**
 * The task count over all specs: a spec that does not say how many tasks it has
 * makes the sum unknown, and the sentence prints the dash - a missing count
 * silently summed as zero would understate the total and look measured.
 */
const specsTasksTotal = computed<number | null>(() => {
  const counts = specRows.value.map((row) => row.tasks);
  return counts.length > 0 && counts.every((count) => count !== null)
    ? counts.reduce<number>((sum, count) => sum + (count as number), 0)
    : null;
});

const specsCountText = computed(() =>
  t("money.specsCount", { tasks: int(specsTasksTotal.value), specs: int(specRows.value.length) }),
);
/** The average over the specs that have a price; the rest are named, not zeroed. */
const specsNoteText = computed(() => {
  const priced = specRows.value.filter((row) => row.costRub !== null);
  const totalPriced = priced.reduce((sum, row) => sum + (row.costRub ?? 0), 0);
  return t("money.specsCaption", {
    priced: int(priced.length),
    specs: int(specRows.value.length),
    avg: priced.length ? money(totalPriced / priced.length) : DASH,
  });
});
</script>

<style scoped>
/* The page's own pieces: the vertical rhythm and the four blocks inside it
   (hero, card band, spec total, tables). Everything visual below reads a
   foundation token - no hex, no hand-tuned shadow - and every state comes from
   the shared chip and empty-state layers rather than a page-local copy.

   Vertical rhythm is one value: 16 px between sections, 12 px inside one. The
   grid gap carries the horizontal rhythm and the section margins the vertical
   one, so no block adds a stray margin of its own. */

.money {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

/* A section or a panel that is a direct child is spaced by the gap alone: the
   shared `.panel` bottom margin would double it. */
.money > .panel,
.money > .kpi-grid {
  margin: 0;
}

.money__caption {
  margin: 0;
}

/* ---------- 1. hero ---------- */

.money-hero {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.money-hero__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.money-hero__caption {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

/* The figure and the coverage it carries sit side by side on a wide screen:
   168 px of card would be mostly empty beside one number. Below 1080 px they
   stack, because the caption needs the width more than the card needs the
   height. */
.money-hero__body {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: var(--space-2) var(--space-8);
}

/* The figure is a row of two boxes, not one run of text: a gap between flex
   items is layout, so nothing can collapse it. As inline text the unit's
   `margin-left` collapsed against the number and printed `38 209,03₽` as one
   token. */
.money-hero__figure {
  display: flex;
  align-items: baseline;
  gap: 0.12em;
  flex: 0 0 auto;
  color: var(--ink);
  font-size: var(--type-display-size);
  font-weight: 600;
  line-height: var(--type-display-line);
  letter-spacing: -0.02em;
}

.money-hero__number {
  white-space: nowrap;
  overflow-wrap: normal;
}

.money-hero__figure .unit {
  color: var(--muted);
  font-size: 0.36em;
  font-weight: 400;
  letter-spacing: 0;
  line-height: 1;
}

.money-hero__side {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  flex: 1 1 320px;
  min-width: 0;
}

/* The one coverage sentence: muted, never louder than the caption, and allowed
   to wrap. Its bottom margin is `auto` so the disclose button sits at the foot
   of the column it belongs to. */
.money-hero__cohout {
  margin: 0;
  max-width: 62ch;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

.money-hero__cohout.is-missing {
  color: var(--warn);
}

.money-hero__detail {
  margin-top: auto;
}

.money-hero__detail[aria-expanded="true"] {
  background: var(--raised);
  border-color: var(--line-2);
}

/* The disclosure body: the prose the card no longer carries, on its own surface
   so it reads as an appendix and not as a second headline (D-8). It appears and
   disappears on a click, so it is not animated: a height tween on text the
   reader asked for is motion for its own sake. */
.money-hero__more {
  width: 100%;
  padding-top: var(--space-2);
  border-top: 1px dashed var(--line-2);
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

.money-hero__line {
  margin: 0 0 var(--space-1);
  font-variant-numeric: tabular-nums;
}

.money-hero__line:last-of-type {
  margin-bottom: 0;
}

.money-hero__recon {
  margin: var(--space-2) 0 0;
  color: var(--dim);
  font-variant-numeric: tabular-nums;
}

/* ---------- 2. the card band ---------- */

/* One adaptive grid for the page (R7.3): four columns from 1280 px, two from
   640, one below it. `minmax(0, 1fr)` keeps a long figure from widening its
   column - the ru-RU grouping made every money string wider, and a card that
   could not shrink is how the role cards overflowed by 6 px at 390. */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  min-width: 0;
}

@media (max-width: 1279px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 639px) {
  .kpi-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: var(--space-3) var(--space-4) var(--space-2);
  min-width: 0;
}

.kpi-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  min-height: 20px;
}

.kpi-label {
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  min-width: 0;
  overflow-wrap: anywhere;
}

/* The figure and its unit are two boxes in a row, for the same reason as the
   hero. The row keeps its figure on one line: a price that breaks after its
   thousands is two numbers, so the card is allowed to grow and the page's
   single-column breakpoint is what prevents overflow - measured at 390, not
   assumed. */
.kpi-value {
  display: flex;
  align-items: baseline;
  flex-wrap: nowrap;
  gap: 0 0.18em;
  color: var(--ink);
  font-family: var(--mono);
  font-variant-numeric: tabular-nums;
  font-size: var(--type-figure-lg-size);
  font-weight: 600;
  line-height: var(--type-figure-lg-line);
  letter-spacing: -0.01em;
  margin-top: var(--space-1);
  min-width: 0;
}

/* The number is its own box so the unit can sit beside it on the baseline and
   wrap independently; it inherits the row's type and carries no width. */
.kpi-number {
  min-width: 0;
  white-space: nowrap;
}

.kpi-value .unit {
  color: var(--muted);
  font-size: 0.38em;
  font-weight: 400;
  letter-spacing: 0;
  line-height: 1;
  white-space: nowrap;
}

.kpi-sub {
  margin: 0;
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  overflow-wrap: anywhere;
}

/* The empty state spans the grid the cards would have filled, and carries the
   card's own surface: a notice floating on the bare field read as a hole between
   two panels (measured at 1440 in the zero-data state). */
.money-page__cost-empty {
  grid-column: 1 / -1;
  margin: 0;
}

/* ---------- 3. the spec total ---------- */

/* A secondary surface: the panel reads quieter than the band above it because
   its figure is the page's second number, not its first (R7.1). The marker is
   the surface, not a colour - `--panel-2` is one step lighter than the panels
   around it and the reader sees the hierarchy without a second accent. */
.money-spec-total {
  background: var(--panel-2);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.money-spec-total__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  margin: 0;
}

.money-spec-total__title {
  margin: 0;
  font-size: var(--type-panel-size);
  font-weight: 600;
  line-height: var(--type-panel-line);
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--muted);
}

/* The completeness word: a remark that changes what the total means, so it is
   visible without opening anything (R8.3). */
.money-spec-total__meta {
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.money-spec-total__meta.is-incomplete {
  color: var(--warn);
}

.money-spec-total__why {
  margin: 0;
  max-width: 78ch;
  color: var(--muted);
  font-size: var(--type-small-size);
  line-height: var(--type-small-line);
  overflow-wrap: anywhere;
}

.money-spec-total__parts {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-2) var(--space-8);
  margin-top: var(--space-1);
}

.money-spec-total__part {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.money-spec-total__label {
  color: var(--muted);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

.money-spec-total__value {
  display: flex;
  align-items: baseline;
  gap: 0.16em;
  color: var(--ink);
  font-size: var(--type-figure-size);
  font-weight: 600;
  line-height: var(--type-figure-line);
  letter-spacing: -0.01em;
  overflow-wrap: anywhere;
}

.money-spec-total__value .unit {
  color: var(--muted);
  font-size: 0.5em;
  font-weight: 400;
  letter-spacing: 0;
  line-height: 1;
  white-space: nowrap;
}

/* The one line that names what the total is summed from: it sits under the
   figure, quieter than the label, and never repeats the arithmetic - the addends
   beside it are the numbers themselves. */
.money-spec-total__note {
  margin: var(--space-1) 0 0;
  max-width: 44ch;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  overflow-wrap: anywhere;
}

/* The total closes the row: a hairline above it separates the sum from the
   parts it is summed from, which is the one relationship the row must carry. */
.money-spec-total__part.is-total {
  padding-left: var(--space-4);
  border-left: 1px solid var(--line);
}

/* ---------- 4. the interval chart ---------- */

/* The plot and the legend share one fixed-height box (`BaseChart`, 260 px by
   default). At 390 px the four legend entries wrap to three rows and eat a
   third of that box, so the chart asks for more height instead of drawing over
   itself. Measured: the legend covered the 2 500 line at 260 px. */
.money__chart {
  --chart-height: 300px;
  min-width: 0;
}

@media (max-width: 639px) {
  .money__chart {
    --chart-height: 340px;
  }
}

/* ---------- 5-6. tables and the specs summary ---------- */

.money__projects,
.money__top,
.money__specs {
  min-width: 0;
}

/* Both tables are wider than a phone: the wrapper scrolls them, which is right
   for a wide figure table, but an unscrolled overflow reads as a clipped
   column. This line says the table keeps going, and only where it does. */
.money__scroll-hint {
  display: none;
  margin: var(--space-1) 0 0;
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
}

@media (max-width: 1079px) {
  .money__scroll-hint {
    display: block;
  }
}

/* 7 + 5 from 1280 px (design.md "Секции 5-6"); one column below. */
.money__bottom {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: var(--space-4);
  align-items: start;
}

.money__bottom > .money__top {
  grid-column: span 7;
}

.money__bottom > .money__specs {
  grid-column: span 5;
}

.money__bottom > .panel {
  margin: 0;
}

.money__specs {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.money__specs > .panel-head {
  margin: 0;
}

.money__specs-note {
  margin: 0;
}

/* The pointer off the page: a link, not a figure beside the count (R9.2). */
.money__specs-link-row {
  margin: var(--space-1) 0 0;
}

.money__specs-link-row .btn {
  color: var(--accent);
  text-decoration: none;
}

@media (max-width: 1279px) {
  .money__bottom {
    grid-template-columns: minmax(0, 1fr);
  }

  .money__bottom > .money__top,
  .money__bottom > .money__specs {
    grid-column: 1 / -1;
  }
}

/* ---------- widths (design.md "Разрыв по ширине") ---------- */

/* 640-1079 px: the hero stacks its figure over its coverage sentence, and the
   spec total's parts wrap rather than shrink under their labels. */
@media (max-width: 1079px) {
  .money-hero__body {
    align-items: flex-start;
  }

  .money-spec-total__parts {
    gap: var(--space-2) var(--space-6);
  }
}

/* < 640 px: one column everywhere, the type steps down one notch, and nothing
   keeps a fixed width that the phone cannot honour. */
@media (max-width: 639px) {
  .money {
    gap: var(--space-3);
  }

  .money-hero__figure {
    font-size: var(--type-figure-lg-size);
    line-height: var(--type-figure-lg-line);
  }

  .money-hero__cohout {
    max-width: none;
  }

  /* The parts stack, and the total's hairline turns from a left edge into a top
     one: the reading order is vertical here, so the separator must be too. */
  .money-spec-total__parts {
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-3);
  }

  .money-spec-total__part {
    flex-direction: row;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  /* On a phone the parts are label + value on one line; the total's composition
     note takes the whole next line instead of squeezing the value. */
  .money-spec-total__note {
    flex-basis: 100%;
    margin-top: 0;
  }

  .money-spec-total__part.is-total {
    padding-left: 0;
    padding-top: var(--space-2);
    border-left: 0;
    border-top: 1px solid var(--line);
  }
}

/* ---------- the two tables: a header that stays put, a notice that collapses ---------- */

/* The shared sheet pins the sticky header 64 px down (`top: var(--top-bar-h)`)
 * inside the table's own scroll box, where nothing scrolls vertically - so the
 * header floats over the first rows instead of under the app bar. Measured on
 * this page at 1440: it covered the second row of both tables. Pinned back to
 * the box's top, which is where an unscrolled header belongs; the shared sheet
 * and the other pages are the sweep's business, not this page's. */
.money__projects thead th,
.money__top thead th {
  top: 0;
}

/* An empty table is a sentence, not a hole: the notice sits under the panel's
 * title, left-aligned with every other sentence on the page, and the panel
 * keeps only the height its words need (the same shape the Overview panels
 * take when their block has not arrived). */
.money__projects > .empty-cell,
.money__top > .empty-cell,
.money__specs > .empty-cell {
  padding: var(--space-2) 0 var(--space-1);
  text-align: left;
}

/* ---------- radii: nothing on this page keeps a square corner ---------- */

/* The owner's rule, applied to this page's own surfaces. It is written here,
 scoped, rather than in `base.css` on purpose: the shared sheet is read by every
 page, and restyling five other screens is the sweep's job, not this spec's.
 `.panel` is a child component's root on two widgets too (the chart and the
 tables' wrapper), and a parent's scope attribute reaches a child's root - so one
 rule rounds every panel on the money page and nothing anywhere else. */
.panel {
  border-radius: var(--r-md);
}

/* A card is a surface like a panel: same radius, same step of the scale. */
.kpi {
  border-radius: var(--r-md);
}

/* A table is a framed surface; its frame rounds with the panels around it. */
.table-wrap {
  border-radius: var(--r-md);
}

/* The hover wash runs across the row's cells, so its corners are the first and
 the last cell's outer corners - rounded, or the highlight reads as a rectangle
 pasted over a rounded table. */
@media (hover: hover) and (pointer: fine) {
  .money__projects tbody tr:hover td:first-child,
  .money__top tbody tr:hover td:first-child {
    border-top-left-radius: var(--r-sm);
    border-bottom-left-radius: var(--r-sm);
  }

  .money__projects tbody tr:hover td:last-child,
  .money__top tbody tr:hover td:last-child {
    border-top-right-radius: var(--r-sm);
    border-bottom-right-radius: var(--r-sm);
  }
}

/* The two inline buttons the page draws itself (the disclosure and the link to
 `/projects`) read the shared `.btn` radius; restating it keeps the value on
 this page's scale even if a page-local rule ever resets it. */
.money-hero__detail,
.money__specs-link-row .btn {
  border-radius: var(--r-sm);
}
</style>
