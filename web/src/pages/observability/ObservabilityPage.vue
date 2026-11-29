<!--
  «Наблюдаемость» (frontend-vue task 17, R8.6 + R11.4; redesign-observability
  R11-R12): the six OTel views over one shared window, the session list that
  leads into a single session, the coverage matrix, and the door into Grafana -
  the console this page deliberately does not rebuild.

  The page absorbed «Агенты» (D-4): that page is now a redirect here, its
  sessions view is the one instance on the board (R11.5), and its developer
  notes are gone from the interface (`docs/frontend.md`, R12.1).

  Composition, not drawing: the views own their own panels, states, requests
  and 30 s auto-refresh (`useRangeQuery`'s poller, paused on a hidden tab);
  this page owns exactly the things they cannot - the one window they all read
  (`useMetricRange`, fed to every view through the same ref), the order the
  seven panels appear in, and the sentences of the Grafana block.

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

  Grafana: the base arrives from `GET /api/otel/config` once per load
  (`useGrafanaBase`); while it is `null` the cards are hidden and the block
  says «Grafana недоступна» - the views are untouched by any of it. The
  Explore: Prometheus card opens on the ground this page already draws: the
  cost series at the active step, over the active window in Grafana's own
  relative spelling, so the door opens on familiar numbers rather than an
  empty pane. The Tempo card opens `{}` - every trace - because inventing a
  span attribute the catalog never measured would be a link that lies.

  The cards are `grafana-card` from `app/styles/link-cards.css`, the same three
  doors `#/session/:id` draws: one shape for one destination, on every page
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

    <div class="panel-grid">
      <OtelRetries :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
      <OtelTtft :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />
    </div>

    <OtelSessions :range="metricRange.range" :catalog="activeCatalog" :window-label="windowLabel" />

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

    <section class="panel obs-grafana" data-grafana>
      <header class="panel-head">
        <h2>{{ t("obs.grafana.title") }}</h2>
      </header>

      <template v-if="base !== null">
        <ul class="grafana-cards">
          <li class="grafana-card grafana-card--link">
            <a :href="tokensHref" data-grafana-link="tokens" target="_blank" rel="noopener">
              <span class="grafana-card__title">{{ t("obs.grafana.tokens") }}</span>
              <span class="grafana-card__note">{{ t("obs.grafana.tokensNote") }}</span>
            </a>
          </li>
          <li class="grafana-card grafana-card--link">
            <a :href="promHref" data-grafana-link="prom" target="_blank" rel="noopener">
              <span class="grafana-card__title">{{ t("obs.grafana.prom") }}</span>
              <span class="grafana-card__note">{{ t("obs.grafana.promNote") }}</span>
            </a>
          </li>
          <li class="grafana-card grafana-card--link">
            <a :href="tempoHref" data-grafana-link="tempo" target="_blank" rel="noopener">
              <span class="grafana-card__title">{{ t("obs.grafana.tempo") }}</span>
              <span class="grafana-card__note">{{ t("obs.grafana.tempoNote") }}</span>
            </a>
          </li>
        </ul>
        <p class="grafana-card--note" data-grafana-note>{{ t("obs.grafana.adhoc") }}</p>
      </template>

      <p v-else class="empty-state obs-grafana__down" data-grafana-down>
        {{ t("obs.grafana.down") }}
      </p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { exploreUrl, tokensDashboardUrl, useGrafanaBase } from "@/entities/grafana-link";
import { costQuery, seriesMap, type SeriesMap } from "@/entities/otel";
import { MetricRange, stepOf, useMetricRange, windowNameOf } from "@/features/metric-range";
import { t } from "@/shared/i18n";
import { OtelCost } from "@/widgets/otel-cost";
import { OtelCoverage } from "@/widgets/otel-coverage";
import { OtelRetries } from "@/widgets/otel-retries";
import { OtelSessionList } from "@/widgets/otel-session-list";
import { OtelSessions } from "@/widgets/otel-sessions";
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

// The Grafana address, asked once; `null` reads "cards hidden, sentence
// shown" and touches nothing else on the page.
const base = useGrafanaBase();

/** The tokens card: the dashboard, no session bound. */
const tokensHref = computed<string | undefined>(() =>
  base.value === null ? undefined : tokensDashboardUrl(base.value),
);

/** Explore over Prometheus, preloaded with the cost query this page draws. */
const promHref = computed<string | undefined>(() => {
  if (base.value === null) return undefined;
  return exploreUrl(base.value, {
    datasource: "prom",
    expr: costQuery(activeCatalog.value, stepOf(metricRange.period.value)),
    // Grafana's relative spelling of the active window, so the pane opens on
    // the same "last N hours" the charts above it are drawing.
    from: `now-${metricRange.period.value}`,
  });
});

/** Explore over Tempo, every trace - no span attribute is invented here. */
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
</style>
