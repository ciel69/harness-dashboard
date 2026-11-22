'use strict';

/* The logs panel of the Agents screen (telemetry-plane task 19): renders
   `summary.logs`, which the backend already counted. Nothing here derives a
   number. Four rules decide what a reader sees:

   - every class is a row, zero included: `provider-5xx: 0` beside `mcp: 45062`
     is the point of the classification, so a zero prints as a zero;
   - the class that dominates is marked, and the bar of every row is drawn
     against the largest one, so the leader is legible before a number is read;
   - "without a session" is a row of its own, always present, never spread over
     the sessions by a guess from the timestamp;
   - the agent and window selectors only choose which of the backend's scopes to
     draw (`block.scopes[agent][window]`, each built by the same call the analyst
     bundle uses), so the panel and the bundle print one number for one pair.

   A log row that carries a session id is a link to that session's drill-down; a
   row without one stays plain text - it has no address and none is invented.

   An absent log is an empty state, not seven zeros: "nothing was read" and
   "read, and clean" are different sentences. */

import { state, $ } from '../state.js';
import { DASH, esc, int, num } from '../format.js';
import { t } from '../i18n.js';
import { chip } from '../dom.js';
import { sessionLink } from './session.js';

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

/* A link only where the backend named a session: a run id or a directory is
   shown as the text it is. */
function address(row) {
  const text = esc(row.session);
  if (!row.sessionId) return text;
  return `<a href="${esc(sessionLink(row.sessionId))}" title="${esc(t('logs.openSession'))}">${text}</a>`;
}

function whereTable(view) {
  const none = view.withoutSession || {};
  const rows = (view.sessions || []).map((row) => `<tr>
      <td class="logs-addr mono" title="${esc(row.session)}">${address(row)}</td>
      <td class="num">${esc(int(row.total))}</td><td>${breakdown(row.counts)}</td></tr>`).join('');
  const shown = (view.sessions || []).length;
  const more = view.sessionsTotal > shown
    ? `<p class="caption">${esc(t('logs.shown', { shown: int(shown), n: int(view.sessionsTotal) }))}</p>` : '';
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

function span(view) {
  if (!view.from) return '';
  const range = view.from === view.to ? view.from : `${view.from} \u2013 ${view.to}`;
  return ` ${t('logs.span', { range })}`;
}

/* The scope the selectors name; an agent or window the payload does not carry
   falls back to "every agent, the whole log" instead of drawing nothing. */
function pick(block) {
  const scopes = block.scopes || {};
  const all = (block.filter && block.filter.all) || '*';
  const byAgent = scopes[state.logsAgent] || scopes[all] || {};
  return byAgent[state.logsWindow] || byAgent.all || block;
}

function option(value, label, current) {
  return `<option value="${esc(value)}"${value === current ? ' selected' : ''}>${esc(label)}</option>`;
}

/* The selectors live outside `logs-body`, so drawing the counts again never
   takes the focus away from the control the reader just used. */
function renderControls(block) {
  const filter = block.filter || {};
  const agents = [option(filter.all || '*', t('logs.allAgents'), state.logsAgent)]
    .concat((filter.agents || []).map((name) => option(name, name, state.logsAgent)));
  const windows = (filter.windows || []).map((win) => option(win.id, t(`logs.window.${win.id}`), state.logsWindow));
  $('logs-controls').innerHTML = `<div class="field"><label for="logs-agent">${esc(t('logs.agent'))}</label>
      <select id="logs-agent">${agents.join('')}</select></div>
    <div class="field"><label for="logs-window">${esc(t('logs.windowLabel'))}</label>
      <select id="logs-window">${windows.join('')}</select></div>`;
}

function windowNote(block) {
  const win = ((block.filter && block.filter.windows) || []).find((w) => w.id === state.logsWindow);
  return win && win.from ? ` ${t('logs.windowDays', { from: win.from, to: win.to })}` : '';
}

function drawBody(block) {
  const view = pick(block);
  const classes = view.classes || [];
  const max = Math.max(0, ...classes.map((row) => row.count));
  $('logs-meta').textContent = t('logs.count', { errors: int(view.errors), retries: int(view.retries) });
  const table = `<div class="table-wrap"><table class="logs-table"><thead><tr>
      <th>${esc(t('logs.colClass'))}</th><th class="num">${esc(t('logs.colCount'))}</th>
      <th class="num">${esc(t('logs.colShare'))}</th><th aria-hidden="true"></th>
    </tr></thead><tbody>${classes.map((row) => classRow(row, view.dominant, max)).join('')}</tbody></table></div>`;
  const line = t('logs.counted', {
    lines: int(block.lines), errors: int(view.errors), retries: int(view.retries), malformed: int(block.malformed),
  }) + span(view) + windowNote(block);
  $('logs-body').innerHTML = `<div class="logs-grid"><div>${table}</div><div>${whereTable(view)}</div></div>
    <p class="caption">${esc(line)}</p>`;
}

export function renderLogs() {
  if (!state.data) return;
  const block = (state.data.summary && state.data.summary.logs) || {};
  if (!block.present) {
    $('logs-controls').innerHTML = '';
    $('logs-meta').textContent = t('logs.none');
    $('logs-body').innerHTML = `<div class="empty-state"><h3>${esc(t('logs.emptyTitle'))}</h3>
      <p>${esc(t('logs.emptyBody'))}</p></div>`;
    return;
  }
  renderControls(block);
  drawBody(block);
}

/* One listener on the controls' host: a change re-scopes the counts only. */
export function bindLogs() {
  $('logs-controls').addEventListener('change', (event) => {
    const id = event.target && event.target.id;
    if (id === 'logs-agent') state.logsAgent = event.target.value;
    else if (id === 'logs-window') state.logsWindow = event.target.value;
    else return;
    if (state.data) drawBody((state.data.summary && state.data.summary.logs) || {});
  });
}
