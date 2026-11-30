<!--
  «Продуктивность» and «Профили и модели» (`agents-page` R3.1-R3.5, R4.1-R4.3,
  D-5, D-6): the two sections that read `summary.agents`.

  The table prints the block's own numbers and nothing else. The one arithmetic
  act the page is allowed is the ratio of two numbers of the same role object,
  and it is printed **beside** the pair, never instead of it: «12 из 40 · 30 %».
  A zero denominator drops the share rather than inventing 100 % or 0 % - the
  pair itself stays («0 из 0»), so one column keeps one shape and a role row is
  never a lone number where its neighbours carry a ratio.

  Three readings are deliberate:

  * **the window is a value.** The caption says `windowDays` («окно: 30 дн.»); a
    literal "30 days" is never written, because the window is the block's fact
    and a page that types it would disagree with the data on the first edit
    (R3.5);
  * **an unused role stays on the table** with its measured zeros and the
    «не использовалась» mark - a missing row would read as "no such role"
    (R3.4). Numbers the block never measured (`rub`, `credits`, the
    percentiles) keep the formatter's dash: a zero there would claim a
    measurement the journal does not have (R6.2);
  * **the profile and the last-run model are two facts.** When they differ, the
    section marks it - that difference is what catches "the role ran as another
    agent" (R4.2) - and the profiles' own paths, their own models and their
    skills are listed under the role, without a disclosure to open (R4.3). The
    per-file model is printed even when it repeats the role's declared one: it
    is the profile's fact, and the head's pair is the summary of it.

  Credits go through `moneyCell`, not a ruble sentence (R6.1): the digits are
  the same ladder, the unit is the column's own word (`unit.credits`, «кр.»),
  and the ruble sign belongs to the ruble column beside it.

  Motion: none. The table re-renders on `agents.summary` frames, and numbers a
  reader is comparing must not move (`design.md`, «данные не анимируются»).
-->
<template>
  <section
    class="panel agents-productivity"
    data-widget="agents-productivity"
    :data-productivity-state="state"
  >
    <header class="panel-head">
      <h2>{{ t("agents.productivity.title") }}</h2>
      <span v-if="state === 'loaded'" class="muted" data-productivity-window>{{ windowText }}</span>
    </header>

    <template v-if="state === 'loaded'">
      <div v-if="roles.length > 0" class="table-wrap">
        <table class="agents-productivity__table" :aria-label="t('agents.productivity.title')">
          <thead>
            <tr>
              <th scope="col">{{ colRoleText }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colDispatches") }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colFailed") }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colLatency") }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colTasks") }}</th>
              <th scope="col" class="num">{{ rubUnit }}</th>
              <th scope="col" class="num">{{ creditsUnit }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colGates") }}</th>
              <th scope="col" class="num">{{ t("agents.productivity.colToolErrors") }}</th>
              <th scope="col">{{ t("agents.productivity.colLastUsed") }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(role, index) in roles" :key="`${role.name}:${index}`" :data-role="role.name">
              <td class="strong">
                <span class="agents-productivity__role">{{ role.name === "" ? DASH : role.name }}</span>
                <span v-if="!role.used" class="agents-productivity__unused" data-role-unused>
                  {{ t("agents.productivity.unused") }}
                </span>
              </td>
              <td class="num" data-cell="dispatches">{{ int(role.dispatches) }}</td>
              <td class="num" data-cell="failed">{{ shareTextOf(role.failed, role.dispatches) }}</td>
              <td class="num" data-cell="latency">{{ latencyTextOf(role) }}</td>
              <td class="num" data-cell="tasks">{{ tasksTextOf(role) }}</td>
              <td class="num" data-cell="rub" :class="{ dim: role.rub === null }">{{ moneyCell(role.rub) }}</td>
              <td class="num" data-cell="credits" :class="{ dim: role.credits === null }">{{ moneyCell(role.credits) }}</td>
              <td class="num" data-cell="gates">{{ shareTextOf(role.gatesApproved, role.gatesTotal) }}</td>
              <td class="num" data-cell="tool-errors" :class="{ dim: role.toolErrorsPerSession === null }">
                {{ num(role.toolErrorsPerSession, 2) }}
              </td>
              <td class="dim" data-cell="last-used">
                {{ role.lastUsed === null ? DASH : localDateTime(role.lastUsed) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="empty-cell" data-productivity-empty>{{ t("agents.productivity.empty") }}</p>
      <p v-if="roles.length > 0" class="caption agents-productivity__hint">
        {{ t("agents.productivity.scrollHint") }}
      </p>
      <BlockError v-if="errorCode !== null" :code="errorCode">
        {{ t("agents.productivity.blockError", { code: errorCode }) }}
      </BlockError>
    </template>

    <EmptyState v-else-if="state === 'loading'" kind="loading" for="agents.summary">
      <template #body>{{ t("agents.productivity.loading") }}</template>
    </EmptyState>

    <template v-else>
      <EmptyState kind="unavailable" for="agents.summary">
        <template #body>{{ t("agents.productivity.unavailable") }}</template>
      </EmptyState>
      <BlockError v-if="errorCode !== null" :code="errorCode">
        {{ t("agents.productivity.blockError", { code: errorCode }) }}
      </BlockError>
    </template>
  </section>

  <!--
    «Профили и модели» exists only while the block has answered: an empty
    disclosure of profiles would restate the table's own empty state, and the
    design's error table sends the whole block to the section above.
  -->
  <section
    v-if="state === 'loaded'"
    class="panel agents-profiles"
    data-widget="agents-profiles"
  >
    <header class="panel-head">
      <h2>{{ t("agents.productivity.profilesTitle") }}</h2>
    </header>

    <p v-if="roles.length === 0" class="empty-cell" data-profiles-empty>
      {{ t("agents.productivity.empty") }}
    </p>
    <ul v-else class="agents-profiles__list" data-profiles-list>
      <li
        v-for="(role, index) in roles"
        :key="`${role.name}:${index}`"
        class="agents-profiles__role"
        :data-role="role.name"
        :data-mismatch="modelsDiffer(role)"
      >
        <p class="agents-profiles__head">
          <span class="agents-profiles__name">{{ role.name === "" ? DASH : role.name }}</span>
          <span class="agents-profiles__model mono" data-model-profile>
            {{ t("agents.productivity.profileLabel") }}: {{ role.modelsProfile ?? DASH }}
          </span>
          <span class="agents-profiles__model mono" data-model-used>
            {{ t("agents.productivity.usedLabel") }}: {{ role.modelsUsed ?? DASH }}
          </span>
          <span v-if="modelsDiffer(role)" class="agents-profiles__mismatch" data-model-mismatch>
            {{ t("agents.productivity.mismatch") }}
          </span>
        </p>
        <p v-if="role.profiles.length === 0" class="agents-profiles__none dim">
          {{ t("agents.productivity.noProfiles") }}
        </p>
        <ul v-else class="agents-profiles__paths">
          <li v-for="(profile, at) in role.profiles" :key="at" class="agents-profiles__path">
            <code class="agents-profiles__file">{{ profile.path === "" ? DASH : profile.path }}</code>
            <span class="agents-profiles__model agents-profiles__profile-model mono" data-profile-model>
              {{ t("agents.productivity.profileModel", { model: profile.model ?? DASH }) }}
            </span>
            <span v-if="profile.skills.length > 0" class="agents-profiles__skills dim">
              {{ t("agents.productivity.skillsLabel", { list: profile.skills.join(", ") }) }}
            </span>
          </li>
        </ul>
      </li>
    </ul>
  </section>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { registerMessages, t } from "@/shared/i18n";
import { DASH, int, localDateTime, moneyCell, num } from "@/shared/lib";
import { BlockError, EmptyState, type BlockPhase } from "@/shared/ui/empty";

import en from "./i18n/en.json";
import ru from "./i18n/ru.json";
import { modelsDiffer, productivityViewOf, type AgentRoleView } from "./model/roles";

registerMessages("en", en);
registerMessages("ru", ru);

export interface AgentsProductivityProps {
  /** `summary.agents` as the block sent it; absent until the block arrives. */
  agents?: unknown;
  /** The block's phase, from `blockState(store.has, store.blockError)`. */
  state?: BlockPhase;
  /** The error frame's code, when the block answered with one. */
  errorCode?: string | null;
}

const props = withDefaults(defineProps<AgentsProductivityProps>(), {
  agents: undefined,
  state: "loaded",
  errorCode: null,
});

const view = computed(() => productivityViewOf(props.agents));
const roles = computed<AgentRoleView[]>(() => view.value.roles);

/** The window's caption: the block's own `windowDays`, or an honest absence. */
const windowText = computed(() =>
  view.value.windowDays === null
    ? t("agents.productivity.windowMissing")
    : t("agents.productivity.window", { days: int(view.value.windowDays) }),
);

const rubUnit = computed(() => t("unit.rub"));
const creditsUnit = computed(() => t("unit.credits"));
const colRoleText = computed(() => t("agents.productivity.colRole"));

/**
 * A share of its own pair: the number, and the ratio beside it.
 *
 * `part` and `total` are two fields of one role object, so this is the one
 * arithmetic act the page is allowed (R3.2). The cell always carries the pair
 * «N из M»; the share is appended only over a real denominator, because a share
 * of nothing is not a measurement (`0 из 0`, never `0 из 0 · 0 %`). An absent
 * part keeps the formatter's dash, never a zero; an absent total prints the
 * dash inside the pair, where the number would have been.
 */
function shareTextOf(part: number | null, total: number | null): string {
  if (part === null) return DASH;
  if (total === null || total <= 0) {
    return t("agents.productivity.pair", { part: int(part), total: int(total) });
  }
  return t("agents.productivity.pairShare", {
    part: int(part),
    total: int(total),
    // The design prints «30 %» with a space: the sign is a unit here, not a
    // suffix glued to the digits.
    pct: `${num((100 * part) / total, 0)} %`,
  });
}

/** p50 / p90 in minutes, each through `num(…, 1)`; a missing one is a dash. */
function latencyTextOf(role: AgentRoleView): string {
  return `${num(role.p50Minutes, 1)} / ${num(role.p90Minutes, 1)}`;
}

/** Tasks taken and merged: «взято / слито», each a real count. */
function tasksTextOf(role: AgentRoleView): string {
  return `${int(role.tasks)} / ${int(role.merged)}`;
}
</script>

<style scoped>
/* Ten columns of the block's own numbers need room; below the content width
 * the wrapper scrolls instead of squeezing a column to two letters. The table
 * never scrolls inside a second fixed-height box (17.4). */
.agents-productivity__table {
  min-width: 780px;
}

/* A short table inside a panel has nothing to pin: the global sticky header
 * would park 64 px below the table's top and cover the first role (measured at
 * 1440). The head also wraps instead of forcing a wide column on a phrase like
 * «Задачи: взято / слито» - the table then fits the panel without a sideways
 * scroll at the content width. */
.agents-productivity__table thead th {
  position: static;
  white-space: normal;
  vertical-align: bottom;
}

/* The board's tables are `nowrap` on every cell. The role column cannot be: a
 * role name can be a 46-character identifier
 * (`marketing-china-market-localization-strategist`), and with `nowrap` that
 * one cell pushes the two right-hand columns out of a 1440 panel (measured:
 * table 1 376 px inside a 1 134 px wrapper). The name breaks at its own
 * hyphens, the pill moves to a second line when it must, and the numbers keep
 * the global rule - a number never wraps. */
.agents-productivity__table td.strong {
  white-space: normal;
}

.agents-productivity__role {
  color: var(--text);
  font-weight: 600;
}

/* An unused role is a word first: the pill repeats the fact with a neutral
 * surface, never a status colour - "never used" is not a failure. */
.agents-productivity__unused {
  display: inline-block;
  margin-left: var(--space-2);
  padding: 0 var(--space-2);
  border-radius: var(--r-pill);
  background: var(--raised);
  color: var(--dim);
  font-size: var(--type-micro-size);
  line-height: 1.6;
  white-space: nowrap;
}

/* The panel is the container the hint is measured against: the caption belongs
 * to the wrapper's own overflow, not to a viewport guess - a media query at
 * 1 079 px left the 1 080-1 137 px band clipping two columns with no hint.
 * `inline-size` asks the panel's content box, which is the wrapper's own
 * width. */
.agents-productivity {
  container-type: inline-size;
}

.agents-productivity__hint {
  display: none;
  margin-top: var(--space-2);
}

/* The table's own width, measured at 900 px: its ten columns need 1 111 px, so
 * the caption appears once the wrapper is narrower than that and the table
 * starts to scroll. */
@container (max-width: 1110px) {
  .agents-productivity__hint {
    display: block;
  }
}

.agents-profiles__list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: var(--space-3) var(--space-6);
  margin: 0;
  padding: 0;
  list-style: none;
}

.agents-profiles__role {
  min-width: 0;
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--line-soft);
}

.agents-profiles__role:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.agents-profiles__head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-3);
  margin: 0 0 var(--space-1);
}

.agents-profiles__name {
  font-weight: 600;
  color: var(--text);
}

.agents-profiles__model {
  color: var(--muted);
  font-size: var(--type-micro-size);
  overflow-wrap: anywhere;
}

/* The mismatch is stated in words; the wash is a second channel, not the only
 * one, and it borrows the caution colour used for a fact worth a look. */
.agents-profiles__mismatch {
  padding: 0 var(--space-2);
  border-radius: var(--r-pill);
  background: color-mix(in srgb, var(--caution) 14%, var(--panel));
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--caution) 30%, transparent);
  color: var(--caution);
  font-size: var(--type-micro-size);
  line-height: 1.6;
  white-space: nowrap;
}

.agents-profiles__paths {
  margin: 0;
  padding: 0;
  list-style: none;
}

.agents-profiles__path {
  margin-top: var(--space-1);
}

/* A profile path is a long unbroken token: it wraps inside its own card rather
 * than pushing the grid past the panel at 390. */
.agents-profiles__file {
  font-size: var(--type-micro-size);
  overflow-wrap: anywhere;
}

/* The profile file's own model rides under the path, on its own line: the path
 * is a long token and a journal-style inline label would break the model
 * mid-token ("opencode- / go/…"). The section is «Профили и модели», so it
 * needs no second heading to be read. */
.agents-profiles__profile-model {
  display: block;
  margin-top: 2px;
}

.agents-profiles__skills {
  display: block;
  margin-top: 2px;
  font-size: var(--type-micro-size);
  line-height: var(--type-micro-line);
  overflow-wrap: anywhere;
}

.agents-profiles__none {
  margin: 0;
  font-size: var(--type-small-size);
}
</style>
