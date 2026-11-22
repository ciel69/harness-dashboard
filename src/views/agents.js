'use strict';

/* The Agents screen (telemetry-plane task 10b): renders `summary.agents`, which
   the backend already computed. Nothing here derives a number: a cell prints the
   backend's value when its state is `ok`, and otherwise prints the sentence its
   state stands for. The six states are six different cells on purpose:

   - not-runtime   the runtime cannot measure it at all (nothing we do changes that);
   - not-captured  the runtime holds it, nobody has built the read yet (our gap);
   - partial       a real sample under the minimum: it says how many sessions;
   - unpriced      sessions exist, none carries a price: it says how many;
   - estimated     a number the runtime approximates, labelled as such;
   - ok            the number alone. */

import { state, $ } from '../state.js';
import { DASH, esc, num, int, money } from '../format.js';
import { t } from '../i18n.js';
import { chip } from '../dom.js';
import { renderEffMatrix } from './effmatrix.js';
import { renderLogs } from './logs.js';
import { renderProposals } from './proposals.js';
import { agentSessionLinks } from './session.js';

/* A dictionary word with a fallback: an id the dictionary does not know yet
   prints as itself, never as a raw `agents.*` key. */
function word(key, fallback) {
  const text = t(key);
  return text === key ? fallback : text;
}

const STATE_CHIP = {
  estimated: 'blue',
  partial: 'yellow',
  unpriced: 'yellow',
  'not-runtime': 'neutral',
  'not-captured': 'blue',
};

/* A finite number or null: a missing figure must never read as zero. */
function finite(value) {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

/* One formatter per unit the contract names; only the existing helpers. */
function formatValue(unit, value) {
  const n = finite(value);
  if (n === null) return DASH;
  switch (String(unit || '').toLowerCase()) {
    case 'ratio': return `${num(n * 100, 1)}%`;
    case 'rub': return money(n);
    case 'ms': return `${int(n)} ${t('agents.unit.ms')}`;
    case 'turns': return `${num(n, 1)} ${t('agents.unit.turns')}`;
    default: return num(n, 2);
  }
}

function kpiLabel(id) {
  return word(`agents.kpi.${id}`, String(id));
}

/* "what good means": the target and the limit as a quiet line under the cell. */
function marker(kpi) {
  const parts = [];
  if (finite(kpi.target) !== null) parts.push(t('agents.target', { v: formatValue(kpi.unit, kpi.target) }));
  if (finite(kpi.limit) !== null) parts.push(t('agents.limit', { v: formatValue(kpi.unit, kpi.limit) }));
  return parts.length ? `<div class="agent-marker">${esc(parts.join(' \u00b7 '))}</div>` : '';
}

function stateChip(kpi) {
  const key = kpi.state;
  const label = word(`agents.state.${key}`, String(key));
  return `<span class="agent-state agent-state-${esc(key)}">${chip(STATE_CHIP[key] || 'neutral', label, word(`agents.stateTip.${key}`, ''))}</span>`;
}

function kpiCell(kpi) {
  if (!kpi) return `<td class="agent-cell agent-cell-undeclared"><span class="dim">${esc(t('agents.notDeclared'))}</span></td>`;
  const key = kpi.state;
  const unpriced = finite(kpi.unpriced);
  const lines = [];
  if (key === 'ok' || key === 'estimated') {
    lines.push(`<div class="agent-value">${esc(formatValue(kpi.unit, kpi.value))}</div>`);
    if (key === 'estimated') lines.push(stateChip(kpi));
  } else {
    lines.push(stateChip(kpi));
    if (key === 'partial') {
      lines.push(`<div class="agent-note">${esc(t('agents.sample', { n: int(kpi.n) }))}</div>`);
    }
  }
  if (unpriced !== null && unpriced > 0) {
    lines.push(`<div class="agent-note agent-note-warn">${esc(t('agents.unpricedN', { n: int(unpriced) }))}</div>`);
  }
  lines.push(marker(kpi));
  const tip = kpi.reason ? ` title="${esc(kpi.reason)}"` : '';
  return `<td class="agent-cell agent-cell-${esc(key)}"${tip}>${lines.join('')}</td>`;
}

function excludedCell(excluded) {
  const e = excluded || {};
  const total = finite(e.total);
  const detail = t('agents.excludedDetail', {
    interactive: int(e.interactive), weak: int(e['weak-join']), none: int(e['no-dispatch']),
  });
  return `<td class="agent-cell"><div class="agent-value">${esc(total === null ? DASH : int(total))}</div>
    <div class="agent-note">${esc(detail)}</div></td>`;
}

function groupTable(cls, agents) {
  /* Columns are the union of the KPIs the group declares, in first-seen order;
     an agent that does not declare one says so instead of printing a dash. */
  const ids = [];
  agents.forEach((agent) => (agent.kpis || []).forEach((kpi) => {
    if (!ids.includes(kpi.id)) ids.push(kpi.id);
  }));
  const head = ids.map((id) => `<th>${esc(kpiLabel(id))}</th>`).join('');
  const body = agents.map((agent) => {
    const byId = new Map((agent.kpis || []).map((kpi) => [kpi.id, kpi]));
    const runtimes = (agent.runtimes || []).join(' \u00b7 ');
    return `<tr>
      <td class="agent-name"><div class="mono strong">${esc(agent.agent)}</div>
        ${runtimes ? `<div class="agent-note">${esc(runtimes)}</div>` : ''}${agentSessionLinks(agent.agent)}</td>
      <td>${chip('neutral', word(`agents.class.${agent.class}`, String(agent.class || DASH)))}</td>
      <td class="agent-cell"><div class="agent-value">${esc(int(agent.sessions))}</div></td>
      ${excludedCell(agent.excluded)}
      ${ids.map((id) => kpiCell(byId.get(id))).join('')}
    </tr>`;
  }).join('');
  return `<h3 class="agents-group">${esc(word(`agents.class.${cls}`, String(cls || DASH)))}</h3>
    <div class="table-wrap agents-table"><table><thead><tr>
      <th>${esc(t('agents.colAgent'))}</th><th>${esc(t('agents.colClass'))}</th>
      <th>${esc(t('agents.colSessions'))}</th><th>${esc(t('agents.colExcluded'))}</th>${head}
    </tr></thead><tbody>${body}</tbody></table></div>`;
}

/* The owner is not an agent: its own panel, no KPI columns, no agent styling. */
function ownerBlock(owner) {
  if (!owner) return '';
  const spend = finite(owner.totalRub);
  const turns = finite(owner.turns);
  const runtimes = (owner.runtimes || []).join(' \u00b7 ');
  return `<div class="panel agents-owner">
    <div class="panel-head"><h2>${esc(t('agents.ownerTitle'))}</h2>
      <span class="muted">${esc(t('agents.ownerNote'))}</span></div>
    <dl class="agents-owner-facts">
      <div><dt>${esc(t('agents.colSessions'))}</dt><dd class="mono">${esc(int(owner.sessions))}</dd></div>
      <div><dt>${esc(t('agents.ownerTurns'))}</dt><dd class="mono">${esc(turns === null ? DASH : int(turns))}</dd></div>
      <div><dt>${esc(t('agents.ownerSpend'))}</dt><dd class="mono">${esc(spend === null ? DASH : money(spend))}
        ${spend === null ? '' : `<span class="agent-note">${esc(t('agents.ownerEstimate'))}</span>`}</dd></div>
      <div><dt>${esc(t('agents.ownerRuntimes'))}</dt><dd class="mono">${esc(runtimes || DASH)}</dd></div>
    </dl>
  </div>`;
}

function warningText(code) {
  return word(`agents.warn.${code}`, String(code));
}

export function renderAgents() {
  if (!state.data) return;
  renderEffMatrix();
  renderLogs();
  renderProposals();
  const block = (state.data.summary && state.data.summary.agents) || {};
  const agents = block.agents || [];
  const warnings = block.warnings || [];
  const host = $('agents-body');
  const meta = $('agents-meta');

  if (!agents.length) {
    meta.textContent = t('agents.none');
    const why = warnings.length ? warnings.map(warningText).join('; ') : t('agents.emptyNoWarning');
    host.innerHTML = `<div class="empty-state">
      <h3>${esc(t('agents.emptyTitle'))}</h3>
      <p>${esc(t('agents.emptyBody'))}</p>
      <p class="warn-line">${esc(why)}</p>
      <p class="caption">${esc(t('agents.emptyFoot'))}</p>
    </div>${ownerBlock(block.owner)}`;
    return;
  }

  const samples = block.samples || {};
  meta.textContent = t('agents.count', { n: agents.length });
  const groups = [];
  agents.forEach((agent) => {
    let group = groups.find((entry) => entry.cls === agent.class);
    if (!group) { group = { cls: agent.class, agents: [] }; groups.push(group); }
    group.agents.push(agent);
  });
  const win = block.window || {};
  const line = t('agents.samples', {
    counted: int(samples.counted), excluded: int(samples.excluded),
    min: int(samples.minSample), from: win.from || DASH, to: win.to || DASH,
  });
  const warn = warnings.length
    ? `<p class="caption warn-line">${esc(warnings.map(warningText).join('; '))}</p>` : '';
  host.innerHTML = `${groups.map((group) => groupTable(group.cls, group.agents)).join('')}
    <p class="caption">${esc(line)}</p>${warn}
    <p class="caption">${esc(t('agents.foot'))}</p>${ownerBlock(block.owner)}`;
}
