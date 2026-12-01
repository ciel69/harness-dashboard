<!--
  The «Правила» view (frontend-vue item 22): the rule registry, ported cell by
  cell from `renderRules` in `src/main.js`.

  One panel, one table, three sources, each one owned by its own block
  (live-dashboard task 12) and each read only while that block has arrived
  (`store.has`, requirement 5.9) - a source whose block has not delivered
  renders its existing empty state, never a sibling's number (Requirement 4.5):

    * `rules[]` - the registry itself, one row per rule, carried by `rules.list`;
    * `summary.violations.byRule[]` - the ledger's count behind each metric,
      carried by `overview.violations`;
    * the `reviews[].decide[]` entry for a rule, walking the reviews from the
      newest back, exactly as the legacy `decisionFor` did - that entry owns
      the row's «before → after», its verdict and its reason; carried by
      `review.list`.

  The verdict chip is the legacy `VERDICT_CLASS` map, the status chip the
  legacy status colours, and a reverted row carries the revoke command the old
  page showed: the dashboard renders it, the owner runs it. Every sentence is
  the legacy dictionary's; the slice owns no key of its own yet, and its
  `i18n/` catalogues are the empty slot for the first one it does.

  On the live path (`live-dashboard` task 12) the panel's presence test is the
  registry's own block (`store.has(["rules.list"])`) - the substitution every
  migrated page makes for `board.data !== null`. The other two blocks only fill
  their columns: a page opened before `review.list` or `overview.violations`
  lands shows those columns' existing empty state instead of going blank
  (requirement 7.6), and a registry that has not arrived yet renders nothing,
  the shell owning the loading chrome.
-->
<template>
  <section v-if="hasRules" class="panel" data-rules-root data-section="data">
    <header class="panel-head">
      <h2>{{ t("rules.title") }}</h2>
      <span class="muted rules-count">{{ countLine }}</span>
    </header>
    <BlockError v-if="rulesError !== null" :code="rulesError" />
    <p class="caption">{{ t("rules.caption") }}</p>

    <div class="table-wrap">
      <p v-if="rows.length === 0" class="empty-cell">{{ t("rules.empty") }}</p>
      <table v-else>
        <thead>
          <tr>
            <th>{{ t("rules.colRule") }}</th>
            <th>{{ t("rules.colStatus") }}</th>
            <th>{{ t("rules.colMetric") }}</th>
            <th class="num">{{ t("rules.colBeforeAfter") }}</th>
            <th>{{ t("rules.colVerdict") }}</th>
            <th class="num">{{ t("rules.colCost") }}</th>
            <th>{{ t("rules.colWhere") }}</th>
            <th>{{ t("rules.colRevert") }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="row.id"
            :data-rule="row.id"
            :class="{ 'row-revert': row.reverted }"
          >
            <td class="rule-cell">
              <div class="mono strong">{{ row.id }}</div>
              <div v-if="row.body !== ''" class="muted rule-text">{{ row.body }}</div>
            </td>
            <td><span class="chip" :class="row.statusChip">{{ row.status }}</span></td>
            <td class="mono metric-cell" :data-block-error="row.ledgerError ?? undefined">
              {{ row.metric }}
              <div v-if="row.measured !== ''" class="dim">{{ row.measured }}</div>
            </td>
            <td class="num">
              {{ row.before }} <span class="dim">→</span> {{ row.after }}
              <div v-if="row.nAfter !== null" class="dim n-after">n={{ row.nAfter }}</div>
            </td>
            <td>
              <span class="chip" :class="row.verdictChip">{{ row.verdict }}</span>
              <div v-if="row.reason !== ''" class="dim reason-cell">{{ row.reason }}</div>
            </td>
            <td class="num">{{ row.cost }}</td>
            <td class="dim mono where-cell">
              {{ row.where }}
              <div v-if="row.thresholds !== ''">{{ row.thresholds }}</div>
            </td>
            <td>
              <div v-if="row.reverted" class="code-block">
                <code>{{ row.revoke }}</code>
                <button
                  type="button"
                  class="copy-btn"
                  :data-copy="row.revoke"
                  @click="onCopy"
                >
                  {{ t("app.copy") }}
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="caption">{{ t("rules.foot") }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { useAppState } from "@/entities/app-state";
import { t } from "@/shared/i18n";
import { DASH, int, money } from "@/shared/lib";
import { BlockError } from "@/shared/ui/empty";

/** A payload block as a record, or `{}` for anything that is not one. */
function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/** A string field, or `""` for anything else. */
function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/**
 * A decision's count as text: a JSON number goes through `int`, so `10154`
 * prints `10 154`; anything else prints as it came, because an unparseable
 * record must not be replaced by the dash that would hide it (the error table
 * in `.opencode/specs/board-number-rule/design.md`).
 */
function countCell(value: unknown): string {
  if (value === null || value === undefined) return DASH;
  return typeof value === "number" ? int(value) : String(value);
}

/** The chip class a verdict gets - the legacy `VERDICT_CLASS` map, in full. */
const VERDICT_CLASS: Record<string, string> = {
  keep: "chip-green",
  revert: "chip-red",
  gathering: "chip-blue",
  unmeasured: "chip-neutral",
  "awaiting-probe": "chip-yellow",
  unknown: "chip-neutral",
};

function chipClass(verdict: string): string {
  return VERDICT_CLASS[verdict] ?? "chip-neutral";
}

/** The chip class a status gets - the legacy status colours. */
function statusChipClass(status: string): string {
  if (status === "active") return "chip-green";
  if (status === "legacy") return "chip-neutral";
  if (status === "reverted") return "chip-red";
  return "chip-yellow";
}

/**
 * The legacy `ruleVerdict`: a reverted rule is a revert, a review's decision
 * wins over the rule's own status, and a rule with neither is read off its
 * status alone.
 */
function ruleVerdict(rule: Record<string, unknown>, decision: Record<string, unknown> | null): string {
  if (rule.status === "reverted") return "revert";
  if (decision !== null && typeof decision.verdict === "string" && decision.verdict !== "") {
    return decision.verdict;
  }
  if (rule.status === "active") return "gathering";
  if (rule.status === "legacy") return "unmeasured";
  if (rule.status === "proposed") return "awaiting-probe";
  return "unknown";
}

/** The legacy threshold line: only the three keys the harness review reads. */
function thresholdsLine(thresholds: Record<string, unknown>): string {
  const parts: string[] = [];
  if (thresholds.min_tasks !== undefined) parts.push(`min_tasks ${String(thresholds.min_tasks)}`);
  if (thresholds.min_drop !== undefined) parts.push(`min_drop ${String(thresholds.min_drop)}`);
  if (thresholds.max_fix_rise !== undefined) {
    parts.push(`max_fix_rise ${String(thresholds.max_fix_rise)}`);
  }
  return parts.join(" \u00b7 ");
}

const board = useAppState();

/** The three blocks this page declares in `route.blocks` (design's table). */
const RULES_BLOCK = "rules.list";
const VIOLATIONS_BLOCK = "overview.violations";
const REVIEWS_BLOCK = "review.list";

/** Whether the registry block has arrived; the panel and the table follow it. */
const hasRules = computed(() => board.has([RULES_BLOCK]));

/**
 * The failure frames of the two blocks that own a section here (foundation
 * R17.3). `rules.list` paints its error inside the panel it builds, so the
 * line only exists once the registry itself is there; a `overview.violations`
 * failure leaves the ledger column at `DASH` with the code on the cell, which
 * is the one place that column can carry it.
 */
const rulesError = computed(() => board.blockError(RULES_BLOCK)?.code ?? null);
const ledgerError = computed(() => board.blockError(VIOLATIONS_BLOCK)?.code ?? null);

/** The registry, one record per rule; anything but an array reads as empty. */
const rules = computed<Record<string, unknown>[]>(() =>
  board.has([RULES_BLOCK]) ? board.asArray(board.data?.rules).map(record) : [],
);

/**
 * `summary.violations.byRule`, keyed by rule id the way the legacy page did,
 * and only while `overview.violations` - the block that carries the path - has
 * arrived; without it every row falls back to the ledger's empty state.
 */
const byRuleCounts = computed(() => {
  const entries = board.has([VIOLATIONS_BLOCK])
    ? board.asArray(record(record(board.data?.summary).violations).byRule).map((entry) => record(entry))
    : [];
  return new Map(entries.map((entry) => [text(entry.id), entry]));
});

/** Every review, oldest first; the newest one decides. Empty without `review.list`. */
const reviews = computed(() => (board.has([REVIEWS_BLOCK]) ? board.asArray(board.data?.reviews) : []));

/** The newest review, or `null` before one lands. */
const latest = computed(() =>
  reviews.value.length > 0 ? record(reviews.value[reviews.value.length - 1]) : null,
);

/** The legacy `decisionFor`: walk the reviews newest-first, the first hit wins. */
function decisionFor(id: string): Record<string, unknown> | null {
  for (let index = reviews.value.length - 1; index >= 0; index -= 1) {
    const found = board
      .asArray(record(reviews.value[index]).decide)
      .find((entry) => record(entry).id === id);
    if (found !== undefined) return record(found);
  }
  return null;
}

/** The head line: `{n} rules · 2 active · 1 legacy`, plus the review tail. */
const countLine = computed(() => {
  const byStatus: Record<string, number> = {};
  for (const rule of rules.value) {
    const status = text(rule.status) || "unknown";
    byStatus[status] = (byStatus[status] ?? 0) + 1;
  }
  // The counts are formatted **before** `t()`: a sentence interpolates the
  // formatter's string, never a raw number, so a registry of 10 154 rules reads
  // grouped (D-2, R1.1). The established pattern is `specs-in-flight`'s
  // `cards.ts`.
  const by =
    Object.keys(byStatus)
      .sort()
      .map((key) => `${int(byStatus[key])} ${key}`)
      .join(" \u00b7 ") || DASH;
  const head = t("rules.count", { n: int(rules.value.length), by });
  const tail =
    latest.value !== null
      ? t("rules.tailDecisions", { date: text(latest.value.date) })
      : t("rules.tailNone");
  return `${head}${tail}`;
});

/** One derived row; the template only prints. */
interface RuleRow {
  id: string;
  body: string;
  status: string;
  statusChip: string;
  metric: string;
  measured: string;
  /** The ledger block's failure code, hung on the cell that reads it. */
  ledgerError: string | null;
  before: string;
  after: string;
  nAfter: string | null;
  verdict: string;
  verdictChip: string;
  reason: string;
  cost: string;
  where: string;
  thresholds: string;
  reverted: boolean;
  revoke: string;
}

const rows = computed<RuleRow[]>(() =>
  rules.value.map((rule) => {
    const id = text(rule.id);
    const decision = decisionFor(id);
    const verdict = ruleVerdict(rule, decision);
    const reverted = verdict === "revert";
    const before = countCell(decision?.before);
    const after = countCell(decision?.after);
    const ledgerCount = byRuleCounts.value.get(id);
    // Absent is not zero: a block that never arrived, and one whose frame
    // failed, print the dash rather than a count nobody measured.
    const measured =
      ledgerError.value !== null || ledgerCount === undefined
        ? DASH
        : ledgerCount.computable
          // The count goes through `countCell`, the page's formatter for a
          // decision count: `10 154` grouped, never a raw number in a sentence
          // (`t()` only runs `String()` on it). `tv` handed the number through
          // untouched, which is how the ledger cell printed `10154`.
          ? t("rules.inLedger", { n: countCell(ledgerCount.count) })
          : t("rules.fromLedgerNa");
    return {
      id,
      body: text(rule.text),
      status: text(rule.status) || "unknown",
      statusChip: statusChipClass(text(rule.status)),
      metric: text(rule.metric) || DASH,
      measured,
      ledgerError: ledgerError.value,
      before,
      after,
      nAfter:
        decision !== null && decision.tasks_after !== undefined
          ? countCell(decision.tasks_after)
          : null,
      verdict,
      verdictChip: chipClass(verdict),
      reason: decision !== null && typeof decision.reason === "string" ? decision.reason : "",
      // The cost is money, so it takes the money formatter: `num(v, 2)` lost the
      // third digit that tells 0,43 from 0,47, and spelled the unit with a
      // breakable space. A null cost stays a bare dash, never "0,00 ₽".
      cost: rule.costPerTaskMin === null ? DASH : money(rule.costPerTaskMin),
      where: text(rule.where) || DASH,
      thresholds: thresholdsLine(record(rule.thresholds)),
      reverted,
      revoke: `harness-review.ps1 -Revoke ${id} -Apply`,
    };
  }),
);

/** The legacy copy affordance: clipboard first, the code selected as a fallback. */
async function onCopy(event: MouseEvent): Promise<void> {
  const button = event.currentTarget;
  if (!(button instanceof HTMLElement)) return;
  const command = button.dataset["copy"] ?? "";
  try {
    await navigator.clipboard.writeText(command);
    flash(button);
  } catch {
    selectCodeOf(button);
  }
}

/** `flash`: the legacy 1.1 s confirmation swap on the button itself. */
function flash(button: HTMLElement): void {
  const original = button.textContent;
  button.textContent = t("app.copied");
  window.setTimeout(() => {
    button.textContent = original;
  }, 1100);
}

/** A host without a clipboard (or a non-secure origin) gets the text selected. */
function selectCodeOf(button: HTMLElement): void {
  try {
    const code = button.parentElement?.querySelector("code");
    if (code === null || code === undefined) return;
    const range = document.createRange();
    range.selectNodeContents(code);
    const selection = window.getSelection();
    if (selection === null) return;
    selection.removeAllRanges();
    selection.addRange(range);
  } catch {
    /* no selection support: the command is still on screen to copy by hand. */
  }
}
</script>

<style scoped>
/* `tables.css` pins the header under the 64 px application bar, but a
   `.table-wrap` is itself a scrollport, so the header is displaced 64 px down
   and covers the first registry row. The wrapper scrolls sideways at 390 px
   and never down, so the header stays in flow inside it. */
.table-wrap thead th {
  top: 0;
}

/* The legacy cell widths of `renderRules`, moved from inline styles to rules:
   the wide cells wrap, everything else stays on one line. */
.rule-cell {
  white-space: normal;
  min-width: 200px;
  max-width: 340px;
}
.rule-text {
  font-size: 11px;
}
.metric-cell {
  font-size: 10.5px;
}
.n-after {
  font-size: 10px;
}
.reason-cell {
  font-size: 10.5px;
  white-space: normal;
  max-width: 260px;
  margin-top: 3px;
}
.where-cell {
  font-size: 10px;
  white-space: normal;
  max-width: 220px;
}
</style>
