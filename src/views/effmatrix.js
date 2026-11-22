'use strict';

/* The efficiency block of the Agents screen (telemetry-plane task 12): renders
   `summary.efficiency`, which the backend already computed. Nothing here derives
   a number; it only decides what each state is called:

   - a cell the agent never worked in is absent from the payload and prints a dash,
     never `0 %` (a zero would say "worked and scored zero");
   - a group under the sample floor prints "too little data" with how far off it is;
   - a total prints its own `residual` when it does not close, instead of letting
     two sums disagree silently;
   - every number carries the index version, and a block with no version prints none. */

import { state, $ } from '../state.js';
import { DASH, esc, num, int, money, moneyExact, shortDateTime } from '../format.js';
import { t } from '../i18n.js';
import { sessionLink } from './session.js';
import { chip, versionBadge } from '../dom.js';

/* A finite number or null: a missing figure must never read as zero. */
function finite(value) {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

const dash = () => `<span class="eff-dash">${DASH}</span>`;
const share = (value, version) => (finite(value) === null
  ? dash() : `<span class="mono">${esc(num(finite(value) * 100, 1))}%</span>${versionBadge(version)}`);

function scoreHtml(cell, version) {
  const score = finite(cell.effScore);
  if (score !== null) return `<span class="eff-score mono">${esc(num(score, 1))}%</span>${versionBadge(version)}`;
  const sample = cell.effSample || {};
  return `<span class="eff-few">${esc(t('effm.fewData', {
    n: int(sample.tasks === undefined ? cell.tasks : sample.tasks), needed: int(sample.needed),
  }))}</span>`;
}

function perMergeHtml(cell, version) {
  if (cell.rubPerMergeKind === 'unpriced') return chip('yellow', t('effm.unpriced'));
  const value = finite(cell.rubPerMerge);
  if (value === null) return dash();
  const approx = cell.rubPerMergeKind === 'estimate' ? '\u2248 ' : '';
  return `<span class="mono">${approx}${esc(t('effm.perMerge', { rub: money(value) }))}</span>${versionBadge(version)}`;
}

function metaHtml(cell) {
  const spend = finite(cell.spendRub);
  const line = t('effm.cellMeta', {
    tasks: int(cell.tasks), merged: int(cell.merged), rub: spend === null ? DASH : moneyExact(spend),
  });
  const residual = finite(cell.residual);
  const open = residual !== null && residual !== 0
    ? `<div class="agent-note agent-note-warn">${esc(t('effm.residual', { v: moneyExact(residual) }))}</div>` : '';
  return `<div class="agent-note">${esc(line)}</div>${open}`;
}

function cellHtml(cell, version) {
  return `<div class="eff-line">${scoreHtml(cell, version)}</div>
    <div class="eff-line">${perMergeHtml(cell, version)}</div>${metaHtml(cell)}`;
}

/* The owner is never scored: money and counts only. */
function ownerCellHtml(cell) {
  const spend = finite(cell.spendRub);
  const money4 = cell.rubKind === 'unpriced' || spend === null ? chip('yellow', t('effm.unpriced'))
    : `<span class="mono">${esc(moneyExact(spend))}</span>`;
  return `<div class="eff-line">${money4}</div>
    <div class="agent-note">${esc(t('effm.ownerMeta', { tasks: int(cell.tasks) }))}</div>`;
}

function pressed(pair, agent, project, owner) {
  return Boolean(pair) && pair.agent === agent && pair.project === project && pair.owner === owner;
}

/* A clickable cell opens exactly its own (agent, project) pair. */
function pairButton(inner, agent, project, owner, pair) {
  const label = t('effm.openSessions', { agent: owner ? t('effm.owner') : agent, project });
  return `<button type="button" class="eff-cell-btn" data-eff-agent="${esc(agent)}" data-eff-project="${esc(project)}"
    data-eff-owner="${owner ? '1' : ''}" aria-pressed="${pressed(pair, agent, project, owner)}" aria-label="${esc(label)}">${inner}</button>`;
}

function agentLabel(agent) {
  return `<td class="agent-name"><div class="mono strong">${esc(agent)}</div></td>`;
}

function ownerLabel() {
  return `<td class="agent-name"><div class="mono strong">${esc(t('effm.owner'))}</div>
    <div class="agent-note">${esc(t('effm.ownerNote'))}</div></td>`;
}

/* "суммарно": one pooled row per agent, the owner in a body of its own. */
function pooledHtml(block) {
  const v = block.version;
  const rows = (block.agents || []).map((row) => `<tr>
    ${agentLabel(row.agent)}
    <td class="num">${esc(int(row.tasks))}</td><td class="num">${esc(int(row.merged))}</td>
    <td>${scoreHtml(row, v)}</td><td>${perMergeHtml(row, v)}</td>
    <td class="num">${share(row.mergeShare, v)}</td><td class="num">${share(row.spendShare, v)}</td>
    <td class="num">${ratioHtml(row, v)}</td></tr>`).join('');
  const owner = block.other || {};
  return `<div class="table-wrap eff-table"><table><thead><tr>
    <th>${esc(t('agents.colAgent'))}</th><th class="num">${esc(t('effm.colTasks'))}</th>
    <th class="num">${esc(t('effm.colMerged'))}</th><th>${esc(t('effm.colScore'))}</th>
    <th>${esc(t('effm.colPerMerge'))}</th><th class="num">${esc(t('effm.colMergeShare'))}</th>
    <th class="num">${esc(t('effm.colSpendShare'))}</th><th class="num">${esc(t('effm.colRatio'))}</th>
    </tr></thead><tbody>${rows}</tbody>
    <tbody class="eff-owner"><tr>${ownerLabel()}
      <td class="num">${esc(int(owner.tasks))}</td><td class="num">${esc(int(owner.merged))}</td>
      <td>${dash()}</td><td>${dash()}</td><td class="num">${share(owner.mergeShare, v)}</td>
      <td class="num">${share(owner.spendShare, v)}</td><td class="num">${dash()}</td></tr></tbody>
    </table></div>`;
}

function ratioHtml(row, version) {
  const value = finite(row.efficiencyRatio);
  if (value === null) return dash();
  const tag = row.rubKind === 'estimate' ? ` ${chip('blue', t('effm.byEstimate'))}` : '';
  return `<span class="mono">${esc(num(value, 2))}</span>${versionBadge(version)}${tag}`;
}

/* "по проектам": agents down, projects across, Всего on both axes. */
function matrixHtml(block) {
  const m = block.matrix || {};
  const v = block.version;
  const projects = m.projects || [];
  const cells = m.cells || {};
  const pair = state.effPair;
  const head = projects.map((name) => `<th>${esc(name)}</th>`).join('');
  const body = (m.agents || []).map((agent) => `<tr>${agentLabel(agent)}
    ${projects.map((name) => {
    const cell = (cells[agent] || {})[name];
    return cell ? `<td class="eff-cell">${pairButton(cellHtml(cell, v), agent, name, false, pair)}</td>`
      : `<td class="eff-cell eff-empty">${dash()}</td>`;
  }).join('')}
    <td class="eff-cell eff-total">${(m.totalCol || {})[agent] ? cellHtml(m.totalCol[agent], v) : dash()}</td></tr>`).join('');
  const totals = projects.map((name) => `<td class="eff-cell eff-total">${
    (m.totalRow || {})[name] ? cellHtml(m.totalRow[name], v) : dash()}</td>`).join('');
  const ownerCells = (m.owner || {}).cells || {};
  const owner = projects.map((name) => (ownerCells[name]
    ? `<td class="eff-cell">${pairButton(ownerCellHtml(ownerCells[name]), '', name, true, pair)}</td>`
    : `<td class="eff-cell eff-empty">${dash()}</td>`)).join('');
  const ownerTotal = (m.owner || {}).total;
  return `<div class="table-wrap eff-table"><table class="eff-matrix"><thead><tr>
    <th>${esc(t('agents.colAgent'))}</th>${head}<th>${esc(t('effm.total'))}</th></tr></thead>
    <tbody>${body}</tbody>
    <tbody class="eff-totals"><tr><td class="agent-name"><div class="mono strong">${esc(t('effm.total'))}</div></td>
      ${totals}<td class="eff-cell eff-total">${m.grand ? cellHtml(m.grand, v) : dash()}</td></tr></tbody>
    <tbody class="eff-owner"><tr>${ownerLabel()}${owner}
      <td class="eff-cell eff-total">${ownerTotal ? ownerCellHtml(ownerTotal) : dash()}</td></tr></tbody>
    </table></div>`;
}

/* One line under both views: agents + owner = the harness, and what is left. */
function closureHtml(block) {
  const grand = (block.matrix || {}).grand || {};
  const owner = block.other || {};
  const total = (block.total || {}).spendRub;
  const line = t('effm.closure', {
    agents: finite(grand.spendRub) === null ? DASH : moneyExact(grand.spendRub),
    owner: finite(owner.spendRub) === null ? DASH : moneyExact(owner.spendRub),
    total: finite(total) === null ? DASH : moneyExact(total),
  });
  const residual = finite(block.residual);
  const gap = residual !== null && residual !== 0
    ? ` <span class="agent-note-warn">${esc(t('effm.residual', { v: moneyExact(residual) }))}</span>` : '';
  return `<p class="caption">${esc(line)}${gap}</p>`;
}

/* The sessions of the clicked pair: only that agent in only that project. */
export function sessionsHtml(block) {
  const pair = state.effPair;
  const m = block && block.matrix;
  if (!pair || !m) return '';
  const cell = pair.owner ? ((m.owner || {}).cells || {})[pair.project]
    : ((m.cells || {})[pair.agent] || {})[pair.project];
  if (!cell) return '';
  const rows = (cell.sessions || []).map((row) => `<tr>
    <td class="mono">${esc(shortDateTime(row.at))}</td>
    <td>${esc(t(`effm.kind.${row.kind}`))}</td><td>${esc(row.origin || DASH)}</td>
    <td>${row.outcome ? chip(row.outcome === 'merged' ? 'green' : 'neutral', row.outcome) : dash()}</td>
    <td class="num">${finite(row.rub) === null ? DASH : esc(moneyExact(row.rub))}</td>
    <td class="mono">${row.id ? `<a href="${esc(sessionLink(row.id))}">${esc(row.title || row.id)}</a>` : esc(row.title || DASH)}</td></tr>`).join('');
  const shown = (cell.sessions || []).length;
  const count = t('effm.sessionsCount', { n: int(cell.sessionsTotal) })
    + (shown < cell.sessionsTotal ? ` \u00b7 ${t('effm.sessionsShown', { shown: int(shown), n: int(cell.sessionsTotal) })}` : '');
  return `<div class="eff-sessions-head"><h3>${esc(pair.owner ? t('effm.owner') : pair.agent)} \u00d7 ${esc(pair.project)}</h3>
    <span class="muted">${esc(count)}</span>
    <button type="button" class="copy-btn" data-eff-close="1">${esc(t('effm.close'))}</button></div>
    <div class="table-wrap eff-table"><table><thead><tr>
    <th>${esc(t('effm.colWhen'))}</th><th>${esc(t('effm.colKind'))}</th><th>${esc(t('effm.colOrigin'))}</th>
    <th>${esc(t('effm.colOutcome'))}</th><th class="num">${esc(t('effm.colPrice'))}</th><th>${esc(t('effm.colTitle'))}</th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;
}

/* The body for one mode; a block with no version prints no numbers at all. */
export function effBodyHtml(block, mode) {
  if (!block || !block.version) {
    return `<div class="empty-state"><p>${esc(t('effm.noVersion'))}</p></div>`;
  }
  if (!(block.agents || []).length && !((block.other || {}).tasks > 0)) {
    return `<div class="empty-state"><p>${esc(t('effm.none'))}</p></div>`;
  }
  const table = mode === 'projects' ? matrixHtml(block) : pooledHtml(block);
  return `${table}${closureHtml(block)}`;
}

export function renderEffMatrix() {
  const host = $('eff-body');
  if (!host || !state.data) return;
  const block = (state.data.summary && state.data.summary.efficiency) || null;
  const mode = state.effMode === 'projects' ? 'projects' : 'total';
  document.querySelectorAll('#eff-mode button').forEach((button) => {
    const on = button.dataset.mode === mode;
    button.classList.toggle('on', on);
    button.setAttribute('aria-pressed', String(on));
  });
  const caption = $('eff-caption');
  if (caption) caption.textContent = t('effm.caption', { version: block && block.version ? block.version : DASH, min: int(block && block.samples && block.samples.minSample) });
  const hadFocus = host.contains(document.activeElement);
  host.innerHTML = effBodyHtml(block, mode);
  const opened = mode === 'projects' ? sessionsHtml(block) : '';
  if (mode === 'projects' && state.effPair && !opened) state.effPair = null;
  const sessions = $('eff-sessions');
  sessions.innerHTML = opened;
  sessions.hidden = !opened;
  if (hadFocus && state.effPair) {
    const pair = state.effPair;
    [...host.querySelectorAll('button[data-eff-project]')].find((button) => (
      button.dataset.effAgent === pair.agent && button.dataset.effProject === pair.project
      && Boolean(button.dataset.effOwner) === pair.owner))?.focus();
  }
}

export function initEffMatrix() {
  const panel = $('eff-panel');
  if (!panel) return;
  panel.addEventListener('click', (event) => {
    const mode = event.target.closest('#eff-mode button[data-mode]');
    if (mode) {
      state.effMode = mode.dataset.mode;
      state.effPair = null;
    } else if (event.target.closest('[data-eff-close]')) {
      state.effPair = null;
    } else {
      const cell = event.target.closest('button[data-eff-project]');
      if (!cell) return;
      const next = { agent: cell.dataset.effAgent, project: cell.dataset.effProject, owner: Boolean(cell.dataset.effOwner) };
      state.effPair = pressed(state.effPair, next.agent, next.project, next.owner) ? null : next;
    }
    renderEffMatrix();
  });
}
