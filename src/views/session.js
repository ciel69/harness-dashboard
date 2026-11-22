'use strict';

/* The session drill-down (telemetry-plane task 15): `#/session/<id>`.
   Renders `summary.sessions.detail`, which the backend built from the journal's
   spans. Nothing here derives a number: a value the span does not carry prints
   "not recorded", never a zero, and a span kind the payload lacks is named
   instead of drawn as an empty section. */

import { state, $ } from '../state.js';
import { DASH, esc, int, num, shortDateTime } from '../format.js';
import { t } from '../i18n.js';
import { chip } from '../dom.js';

const PREFIX = '/session/';

export function sessionLink(id) {
  return `#${PREFIX}${encodeURIComponent(id)}`;
}

/* The id a hash names (`#/session/<id>`), or null for any other hash. */
export function sessionIdFromHash(hash) {
  const raw = String(hash || '').replace(/^#/, '');
  if (!raw.startsWith(PREFIX)) return null;
  try { return decodeURIComponent(raw.slice(PREFIX.length)) || null; } catch (error) { return null; }
}

const present = (v) => v !== null && v !== undefined && v !== '';
const missing = () => `<span class="dim" title="${esc(t('sess.notRecorded'))}">${esc(t('sess.notRecorded'))}</span>`;
const cell = (v, fmt = int) => (present(v) ? esc(fmt(v)) : missing());
const mono = (v) => (present(v) ? `<span class="mono">${esc(v)}</span>` : missing());

function statusChip(status) {
  if (!present(status)) return missing();
  return chip(status === 'error' ? 'red' : 'neutral', String(status), '');
}

/* TTFT with its sort: an estimate is printed as one, never as a measurement. */
function ttft(span) {
  const kind = span.ttft_kind || 'none';
  if (kind === 'none' || !present(span.ttft_ms)) return `<span class="dim">${esc(t('sess.ttft.none'))}</span>`;
  const tag = chip(kind === 'estimated' ? 'yellow' : 'green', t(`sess.ttft.${kind}`), '');
  return `${esc(int(span.ttft_ms))} ${esc(t('agents.unit.ms'))} ${tag}`;
}

function toolRows(tools) {
  return tools.map((tool) => `<tr class="sess-tool${tool.tool_ok === 0 || tool.status === 'error' ? ' sess-tool-fail' : ''}">
    <td></td><td class="mono">${esc(tool.tool_name || DASH)}</td><td>${statusChip(tool.status)}</td>
    <td class="num">${cell(tool.duration_ms)}</td><td colspan="3"></td></tr>`).join('');
}

function treeHtml(item) {
  const turns = item.turns || [];
  if (!turns.length && !(item.loose_tools || []).length) return '';
  const rows = turns.map((turn) => `<tr class="sess-turn">
    <td class="num">${cell(turn.ordinal)}</td><td>${mono(turn.model)}</td><td>${statusChip(turn.status)}</td>
    <td class="num">${cell(turn.duration_ms)}</td>
    <td class="num">${cell(turn.tokens_in)} / ${cell(turn.tokens_out)}</td>
    <td>${ttft(turn)}</td><td class="num">${(turn.tools || []).length}</td></tr>${toolRows(turn.tools || [])}`).join('');
  const more = item.turns_total > turns.length
    ? `<p class="caption">${esc(t('effm.sessionsShown', { shown: int(turns.length), n: int(item.turns_total) }))}</p>` : '';
  return `<div class="table-wrap"><table class="sess-tree"><thead><tr>
    <th>#</th><th>${esc(t('sess.col.model'))}</th><th>${esc(t('sess.col.status'))}</th>
    <th class="num">${esc(t('sess.col.ms'))}</th><th class="num">${esc(t('sess.col.tokens'))}</th>
    <th>${esc(t('sess.col.ttft'))}</th><th class="num">${esc(t('sess.col.tools'))}</th></tr></thead>
    <tbody>${rows}${toolRows(item.loose_tools || [])}</tbody></table></div>${more}`;
}

function errorsHtml(item) {
  const e = item.tool_errors_spans || {};
  if (!present(e.count)) return `<p class="caption">${esc(t('sess.errors.unmeasured'))}</p>`;
  const names = (e.names || []).map((n) => `<span class="mono">${esc(n.tool_name)}</span> \u00d7${esc(int(n.count))}`).join(', ');
  return `<p>${esc(t('sess.errors.n', { n: int(e.count) }))}${names ? `: ${names}` : ''}</p>`;
}

function interactionsHtml(item) {
  const list = item.interactions || [];
  if (!list.length) return '';
  return `<h4>${esc(t('sess.interactions'))}</h4><ul>${list.map((i) => `<li>${mono(i.span_id)} ${statusChip(i.status)}
    ${present(i.duration_ms) ? esc(int(i.duration_ms)) + ' ' + esc(t('agents.unit.ms')) : ''}</li>`).join('')}</ul>`;
}

/* What the agent said, beside what the plane measured. Two columns, no merge. */
function claimHtml(item) {
  const claimed = item.claimed;
  const body = claimed
    ? `<dl>${Object.keys(claimed.values || {}).map((k) => `<dt>${esc(k)}</dt><dd class="mono">${esc(String(claimed.values[k]))}</dd>`).join('')}</dl>
       ${(claimed.malformed || []).length ? `<p class="caption">${esc(t('sess.claim.malformed', { n: int(claimed.malformed.length) }))}</p>` : ''}`
    : `<p class="dim">${esc(t(`sess.claim.${item.claim_state}`))}</p>`;
  const acc = item.accuracy;
  const accuracy = acc && acc.summary && acc.summary.compared > 0
    ? `<p>${esc(t('sess.claim.accuracy', { m: int(acc.summary.matched), n: int(acc.summary.compared) }))}</p>`
    : `<p class="caption">${esc(t('sess.claim.noAccuracy'))}</p>`;
  const measured = `<dl>
    <dt>${esc(t('sess.m.turns'))}</dt><dd class="mono">${cell(item.turn_count)}</dd>
    <dt>${esc(t('sess.m.tools'))}</dt><dd class="mono">${cell(item.tool_calls)}</dd>
    <dt>${esc(t('sess.m.errors'))}</dt><dd class="mono">${cell(item.tool_errors)}</dd></dl>`;
  return `<div class="sess-claim"><section class="sess-claimed"><h4>${esc(t('sess.claim.title'))}</h4>${body}</section>
    <section class="sess-measured"><h4>${esc(t('sess.measured.title'))}</h4>${measured}</section></div>${accuracy}`;
}

function liveness(item) {
  const age = item.liveness === 'stale' && present(item.liveness_age_minutes)
    ? ` \u00b7 ${esc(t('sess.age', { m: num(item.liveness_age_minutes, 0) }))}` : '';
  return `${esc(item.liveness || DASH)}${age}`;
}

function headHtml(item) {
  const facts = [
    ['sess.f.origin', esc(item.origin || DASH)], ['sess.f.agent', esc(item.agent || DASH)],
    ['sess.f.repo', esc(item.repo || DASH)], ['sess.f.runtime', esc(item.runtime || DASH)],
    ['sess.f.started', esc(shortDateTime(item.started_at))],
    ['sess.f.liveness', liveness(item)],
    ['sess.f.join', `${esc(item.join_kind || DASH)}${present(item.join_confidence) ? ` (${esc(num(item.join_confidence, 2))})` : ''}`],
    ['sess.f.models', esc((item.models || []).join(', ') || DASH)],
  ];
  return `<dl class="agents-owner-facts">${facts.map(([k, v]) => `<div><dt>${esc(t(k))}</dt><dd class="mono">${v}</dd></div>`).join('')}</dl>`;
}

export function sessionBodyHtml(detail, id) {
  const item = ((detail || {}).items || []).find((entry) => entry.id === id);
  if (!item) return `<div class="empty-state"><p>${esc(t('sess.notFound', { id }))}</p></div>`;
  const absent = (item.absent_kinds || []).length
    ? `<p class="caption warn-line">${esc(t('sess.absent', { kinds: item.absent_kinds.join(', ') }))}</p>` : '';
  return `<h3 class="mono">${esc(item.id)}</h3><p>${esc(item.purpose || '')}</p>${headHtml(item)}${absent}
    ${treeHtml(item)}${errorsHtml(item)}${interactionsHtml(item)}${claimHtml(item)}`;
}

export function renderSession() {
  const host = $('session-body');
  if (!host || !state.data) return;
  const detail = ((state.data.summary || {}).sessions || {}).detail;
  host.innerHTML = state.sessionId ? sessionBodyHtml(detail, state.sessionId) : '';
}

/* Sessions of one agent as links, for the Agents row: selection, no arithmetic. */
export function agentSessionLinks(agent, limit = 8) {
  const items = (((state.data || {}).summary || {}).sessions || {}).detail;
  const own = ((items || {}).items || []).filter((item) => item.agent === agent);
  if (!own.length) return '';
  return `<details class="agent-sessions"><summary>${esc(t('sess.open', { n: int(own.length) }))}</summary>
    ${own.slice(0, limit).map((item) => `<div><a class="mono" href="${esc(sessionLink(item.id))}">${esc(item.id)}</a></div>`).join('')}</details>`;
}
