'use strict';

/* The proposals list of the Agents screen (telemetry-plane task 19): renders
   `summary.proposals`, the analyst's `harness-proposals` as the backend read them.

   Requirement 10.7: a proposal with no number is rejected at acceptance. The
   screen shows that rejection - a red status and a "no numbers" cell where the
   figures should be - instead of dropping the row, so the list says what the
   acceptance did and not only what survived it. */

import { state, $ } from '../state.js';
import { DASH, esc, int } from '../format.js';
import { t } from '../i18n.js';
import { chip } from '../dom.js';

const STATUS_CHIP = { proposed: 'blue', active: 'green', rejected: 'red' };

const text = (value) => (value ? esc(value) : `<span class="dim">${esc(DASH)}</span>`);

function numbersCell(item) {
  if (!item.hasNumbers) {
    return `<td class="prop-nonum" title="${esc(t('props.noNumbersTip'))}">${esc(t('props.noNumbers'))}</td>`;
  }
  const lines = (item.numbers || []).map((line) => `<li class="mono">${esc(line)}</li>`).join('');
  return `<td>${lines ? `<ul class="prop-numbers">${lines}</ul>` : `<span class="dim">${esc(DASH)}</span>`}</td>`;
}

/* The days the numbers were measured over, as a dated label; a proposal that
   names none says so - the window is never taken from the file's date. */
function windowLabel(item) {
  const win = item.window;
  const tip = esc(t('props.windowTip'));
  if (!win) return `<span class="dim" title="${tip}">${esc(t('props.noWindow'))}</span>`;
  const text = win.from === win.to ? t('props.windowOne', { from: win.from }) : t('props.window', { from: win.from, to: win.to });
  return `<span class="prop-window mono" title="${tip}">${esc(text)}</span>`;
}

/* `proposed` until the review accepts it; then `active`, with the day it was accepted. */
function acceptance(item) {
  if (item.status !== 'active') return '';
  const text = item.acceptedAt ? t('props.accepted', { date: item.acceptedAt }) : t('props.acceptedUnknown');
  return `<div class="agent-note mono">${esc(text)}</div>`;
}

function statusCell(item) {
  const label = t(`props.status.${item.status}`);
  const tip = item.status === 'rejected' ? t('props.rejectedTip') : t(`props.statusTip.${item.status}`);
  return `<td>${chip(STATUS_CHIP[item.status] || 'neutral', label, tip)}${acceptance(item)}</td>`;
}

function row(item) {
  const who = [item.date, item.agent, item.source].filter(Boolean).join(' \u00b7 ');
  const cause = item.cause ? `<div class="agent-note">${esc(t('props.cause', { v: item.cause }))}</div>` : '';
  return `<tr class="prop-row${item.hasNumbers ? '' : ' prop-rejected'}" data-status="${esc(item.status)}">
    ${statusCell(item)}
    <td><div class="strong">${esc(item.observation)}</div>${cause}<div class="agent-note mono">${esc(who)}</div></td>
    ${numbersCell(item)}
    <td><div class="mono">${text(item.file)}</div><div class="agent-note">${text(item.change)}</div></td>
    <td>${text(item.effect)}</td>
    <td>${text(item.measure)}<div class="agent-note">${windowLabel(item)}</div></td>
  </tr>`;
}

export function renderProposals() {
  if (!state.data) return;
  const block = (state.data.summary && state.data.summary.proposals) || {};
  const items = block.items || [];
  const host = $('props-body');
  const meta = $('props-meta');
  if (!items.length) {
    meta.textContent = t('props.none');
    host.innerHTML = `<div class="empty-state"><h3>${esc(t('props.emptyTitle'))}</h3>
      <p>${esc(t('props.emptyBody'))}</p></div>`;
    return;
  }
  const counts = block.counts || {};
  meta.textContent = t('props.count', {
    proposed: int(counts.proposed), active: int(counts.active), rejected: int(counts.rejected),
  });
  host.innerHTML = `<div class="table-wrap"><table class="prop-table"><thead><tr>
      <th>${esc(t('props.colStatus'))}</th><th>${esc(t('props.colObservation'))}</th><th>${esc(t('props.colNumbers'))}</th>
      <th>${esc(t('props.colFile'))}</th><th>${esc(t('props.colEffect'))}</th><th>${esc(t('props.colMeasure'))}</th>
    </tr></thead><tbody>${items.map(row).join('')}</tbody></table></div>
    <p class="caption">${esc(t('props.foot'))}</p>`;
}
