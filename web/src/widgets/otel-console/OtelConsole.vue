<!--
  «PromQL» - the console this page used to send to Grafana (owner's question,
  2026-11-29: «зачем нас куда-то перекидывать?»).

  Nothing was missing on the server: `/api/otel/query` and `/api/otel/query_range`
  have proxied Prometheus all along. What was missing was an interface, and this
  is it - one field, one button, one answer. No history, no saved queries, no
  completion: a tool, not a dashboard.

  **The mode is a switch, not a guess.** A `start`/`end` pair is not part of
  PromQL - it is a parameter of the request - so "detect a range query by the
  presence of start/end" would really mean "read the reader's mind from a
  parameter they never typed". `sum(rate(x[5m]))` is a perfectly good instant
  query and a perfectly good range query; the difference is *the question*
  ("what is it now" vs "how did it move"), and only the reader knows which one
  they are asking. So the two questions are two pressed cells of the page's own
  `.seg`, the expression is untouched by the choice, and switching re-runs it:
  the same query renders as a table in one mode and as a chart in the other.

  Five things can come back, and they are five different sentences:

    * an answer to draw       - a table for a vector, a chart for a matrix;
    * an **empty** answer     - the stack answered and selected nothing. The
      sentence names the moment or the window, never a zero;
    * a **refusal**           - a **4xx**: the proxy validated the expression and
      said no (`400 {kind: "otel"}`), or Prometheus refused the PromQL itself.
      This is the reader's own mistake, so it is printed under the field, in
      `--neg`, with the producer's exact words - a parser's `parse error at char
      5` is the only text that says where the mistake is;
    * **unavailable**         - any **5xx** (502/504 from the proxy, a
      producer's own 500/503 passed through verbatim), or a dead transport. The
      stack is not there, which is not the same sentence as "your query is
      wrong";
    * **loading**             - nothing has answered yet.

  The window is the page's (`range`), read **at the moment of the run** and
  snapshotted into the caption: a period click does not re-fire a query the
  reader may not want to re-run, and the caption then names the window the
  answer actually came from instead of silently describing the new one.

  Motion: none of its own. The result is data the reader asked for, not
  choreography; the chart grows in on the shared `chartMotion` timing like every
  other chart on the board, and there is nothing else to animate, so
  `prefers-reduced-motion` has nothing to quiet here.
-->
<template>
  <section class="panel otel-console" data-widget="otel-console">
    <header class="panel-head">
      <h2 class="otel-console__title">{{ t("obs.console.title") }}</h2>
      <div class="seg" role="group" :aria-label="t('obs.console.mode')">
        <button
          v-for="option in MODES"
          :key="option"
          type="button"
          :aria-pressed="option === mode ? 'true' : 'false'"
          :data-mode="option"
          @click="setMode(option)"
        >
          {{ t(`obs.console.mode.${option}`) }}
        </button>
      </div>
    </header>

    <form class="otel-console__form" :aria-busy="running" @submit.prevent="run">
      <input
        v-model="expr"
        class="otel-console__field mono"
        type="text"
        :aria-label="t('obs.console.field')"
        autocapitalize="off"
        autocomplete="off"
        autocorrect="off"
        spellcheck="false"
        data-console-input
      />
      <button class="btn otel-console__run" type="submit" :disabled="running" data-console-run>
        {{ running ? t("obs.console.running") : t("obs.console.run") }}
      </button>
    </form>

    <!-- The reader's own mistake, in the page's one error box: the same
         `unavailable` state every panel reports a failure through, with the
         producer's exact words in it («запрос отклонён: parse error at char
         5»). A second error shape for a typed query would be a fourth way to
         say "this did not work". -->
    <EmptyState
      v-if="shown === 'refused'"
      kind="unavailable"
      for="otel-console"
      data-console-refusal
    >
      <template #body>
        {{ t("obs.console.refused") }}:
        <span class="mono otel-console__message">{{ refusalText }}</span>
      </template>
    </EmptyState>

    <div v-else-if="shown === 'table'" class="table-wrap" data-console-table>
      <table :aria-label="t('obs.console.title')">
        <thead>
          <tr>
            <th scope="col">{{ t("obs.console.colLabels") }}</th>
            <th scope="col" class="num">{{ t("obs.console.colValue") }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.key">
            <td class="mono otel-console__labels">{{ row.labels }}</td>
            <td class="num">{{ row.value }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <BaseChart
      v-else-if="shown === 'chart'"
      ref="chart"
      :option="chartOption"
      state="ok"
      :size="size"
      data-console-chart
    />

    <EmptyState v-else-if="shown === 'loading'" kind="loading" for="otel-console">
      <template #body>{{ t("obs.console.loading") }}</template>
    </EmptyState>

    <EmptyState v-else-if="shown === 'empty'" kind="empty" for="otel-console">
      <template #body>{{ emptyText }}</template>
    </EmptyState>

    <EmptyState v-else-if="shown === 'unavailable'" kind="unavailable" for="otel-console">
      <template #body>{{ t("obs.console.unavailable") }}</template>
    </EmptyState>

    <p v-if="shown === 'table' || shown === 'chart'" class="caption" data-console-caption>
      {{ caption }}
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, unref } from "vue";

import { consoleExampleQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import { isOtelUnavailable, otelQueryOutcome, type OtelQueryResult, type OtelRefusal, type Range } from "@/shared/api";
import { registerMessages, t } from "@/shared/i18n";
import { shortTime } from "@/shared/lib";
import { BaseChart, type EChartsOption, type EChartsType } from "@/shared/ui/chart";
import { EmptyState } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { toConsoleOption } from "./model/option";
import { MODES, type ConsoleMode, type OtelConsoleProps } from "./model/props";
import { instantMomentOf, instantRowsOf, type ConsoleRow } from "./model/rows";

registerMessages("en", en);
registerMessages("ru", ru);

/** The window a range query falls back to when the page hands none down. */
const DEFAULT_RANGE: Range = { start: 0, end: 21600, step: 90 };

const props = withDefaults(defineProps<OtelConsoleProps>(), {
  range: undefined,
  windowLabel: "",
  catalog: undefined,
  size: undefined,
});

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

const mode = ref<ConsoleMode>("instant");
const running = ref(false);
/** Which run is the newest; an answer from an older one is dropped. */
let generation = 0;
/** What the last run answered with, or `null` before the first answer. */
const answer = ref<OtelQueryResult | null>(null);
const refusal = ref<OtelRefusal | null>(null);
/** The mode and window the shown answer was asked in, not the current ones. */
const ranMode = ref<ConsoleMode>("instant");
const ranWindow = ref<{ label: string; step: number }>({ label: "", step: 0 });
const unavailable = ref(false);

/** The prefilled expression: the catalogue's own, so a rename follows (R6.4). */
const expr = ref<string>(consoleExampleQuery(activeCatalog.value));

const rows = computed<ConsoleRow[]>(() =>
  instantRowsOf(answer.value?.data?.result, t("obs.console.noLabels")),
);

const chartOption = computed<EChartsOption | null>(() =>
  ranMode.value === "range"
    ? toConsoleOption(answer.value?.data?.result, reducedMotion(), t("obs.console.unnamed"))
    : null,
);

/**
 * Which of the six things the panel is showing.
 *
 * `loading` only while nothing has answered yet: a re-run keeps the previous
 * answer on screen (a table that blinks on every press is unreadable), so the
 * busy state is the button's own label and `aria-busy` on the form.
 */
const shown = computed<"loading" | "table" | "chart" | "empty" | "refused" | "unavailable">(() => {
  if (refusal.value !== null) return "refused";
  if (unavailable.value) return "unavailable";
  if (answer.value === null) return "loading";
  if (ranMode.value === "range") return chartOption.value === null ? "empty" : "chart";
  return rows.value.length === 0 ? "empty" : "table";
});

const refusalText = computed<string>(() => {
  const value = refusal.value;
  if (value === null) return "";
  return value.message === "" ? t("obs.console.refusedBare", { status: value.status }) : value.message;
});

const emptyText = computed<string>(() =>
  ranMode.value === "range"
    ? t("obs.console.emptyRange", { window: ranWindow.value.label })
    : t("obs.console.emptyInstant"),
);

/** The provenance line: what was asked, over what, and how much came back. */
const caption = computed<string>(() => {
  if (ranMode.value === "range") {
    return t("obs.console.captionRange", {
      window: ranWindow.value.label,
      step: ranWindow.value.step,
      rows: answer.value?.data?.result?.length ?? 0,
    });
  }
  const moment = instantMomentOf(answer.value);
  const at = moment === null ? "" : shortTime(new Date(moment * 1000).toISOString());
  return t("obs.console.captionInstant", { at, rows: rows.value.length });
});

/** The reader's motion preference: a console answer never has to grow. */
function reducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Runs the expression as the current mode asks it.
 *
 * A blank field is not a query: the stack would answer the proxy's `query must
 * not be empty` in a round trip, and the reader learns the same thing for free.
 *
 * **A run supersedes the one before it.** The mount run and a press of the mode
 * switch can overlap - measured 2026-11-29: an instant answer landed after the
 * range one and overwrote it, which drew "nothing selected" over a chart of
 * eight series that had arrived first. So every run takes a generation and only
 * the newest may write; the older answer is dropped, not merged.
 */
async function run(): Promise<void> {
  const expression = expr.value.trim();
  if (expression === "") return;
  const mine = ++generation;
  running.value = true;
  const window = unref(props.range) ?? DEFAULT_RANGE;
  try {
    const outcome = await otelQueryOutcome(
      expression,
      mode.value === "range" ? { start: window.start, end: window.end, step: window.step } : undefined,
    );
    if (mine !== generation) return;
    ranMode.value = mode.value;
    ranWindow.value = { label: props.windowLabel, step: window.step };
    unavailable.value = false;
    if (outcome.kind === "refused") {
      refusal.value = outcome.refusal;
      answer.value = null;
    } else {
      refusal.value = null;
      answer.value = outcome.result;
    }
  } catch (error) {
    // A dead stack is not a refused query, and the two sentences differ.
    if (!isOtelUnavailable(error)) throw error;
    if (mine !== generation) return;
    refusal.value = null;
    answer.value = null;
    unavailable.value = true;
  } finally {
    // Only the newest run owns the busy state: a dropped answer must not hand
    // the button back while its replacement is still in flight.
    if (mine === generation) running.value = false;
  }
}

/** The switch is a re-ask: the same expression, the other question. */
function setMode(next: ConsoleMode): void {
  if (mode.value === next) return;
  mode.value = next;
  void run();
}

const chart = ref<InstanceType<typeof BaseChart> | null>(null);

defineExpose({
  run,
  getInstance(): EChartsType | null {
    return chart.value?.getInstance() ?? null;
  },
});

// The first answer is asked for on mount: a console showing an empty box under a
// prefilled query would be a tutorial, and the example is worth reading.
void run();
</script>

<style scoped>
.otel-console__title {
  margin: 0;
}

/* One line: the field takes what is left, the button keeps its width so the
   label swap on a run does not move it. At a phone width the field keeps its
   own line and the button wraps under it rather than squeezing both. */
.otel-console__form {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.otel-console__field {
  flex: 1 1 240px;
  min-width: 0;
  height: 32px;
  padding: 0 var(--space-2);
  background: var(--bg-soft);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  color: var(--text);
  font-size: var(--type-small-size);
}
.otel-console__field:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

.otel-console__run {
  flex: 0 0 auto;
  min-width: 96px;
  /* The field's own height (`TasksPage`'s `.field input`), not `.btn`'s 28: a
     field and the button that submits it are one control and their edges have
     to agree. */
  height: 32px;
  justify-content: center;
}

/* The upstream's own words are machine text: monospace so a parser's
   `parse error at char 5` reads as the stack wrote it, at the body's size so it
   wraps inside the box instead of pushing past it, and at `--text` because it
   is the one actionable part of the sentence. */
.otel-console__message {
  color: var(--text);
  font-size: var(--type-micro-size);
  word-break: break-word;
}

/* A label set is long and unbroken: it wraps inside the cell instead of
   pushing the value column off the panel at 390 px. */
.otel-console__labels {
  white-space: normal;
  word-break: break-word;
  color: var(--muted);
}

/* The global `thead th` sticks to the 64 px application bar, which is right for
   a long table the page scrolls past. A console answer is a handful of rows
   inside one panel, so the head stays where it is written - the same rule, and
   the same reason, as «Список сессий». */
.otel-console :deep(thead th) {
  position: static;
}
</style>
