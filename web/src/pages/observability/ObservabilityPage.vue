<!--
  «Наблюдаемость» (frontend-vue task 17, R8.6 + R11.4): the six OTel views
  over one shared window, and the door into Grafana - the console this page
  deliberately does not rebuild.

  Composition, not drawing: the views own their own panels, states, requests
  and 30 s auto-refresh (`useRangeQuery`'s poller, paused on a hidden tab);
  this page owns exactly the two things they cannot - the one window they
  all read (`useMetricRange`, fed to every view through the same ref) and the
  Grafana block the design asks for: «токены по типам», Explore over
  Prometheus, Explore over Tempo, and the sentence that says where ad-hoc
  queries live. There is no free-form PromQL field anywhere here, by
  requirement: a query box in the app would be a second, worse Explore.

  The window binding is `metricRange.range`, reached through the state object
  on purpose. A top-level `range` binding would be unwrapped by the template
  and hand the views a plain object; «Покрытие» watches the ref itself, so it
  would never hear a period change again. Nested access passes the computed
  ref as-is - the same object identity every view's watcher holds.

  Grafana: the base arrives from `GET /api/otel/config` once per load
  (`useGrafanaBase`); while it is `null` the links are hidden and the block
  says «Grafana недоступна» - the views are untouched by any of it. The
  Explore: Prometheus card opens on the ground this page already draws: the
  cost series at the active step, over the active window in Grafana's own
  relative spelling, so the door opens on familiar numbers rather than an
  empty pane. The Tempo card opens `{}` - every trace - because inventing a
  span attribute the catalog never measured would be a link that lies.
-->
<template>
  <section class="obs-page">
    <div class="obs-page__controls">
      <MetricRange
        :period="metricRange.period.value"
        @select="metricRange.setPeriod"
        @refresh="metricRange.refresh"
      />
    </div>

    <div class="panel-grid">
      <OtelCost :range="metricRange.range" :catalog="activeCatalog" />
      <OtelToolLatency :range="metricRange.range" :catalog="activeCatalog" />
    </div>

    <div class="panel-grid">
      <OtelRetries :range="metricRange.range" :catalog="activeCatalog" />
      <OtelTtft :range="metricRange.range" :catalog="activeCatalog" />
    </div>

    <OtelSessions :range="metricRange.range" :catalog="activeCatalog" />

    <section class="panel obs-page__coverage">
      <OtelCoverage :range="metricRange.range" />
    </section>

    <section class="panel obs-grafana" data-grafana>
      <header class="panel-head">
        <h2>{{ t("obs.grafana.title") }}</h2>
      </header>

      <ul v-if="base !== null" class="obs-grafana__cards">
        <li class="obs-grafana__card obs-grafana__card--link">
          <a :href="tokensHref" data-grafana-link="tokens" target="_blank" rel="noopener">
            <span class="obs-grafana__card-title">{{ t("obs.grafana.tokens") }}</span>
            <span class="obs-grafana__card-note">{{ t("obs.grafana.tokensNote") }}</span>
          </a>
        </li>
        <li class="obs-grafana__card obs-grafana__card--link">
          <a :href="promHref" data-grafana-link="prom" target="_blank" rel="noopener">
            <span class="obs-grafana__card-title">{{ t("obs.grafana.prom") }}</span>
            <span class="obs-grafana__card-note">{{ t("obs.grafana.promNote") }}</span>
          </a>
        </li>
        <li class="obs-grafana__card obs-grafana__card--link">
          <a :href="tempoHref" data-grafana-link="tempo" target="_blank" rel="noopener">
            <span class="obs-grafana__card-title">{{ t("obs.grafana.tempo") }}</span>
            <span class="obs-grafana__card-note">{{ t("obs.grafana.tempoNote") }}</span>
          </a>
        </li>
        <li class="obs-grafana__card obs-grafana__card--note" data-grafana-note>
          <p class="obs-grafana__note">{{ t("obs.grafana.adhoc") }}</p>
        </li>
      </ul>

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
import { MetricRange, stepOf, useMetricRange } from "@/features/metric-range";
import { t } from "@/shared/i18n";
import { OtelCost } from "@/widgets/otel-cost";
import { OtelCoverage } from "@/widgets/otel-coverage";
import { OtelRetries } from "@/widgets/otel-retries";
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

// The Grafana address, asked once; `null` reads "links hidden, sentence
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
/* The page is a stack of panels the widgets already frame themselves; the
   only two surfaces this file styles are the control row and the cards. */

.obs-page__controls {
  /* A global control lives at the reading end of the line: right-aligned,
     borderless - the panels below carry every border on this page. */
  display: flex;
  justify-content: flex-end;
  margin-bottom: 14px;
}

/* «Покрытие» frames itself, but not as a panel: the wrapper gives it the
   same border and breathing room its five siblings carry. No extra rhythm
   here - the panel above already carries the 16px gap, and the frame's own
   padding is the panel's. */

.obs-grafana__cards {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  /* Four cards on a wide screen, never squeezed below readable: the cards
     wrap instead of truncating their notes. */
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 10px;
}

.obs-grafana__card {
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--panel-2);
  padding: 10px 12px;
  transition:
    border-color var(--dur-fast) var(--ease-out),
    background-color var(--dur-fast) var(--ease-out);
}

.obs-grafana__card a {
  display: flex;
  flex-direction: column;
  gap: 3px;
  text-decoration: none;
  color: inherit;
}

.obs-grafana__card-title {
  color: var(--text);
  font-size: 12.5px;
  transition: color var(--dur-fast) var(--ease-out);
}

.obs-grafana__card-note {
  color: var(--muted);
  font-size: 11.5px;
}

/* The fourth card is a sentence, not a door: quieter surface, muted text -
   it must not read as a link that lost its href. */
.obs-grafana__card--note {
  background: var(--bg-soft);
  border-color: var(--line-soft);
}

.obs-grafana__note {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
}

.obs-grafana__down {
  margin: 0;
}

/* Hover lifts the door, not the sentence: only the link cards answer. Pure
   color, gated for fine pointers - touch never sees a sticky hover. */
@media (hover: hover) and (pointer: fine) {
  .obs-grafana__card--link:hover {
    border-color: var(--line-2);
  }

  .obs-grafana__card--link:hover .obs-grafana__card-title {
    color: var(--blue);
  }
}

/* Color feedback is comprehension, not motion; reduced motion keeps it. */
@media (prefers-reduced-motion: reduce) {
  .obs-grafana__card,
  .obs-grafana__card-title {
    transition: none;
  }
}
</style>
