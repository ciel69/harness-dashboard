<!--
  «Наблюдаемость» (frontend-vue task 17, R8.6 + R11.4; redesign-observability
  R11-R12): the OTel views over one shared window, the session list that leads
  into a single session, the coverage matrix and the one door that is still a
  door.

  The page absorbed «Агенты» (D-4): that page is now a redirect here, its
  sessions view is the one instance on the board (R11.5), and its developer
  notes are gone from the interface (`docs/frontend.md`, R12.1).

  **Nothing on this page is typed and nothing is run by hand.** The owner's
  verdict, twice: first «зачем нас куда-то перекидывать?» (the data the server
  already proxies should be drawn here), then, on the PromQL console this page
  briefly carried, «зачем мне самому что-то писать, если это уже готовый
  дашборд?» - a field for an expression is Grafana Explore inside our page, and
  it asks the reader to be a query author. So the console is gone (slice,
  catalogue keys and tests with it) and every panel asks its own curated
  question through `entities/otel`. The server's `/api/otel/*` proxy stays: it
  is what makes the panels possible, and it is what the page reads.

  Composition, not drawing: the views own their own panels, states, requests
  and 30 s auto-refresh (`useRangeQuery`'s poller, paused on a hidden tab);
  this page owns exactly the things they cannot - the one window they all read
  (`useMetricRange`, fed to every view through the same ref), the order the
  panels appear in, and the sentence of the one remaining Grafana card.

  The order is a reading order: the two charts first (latency, cost), then the
  two counts of the window (sessions, retries), then what a run is made of
  (TTFT, tokens), then the list that is a door into one session, then the
  quality of the data itself, then the one thing this page cannot draw.

  **The window is a band, not a section.** `MetricRange` is a control built from
  local state: it has no request, so it has none of the four states a section
  has, and a panel frame around it would promise an empty state that cannot
  exist (foundation, "Пустая секция"). It sits in one line under the shell's
  own page title - the title belongs to `TopBar`, the control belongs here, and
  the hairline under the band is what makes the two read as one header rather
  than as a control floating above a column of panels.

  The window binding is `metricRange.range`, reached through the state object
  on purpose. A top-level `range` binding would be unwrapped by the template
  and hand the views a plain object; «Покрытие» watches the ref itself, so it
  would never hear a period change again. Nested access passes the computed
  ref as-is - the same object identity every view's watcher holds.

  **What used to be three Grafana cards, and is not any more.** The owner asked
  why the page sent him away to read data this server already proxies, and the
  answer was that the interface was missing, not the data. Two of the three
  cards became panels: the tokens dashboard is «Токены по типам» (the same
  `sum by (type)` over the same counter, which `ops/otel/series-map.json` has
  carried all along), and the third card's one useful question - what the stack
  holds at all - is now asked by the six panels themselves. The caption that
  said «произвольные запросы живут в Grafana, а не на этой странице» went with
  them: it stopped being true the moment the page could ask.

  What is left is Explore: Tempo, and it is a door for a real reason: a trace is
  a tree of spans, not a time series, and this page draws no trace. The card
  says so in one sentence instead of pretending otherwise.

  Grafana's base still arrives from `GET /api/otel/config` once per load
  (`useGrafanaBase`); while it is `null` the card is hidden and the block says
  «Grafana недоступна» - the views are untouched by any of it.

  The card is `grafana-card` from `app/styles/link-cards.css`, the same door
  `#/session/:id` draws: one shape for one destination, on every page
  (W-26, W-27).
-->
<template>
  <section class="obs-page">
    <div class="obs-page__band">
      <MetricRange
        :period="metricRange.period.value"
        @select="metricRange.setPeriod"
        @refresh="metricRange.refresh"
      />
    </div>

    <!-- «Задержка» leads this row because it is the only panel with two
         surfaces inside it: the grid's wide track is the first column, and a
         trend beside a ranking needs it. «Стоимость» takes the narrow track -
         one series per currency and a legend read fine at 440 px (measured at
         1440) - and the row stretches both cards to one height, so the taller
         ranking never leaves a bare gap between them. -->
    <div class="panel-grid">
      <OtelToolLatency
        :range="metricRange.range"
        :catalog="activeCatalog"
        :window-label="windowLabel"
      />
      <OtelCost :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
    </div>

    <!-- The two counts of the window. Both are one number about the whole
         window, not a rate per step: their counters are sparse, and a rate over
         a 90 s step answered zero for six hours while 56 sessions had started
         (measured 2026-11-29). They stand together because they answer the same
         shape of question - «сколько началось / случилось за окно». -->
    <div class="panel-grid">
      <OtelSessions :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
      <OtelRetries :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
    </div>

    <!-- What one run is made of: the TTFT the producer may not send, and the
         token counter it certainly does. The token table is five rows and reads
         at 440 px; the TTFT panel is a chart and takes the wide track. -->
    <div class="panel-grid">
      <OtelTtft :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
      <OtelTokens :range="metricRange.range" :catalog="activeCatalog" />
    </div>

    <OtelSessionList
      :range="metricRange.range"
      :catalog="activeCatalog"
      :window-label="windowLabel"
    />

    <!-- The matrix is a diagnostic of the data itself, not a business chart:
         it stands apart from the four above and says so in its subtitle
         (R12.4, W-29). -->
    <section class="panel obs-page__coverage" data-coverage>
      <OtelCoverage :range="metricRange.range" />
    </section>

    <!-- One door is left, and it opens on the thing this page cannot draw. -->
    <section class="panel obs-grafana" data-grafana>
      <header class="panel-head">
        <h2>{{ t("obs.grafana.title") }}</h2>
      </header>

      <template v-if="base !== null">
        <ul class="grafana-cards">
          <li class="grafana-card grafana-card--link">
            <a :href="tempoHref" data-grafana-link="tempo" target="_blank" rel="noopener">
              <span class="grafana-card__title">{{ t("obs.grafana.tempo") }}</span>
              <span class="grafana-card__note">{{ t("obs.grafana.tempoNote") }}</span>
            </a>
          </li>
        </ul>
      </template>

      <p v-else class="empty-state obs-grafana__down" data-grafana-down>
        {{ t("obs.grafana.down") }}
      </p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { exploreUrl, useGrafanaBase } from "@/entities/grafana-link";
import { seriesMap, type SeriesMap } from "@/entities/otel";
import { MetricRange, useMetricRange, windowNameOf } from "@/features/metric-range";
import { t } from "@/shared/i18n";
import { OtelCost } from "@/widgets/otel-cost";
import { OtelCoverage } from "@/widgets/otel-coverage";
import { OtelRetries } from "@/widgets/otel-retries";
import { OtelSessionList } from "@/widgets/otel-session-list";
import { OtelSessions } from "@/widgets/otel-sessions";
import { OtelTokens } from "@/widgets/otel-tokens";
import { OtelToolLatency } from "@/widgets/otel-tool-latency";
import { OtelTtft } from "@/widgets/otel-ttft";

export interface ObservabilityPageProps {
  /**
   * The measured catalog by default. A test may hand a synthetic one to the
   * views that accept an override («Покрытие» reads the measured map only,
   * so a synthetic entry with a runtime label it does not know is simply not
   * asked).
   */
  catalog?: SeriesMap;
}

const props = defineProps<ObservabilityPageProps>();

const activeCatalog = computed<SeriesMap>(() => props.catalog ?? seriesMap);

// The one window every view reads; a period click or «Обновить» replaces it
// and each view re-asks exactly once through its own watcher.
const metricRange = useMetricRange();

// The window's own name, for the sentences that must name it instead of
// printing a zero («Нет сессий за окно 6 ч»). One helper spells it for this
// page and for every view under it (`windowNameOf`), so the control in the
// band and a panel's empty sentence cannot name the same window two ways.
const windowLabel = computed<string>(() => windowNameOf(metricRange.range.value));

// The Grafana address, asked once; `null` reads "the card is hidden, the
// sentence shown" and touches nothing else on the page.
const base = useGrafanaBase();

/**
 * Explore over Tempo, every trace - no span attribute is invented here.
 *
 * This is the one card left. A trace is a tree of spans and this page draws time
 * series, so the door is honest; the note says what it opens and why it is not
 * here, and it stays until a trace search exists.
 */
const tempoHref = computed<string | undefined>(() =>
  base.value === null ? undefined : exploreUrl(base.value, { datasource: "tempo", expr: "{}" }),
);
</script>

<style scoped>
/* The page is a stack of panels the widgets already frame themselves; the two
   surfaces this file styles are the window's band and the break before the
   coverage matrix. Every radius below is a ladder step - the panel's own comes
   from `.panel`, and nothing here declares a `--r-*` of its own. */

/* The band: one line, the control at the reading end of it, and a hairline that
   ties the line to the shell's page title above. It is not a panel - no fill,
   no shadow, no frame - because a control has no empty state to frame. */
.obs-page__band {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  min-height: 56px;
  padding: 0 var(--space-4) var(--space-2);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--line-soft);
}

/* At a phone width the control takes the whole line and the band gives up its
   fixed height: 56 px of empty space above a wrapped control is just a hole. */
@media (max-width: 639px) {
  .obs-page__band {
    min-height: 0;
    padding: 0 0 var(--space-3);
    justify-content: flex-start;
  }
}

/* «Покрытие данных» closes the business half of the page. The break is both a
   gap and a hairline: the extra space separates the groups, and the rule says
   where the business numbers end. No frame is added - the panel is still a
   raised surface, never an outlined one. */
.obs-page__coverage {
  margin-top: var(--space-6);
  border-top: 1px solid var(--line-soft);
}

.obs-grafana__down {
  margin: 0;
}

/* One door fills the row, so its note would otherwise run the panel's whole
   width - a 130-character line, which is half again the readable measure. The
   card keeps its own shape; only the sentence is capped. */
.obs-grafana .grafana-card__note {
  max-width: 62ch;
}
</style>
