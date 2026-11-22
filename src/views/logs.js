'use strict';

/* The logs panel of the Agents screen (telemetry-plane task 19): renders
   `summary.logs`, which the backend already counted. Nothing here derives a
   number. Three rules decide what a reader sees:

   - every class is a row, zero included: `provider-5xx: 0` beside `mcp: 45062`
     is the point of the classification, so a zero prints as a zero;
   - the class that dominates is marked, and the bar of every row is drawn
     against the largest one, so the leader is legible before a number is read;
   - "without a session" is a row of its own, always present, never spread over
     the sessions by a guess from the timestamp.

   An absent log is an empty state, not seven zeros: "nothing was read" and
   "read, and clean" are different sentences. */

import { state, $ } from '../state.js';
import { DASH, esc, int, num } from '../format.js';
import { t } from '../i18n.js';
import { chip } from '../dom.js';

/* A dictionary word with a fallback: a class the dictionary does not know yet
   prints as itself, never as a raw `logs.*` key. */
function word(key, fallback) {
  const text = t(key);
  return text === key ? fallback : text;
}

function classRow(row, dominant, max) {
  const zero = row.count === 0;
  const share = row.share === null || row.share === undefined ? DASH : `${num(row.share, 1)}%`;
  const width = max ? Math.max(row.count ? 2 : 0, Math.round((100 * row.count) / max)) : 0;
  const lead = row.class === dominant ? chip('blue', t('logs.dominant')) : '';
  const note = zero ? `<div class="agent-note">${esc(t('logs.zeroNote'))}</div>` : '';
  const cls = ['logs-row', zero && 'logs-zero', row.class === dominant && 'logs-dominant'].filter(Boolean).join(' ');
  return `<tr class="${cls}" data-class="${esc(row.class)}">
    <td><div class="mono strong" title="${esc(word(`logs.classTip.${row.class}`, ''))}">${esc(row.class)} ${lead}</div>${note}</td>
    <td class="num">${esc(int(row.count))}</td>
    <td class="num">${esc(share)}</td>
    <td class="logs-bar-cell" aria-hidden="true"><span class="logs-bar"><i style="width:${width}%"></i></span></td>
  </tr>`;
}

function breakdown(counts) {
  const parts = Object.keys(counts || {}).filter((name) => counts[name] > 0)
    .sort((a, b) => counts[b] - counts[a] || a.localeCompare(b))
    .map((name) => `<span class="mono">${esc(name)}\u00a0${esc(int(counts[name]))}</span>`);
  return parts.length ? parts.join(' \u00b7 ') : `<span class="dim">${esc(DASH)}</span>`;
}

function whereTable(block) {
  const none = block.withoutSession || {};
  const rows = (block.sessions || []).map((row) => `<tr>
      <td class="logs-addr mono" title="${esc(row.session)}">${esc(row.session)}</td>
      <td class="num">${esc(int(row.total))}</td><td>${breakdown(row.counts)}</td></tr>`).join('');
  const shown = (block.sessions || []).length;
  const more = block.sessionsTotal > shown
    ? `<p class="caption">${esc(t('logs.shown', { shown: int(shown), n: int(block.sessionsTotal) }))}</p>` : '';
  return `<h3 class="agents-group">${esc(t('logs.whereTitle'))}</h3>
    <div class="table-wrap"><table class="logs-table"><thead><tr>
      <th>${esc(t('logs.colWhere'))}</th><th class="num">${esc(t('logs.colErrors'))}</th><th>${esc(t('logs.colByClass'))}</th>
    </tr></thead><tbody>
      <tr class="logs-nosession"><td><div class="strong">${esc(t('logs.withoutSession'))}</div>
        <div class="agent-note">${esc(t('logs.withoutSessionNote'))}</div></td>
        <td class="num">${esc(int(none.errors))}</td>
        <td>${esc(t('logs.retriesN', { n: int(none.retries) }))}</td></tr>
      ${rows}
    </tbody></table></div>${more}`;
}

function span(block) {
  if (!block.spanComplete) return ` ${t('logs.spanPartial')}`;
  if (!block.from) return '';
  const range = block.from === block.to ? block.from : `${block.from} \u2013 ${block.to}`;
  return ` ${t('logs.span', { range })}`;
}

export function renderLogs() {
  if (!state.data) return;
  const block = (state.data.summary && state.data.summary.logs) || {};
  const host = $('logs-body');
  const meta = $('logs-meta');
  if (!block.present) {
    meta.textContent = t('logs.none');
    host.innerHTML = `<div class="empty-state"><h3>${esc(t('logs.emptyTitle'))}</h3>
      <p>${esc(t('logs.emptyBody'))}</p></div>`;
    return;
  }
  const classes = block.classes || [];
  const max = Math.max(0, ...classes.map((row) => row.count));
  meta.textContent = t('logs.count', { errors: int(block.errors), retries: int(block.retries) });
  const table = `<div class="table-wrap"><table class="logs-table"><thead><tr>
      <th>${esc(t('logs.colClass'))}</th><th class="num">${esc(t('logs.colCount'))}</th>
      <th class="num">${esc(t('logs.colShare'))}</th><th aria-hidden="true"></th>
    </tr></thead><tbody>${classes.map((row) => classRow(row, block.dominant, max)).join('')}</tbody></table></div>`;
  const line = t('logs.counted', {
    lines: int(block.lines), errors: int(block.errors), retries: int(block.retries), malformed: int(block.malformed),
  }) + span(block);
  host.innerHTML = `<div class="logs-grid"><div>${table}</div><div>${whereTable(block)}</div></div>
    <p class="caption">${esc(line)}</p>`;
}
