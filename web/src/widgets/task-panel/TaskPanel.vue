<!--
  The task side panel (frontend-vue item 21): every field of one ledger row,
  the way the legacy `openTask` laid it out - the chips that read a task's
  state at a glance, the violation note, then the seven field groups. One thing
  is new, and it is the item's own requirement (R9.6): a "task trace" link
  that opens Grafana Explore over Tempo with `traceQlByTask(key)` - the row's
  spans, nothing else. A `null` grafana base is a sentence, not an error: the
  link is absent and the panel carries on (the acceptance's negative).

  The panel is a view, not a store: the page hands it the selected derived row
  and the Grafana base, and it renders exactly what it is given. The row is
  never decorated here - `entities/task` owns the derived fields - and a
  `<volatile>` field reads as a dash with its reason in the tooltip, never as
  a throw or a zero (Requirements 4.5, 7.1).
-->
<template>
  <!-- The drawer is mounted on `body`, not where the page sits: the shell's
       view box carries the entry animation's transform, and a transformed
       ancestor becomes the containing block of `position: fixed` - the panel
       would scroll away with the table it is meant to float over.

       Both surfaces enter and leave through a `<Transition>`, because a drawer
       that fades away in one frame is a flash, not a dismissal: the scrim fades,
       the panel slides from the window's right edge - its own width, so the
       move is the same on a 1440 desktop and a 390 phone - and leaving runs the
       same two paths in reverse, quicker (the reader has already decided). -->
  <Teleport to="body">
    <Transition name="scrim">
      <div v-if="row" class="scrim" @click="emit('close')" />
    </Transition>
    <Transition name="drawer">
      <aside
        v-if="row"
        class="task-panel"
        data-task-panel
        :aria-label="t('panel.aria')"
      >
        <div class="panel-head">
          <h2>{{ row.task }} <span class="mono dim">{{ row.repo }}</span></h2>
          <button type="button" class="btn" @click="emit('close')">{{ t('panel.close') }}</button>
        </div>

        <div class="chips">
          <span
            v-for="chip in chips"
            :key="chip.label"
            class="chip"
            :class="'chip-' + chip.status"
            :title="chip.title || undefined"
            >{{ chip.label }}</span
          >
        </div>

        <p v-if="breaksText" class="revert-note">{{ breaksText }}</p>
        <p v-else class="caption">{{ t('panel.noViolation') }}</p>
        <p v-if="row.isPriced" class="caption dim">{{ t('money.overheadExcluded') }}</p>

        <a
          v-if="traceUrl"
          class="task-trace"
          :href="traceUrl"
          target="_blank"
          rel="noopener"
          :title="traceTitle"
          >{{ t('panel.trace') }}</a
        >

        <p class="caption">{{ t('panel.caption') }}</p>

        <section v-for="group in groups" :key="group.titleKey" class="task-panel__group">
          <h3 class="group">{{ t(group.titleKey) }}</h3>
          <div class="kv">
            <template v-for="field in group.fields" :key="field.key">
              <div class="kv-row" :data-field="field.key">
                <div class="k" :title="field.key">{{ field.label }}</div>
                <div class="v" :class="field.cls" :title="field.title || undefined">
                  <span v-if="field.chip" class="chip" :class="'chip-' + field.chip.status">{{
                    field.chip.label
                  }}</span>
                  <template v-else>{{ field.text }}</template>
                </div>
              </div>
            </template>
          </div>
        </section>
      </aside>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from "vue";

import { exploreUrl, traceQlByTask } from "@/entities/grafana-link";
import type { DerivedTaskRow } from "@/entities/task";
import { DASH, int, localDateTime, moneyExact, num } from "@/shared/lib";
import { t } from "@/shared/i18n";

import { acquireScrollLock, releaseScrollLock } from "./model/scroll-lock";

export interface TaskPanelProps {
  /** The selected row, derived fields included; `null` renders nothing. */
  row: DerivedTaskRow | null;
  /** The Grafana base, or `null` when there is none: no link, working panel. */
  grafanaBase: string | null;
}

const props = defineProps<TaskPanelProps>();
const emit = defineEmits<{ close: [] }>();

/* ------------------------------------------------------------------ */
/* the page behind the drawer                                          */
/* ------------------------------------------------------------------ */

/**
 * The page's scroll is stopped while a drawer is open, and the width the
 * scrollbar held is given back as padding, so the table does not jump sideways
 * the moment the panel opens or closes.
 *
 * The lock itself is `./model/scroll-lock`: one lock for the product, counted
 * and restoring what `html` already said. It cannot live in this file - a
 * `<script setup>` binding is created per instance, so a counter declared here
 * would be one counter per drawer and two panels would each believe they held
 * the page alone. What is per instance is the flag below: this panel pairs
 * exactly one acquire with exactly one release, whatever the prop does.
 */

/**
 * Whether **this** panel holds a share. The pair is per instance so a panel
 * mounted closed never releases a lock a different panel took, and one that
 * opens twice in a row cannot leave half a hold behind.
 */
let holdsLock = false;

function holdScrollLock(): void {
  if (holdsLock) return;
  holdsLock = true;
  acquireScrollLock();
}

function dropScrollLock(): void {
  if (!holdsLock) return;
  holdsLock = false;
  releaseScrollLock();
}

// The row is the drawer: `null` means closed, and the page scrolls again. The
// lock is released at once on close, not when the slide finishes - a reader
// whose hand is already on the wheel should not be held for 180 ms.
watch(
  () => props.row !== null,
  (open) => {
    if (open) holdScrollLock();
    else dropScrollLock();
  },
  { immediate: true },
);

// A page that navigates away with the drawer open must not leave the shell
// unscrollable - its own hold is given back, and only its own.
onBeforeUnmount(dropScrollLock);

/** A field's row in the `kv` grid: the label's value, and how to read it. */
interface PanelValue {
  text: string;
  /** Extra classes on the value cell (`missing`, `viol`). */
  cls: string;
  /** The tooltip that explains a dash or an exact figure. */
  title: string;
  /** A status chip (outcome, verdict) rendered instead of the raw text. */
  chip: { status: string; label: string } | null;
}

/** One rendered field row: the value view plus its key and label. */
interface PanelFieldView extends PanelValue {
  key: string;
  label: string;
}

/** One rendered group: its title key and its formatted fields. */
interface PanelGroupView {
  titleKey: string;
  fields: PanelFieldView[];
}

/** The field groups, in the order the legacy panel laid them out. */
const PANEL_GROUPS: ReadonlyArray<{ titleKey: string; fields: readonly string[] }> = [
  { titleKey: "group.identity", fields: ["key", "repo", "task", "taskNum", "spec", "base", "baseCommit", "mergeHead", "runId", "parent", "outcome", "mode"] },
  { titleKey: "group.rounds", fields: ["attempts", "continuations", "workFailed", "workWithExit", "gateRounds", "fixRounds", "deepGates", "finalVerdict"] },
  { titleKey: "group.time", fields: ["minutesToFirstGate", "minutesTotal", "workMinutesSum", "workMinutesMax", "tzUnknown"] },
  { titleKey: "group.cost", fields: ["costRub", "costWorkRub", "costGateRoutineRub", "costGateDeepRub", "costCoverage", "costUnfiltered", "costForeign"] },
  { titleKey: "group.tokens", fields: ["tokensIn", "tokensOut", "cacheRead"] },
  { titleKey: "group.credits", fields: ["credits", "creditsWork", "creditsGate", "creditCap", "overCap"] },
  { titleKey: "group.runtime", fields: ["runtime", "model", "agent", "effort", "createdAt"] },
];

/** Value shapes the formatter branches on, exactly as the legacy panel did. */
const MINUTE_KEYS = new Set(["minutesToFirstGate", "minutesTotal", "workMinutesSum", "workMinutesMax"]);
const RUB_KEYS = new Set(["costRub", "costWorkRub", "costGateRoutineRub", "costGateDeepRub"]);
const CREDIT_KEYS = new Set(["credits", "creditsWork", "creditsGate", "creditCap"]);
const TOKEN_KEYS = new Set(["tokensIn", "tokensOut", "cacheRead"]);

/** The outcome's chip colour: the same map the legacy badge used. */
function outcomeStatus(outcome: unknown): string {
  const status: Record<string, string> = { merged: "green", closed: "neutral", active: "blue", open: "yellow" };
  return typeof outcome === "string" ? (status[outcome] ?? "neutral") : "neutral";
}

/** The verdict's chip colour: approved reads green, requested changes red. */
function verdictStatus(verdict: unknown): string {
  if (verdict === "APPROVED") return "green";
  if (verdict === "CHANGES REQUESTED") return "red";
  return "neutral";
}

/** A finite number, or `null` - absence is not a measurement of zero. */
function numOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** A finite number, or the stand-in the caller names. */
function numOr(value: unknown, standIn: number): number {
  return numOrNull(value) ?? standIn;
}

/** A value a formatter prints as "missing", with its reason as the tooltip. */
function missingValue(key: string): PanelValue {
  const title = RUB_KEYS.has(key) || TOKEN_KEYS.has(key) ? t("value.notPriced") : t("field.missing");
  return { text: DASH, cls: "missing", title, chip: null };
}

/** The coverage cell: priced dispatches of all dispatches, never a zero. */
function coverageView(row: DerivedTaskRow): PanelValue {
  const priced = numOrNull(row["costPriced"]);
  const unpriced = numOrNull(row["costUnpriced"]);
  if (priced === null && unpriced === null) {
    return { text: DASH, cls: "missing", title: t("value.notPriced"), chip: null };
  }
  const known = (priced ?? 0) + (unpriced ?? 0);
  return {
    text: t("field.costCoverageValue", { priced: int(priced ?? 0), total: int(known) }),
    cls: "",
    title: t("value.notPriced"),
    chip: null,
  };
}

/** One field's row: the legacy `fieldValue`, branch for branch. */
function fieldValue(key: string, row: DerivedTaskRow): PanelValue {
  if (key === "costCoverage") return coverageView(row);
  const value = row[key];
  if (value === null || value === undefined || value === "") return missingValue(key);
  if (typeof value === "boolean") return { text: value ? t("bool.yes") : t("bool.no"), cls: "", title: "", chip: null };
  if (MINUTE_KEYS.has(key)) return { text: `${num(value, 1)} ${t("unit.min")}`, cls: "", title: "", chip: null };
  /* Rubles carry four decimals here: 0.4 and 0.44 are different tasks. */
  if (RUB_KEYS.has(key)) return { text: moneyExact(value), cls: "", title: t("field.creditsTitle"), chip: null };
  /* Kiro credits are not rubles and never borrow the ruble sign. */
  if (CREDIT_KEYS.has(key)) return { text: `${num(value, 3)} ${t("unit.credits")}`, cls: "", title: "", chip: null };
  if (TOKEN_KEYS.has(key)) {
    if (value === 0 && key !== "cacheRead") return missingValue(key);
    /* Grouped with the catalogue's no-break space, like every other figure on
       the page: the thin space the legacy `exactNum` used is gone (R6.7). */
    return { text: int(value), cls: "", title: "", chip: null };
  }
  /* The panel is read beside the reader's own clock: the local stamp, not the
     UTC prefix of the ISO string (which printed three hours behind it). */
  if (key === "createdAt") return { text: localDateTime(value), cls: "", title: "", chip: null };
  if (key === "outcome") {
    return { text: "", cls: "", title: "", chip: { status: outcomeStatus(value), label: String(value) } };
  }
  if (key === "finalVerdict") {
    return { text: "", cls: "", title: "", chip: { status: verdictStatus(value), label: String(value) } };
  }
  return { text: String(value), cls: "", title: "", chip: null };
}

/** The legacy `fieldViolation`: a value the rules say is out of band. */
function fieldViolation(key: string, row: DerivedTaskRow): boolean {
  if (key === "workMinutesMax") return numOr(row["workMinutesMax"], 0) > 30;
  if (key === "continuations") return numOr(row["continuations"], 0) > 0;
  if (key === "minutesToFirstGate") return numOr(row["minutesToFirstGate"], 0) > 90;
  if (key === "costRub") return row["costReported"] !== null && row["costReported"] !== undefined && !row.isPriced;
  return false;
}

/** One group rendered: its title and its fields, values formatted. */
function groupView(group: { titleKey: string; fields: readonly string[] }, row: DerivedTaskRow): PanelGroupView {
  return {
    titleKey: group.titleKey,
    fields: group.fields.map((key): PanelFieldView => {
      const value = fieldValue(key, row);
      const cls = [value.cls, fieldViolation(key, row) ? "viol" : ""].filter(Boolean).join(" ");
      return { key, label: t(`field.${key}`), text: value.text, cls, title: value.title, chip: value.chip };
    }),
  };
}

/** The row's key as a link can spell it; a row without one has no trace. */
function keyOf(row: DerivedTaskRow): string {
  return typeof row["key"] === "string" ? row["key"] : "";
}

/** The status chips above the notes: outcome, violations, and the warnings. */
const chips = computed(() => {
  const row = props.row;
  if (row === null) return [];
  const kinds = Array.isArray(row["violationKinds"]) ? row["violationKinds"].map((kind) => String(kind)) : [];
  const list: Array<{ status: string; label: string; title: string }> = [
    { status: outcomeStatus(row["outcome"]), label: String(row["outcome"] ?? "unknown"), title: "" },
    ...kinds.map((kind) => ({ status: "red", label: t(`kind.${kind}`), title: kind })),
  ];
  if (row["tzUnknown"] === true) list.push({ status: "yellow", label: t("panel.tzUnknown"), title: "" });
  if (row["overCap"] === true) list.push({ status: "red", label: t("panel.overCap"), title: "" });
  /* Rubles were counted but the model was unknown, so the role split is a
     best effort and the task says so instead of looking exact. */
  if (numOr(row["costUnfiltered"], 0) > 0) {
    list.push({
      status: "yellow",
      label: t("panel.unfilteredChip", { n: numOr(row["costUnfiltered"], 0) }),
      title: t("panel.unfilteredTitle"),
    });
  }
  return list;
});

/** The violation note, or `null` when the task broke no rule. */
const breaksText = computed<string | null>(() => {
  const row = props.row;
  if (row === null) return null;
  const kinds = Array.isArray(row["violationKinds"]) ? row["violationKinds"].map((kind) => String(kind)) : [];
  if (kinds.length === 0) return null;
  return t("panel.breaks", { kinds: kinds.map((kind) => t(`kind.${kind}`)).join(", ") });
});

/** The Tempo Explore URL for this task's spans; `null` when there is no base. */
const traceUrl = computed<string | null>(() => {
  if (props.row === null || props.grafanaBase === null) return null;
  return exploreUrl(props.grafanaBase, { datasource: "tempo", expr: traceQlByTask(keyOf(props.row)) });
});

/** The raw predicate in the tooltip: a query a reader can copy. */
const traceTitle = computed(() => (props.row === null ? "" : traceQlByTask(keyOf(props.row))));

/** The seven groups, formatted against the selected row. */
const groups = computed<PanelGroupView[]>(() => {
  const row = props.row;
  return row === null ? [] : PANEL_GROUPS.map((group) => groupView(group, row));
});
</script>

<style scoped>
/* The drawer and its scrim. Two surfaces, two paths, one rule each:
 *
 *   * the scrim only fades. It is a dimmer, not a surface, and a dimmer that
 *     snaps on in one frame is the flicker this drawer shipped with;
 *   * the panel only slides, from its own right edge (`translateX(100%)` is its
 *     width, 480 px or 94 vw), and never fades: a surface that is half
 *     transparent while sliding reads as a flash, not as a panel arriving.
 *
 * Both run on `--ease-out`; the panel takes `--dur-drawer` (240 ms) coming in
 * and `--dur-overlay` (180 ms) going out, and the scrim takes the shorter one
 * both ways. `prefers-reduced-motion` keeps the states and drops the motion. */
.scrim {
  position: fixed;
  inset: 0;
  background: rgba(4, 7, 11, 0.55);
  z-index: 20;
}

.scrim-enter-active,
.scrim-leave-active {
  transition: opacity var(--dur-overlay) var(--ease-out);
}

.scrim-enter-from,
.scrim-leave-to {
  opacity: 0;
}

.task-panel {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(480px, 94vw);
  margin: 0;
  /* The right edge is the window's edge, so only the left side is a real
     corner of the surface - and it is rounded like every other surface. */
  border-radius: var(--radius) 0 0 var(--radius);
  border-left: 1px solid var(--line);
  z-index: 21;
  overflow-y: auto;
  overscroll-behavior: contain;
  background: var(--bg-soft);
  padding: 16px 18px 40px;
  box-shadow: -24px 0 48px -28px #000;
}

.drawer-enter-active {
  transition: transform var(--dur-drawer) var(--ease-out);
}

.drawer-leave-active {
  transition: transform var(--dur-overlay) var(--ease-out);
}

.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(100%);
}

@media (prefers-reduced-motion: reduce) {
  .scrim-enter-active,
  .scrim-leave-active,
  .drawer-enter-active,
  .drawer-leave-active {
    transition: none;
  }
}

/* The sticky head keeps the close button reachable from any scroll depth. */
.task-panel .panel-head {
  position: sticky;
  top: -16px;
  z-index: 1;
  background: var(--bg-soft);
  padding: 10px 0 8px;
  margin: -16px 0 10px;
  border-bottom: 1px solid var(--line);
}

.task-panel h2 {
  text-transform: none;
  font-size: 14px;
  color: var(--text);
  letter-spacing: 0;
  overflow-wrap: anywhere;
}

.task-panel .chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 10px 0 2px;
}

.revert-note {
  color: #ffb3b3;
  font-size: 12px;
  margin-top: 6px;
}

/* The one new affordance: the task's spans in Tempo, one link, no chrome. */
.task-trace {
  display: inline-block;
  margin: 2px 0 0;
  font-size: 12px;
}

.task-trace:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.task-panel__group .group {
  margin: 14px 0 4px;
}

/* The field pairs: one row each, its own hairline on top, so a `data-field`
   anchor is exactly the label/value pair a reader sees. */
.task-panel .kv {
  display: block;
}

.task-panel .kv-row {
  display: grid;
  grid-template-columns: 132px minmax(0, 1fr);
  border-top: 1px solid var(--line-soft);
}

.task-panel .kv-row > div {
  padding: 5px 0;
  font-size: var(--type-small-size);
}

.task-panel .kv .k {
  color: var(--muted);
  overflow-wrap: anywhere;
}

.task-panel .kv .v {
  font-family: var(--mono);
  word-break: break-all;
}

.task-panel .kv .v.viol {
  color: #ffbaba;
}

.task-panel .kv .v.missing {
  color: var(--dim);
}
</style>
