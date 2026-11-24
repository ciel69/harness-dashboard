'use strict';

/* The telemetry view: the four screens this page used to draw (agents, the
 * efficiency matrix, runtime logs, the session drill-down) are gone, and this
 * block stands in their place. It does not draw telemetry - it sends the reader
 * to Grafana, which holds the same numbers beside the spans that produced them.
 *
 * Three rules decide what a row may contain:
 *
 * - **A link only to a dashboard that exists.** Grafana answers 404 for a uid it
 *   does not serve, so a link to a retired panel reads as a broken page, which
 *   is worse than a sentence. `otel-tokens` is the one dashboard the stack
 *   provisions; the rest of the panels wait in the `frontend-vue` spec.
 * - **A link only with an address.** The token link needs a session id and the
 *   trace link needs a dispatch id. Without one, the row says so instead of
 *   rendering a link that would open an empty view.
 * - **A retired panel names where it went.** No dead uid, no silent removal.
 *
 * Every url is built in `../config.js`: the base URL and the dashboard uids are
 * spelled there and nowhere else.
 */

import { state, $ } from '../state.js';
import { esc } from '../format.js';
import { t } from '../i18n.js';
import { GRAFANA_BASE, dashboardUrl, tempoExploreUrl } from '../config.js';

/* A link that opens in a new tab, or the sentence that replaces it. */
function destination(href, fallback) {
  if (!href) return `<span class="tele-off">${esc(t(fallback))}</span>`;
  return `<a class="tele-link mono" href="${esc(href)}" target="_blank" rel="noopener">${esc(href)}</a>
    <div class="agent-note">${esc(t('tele.newTab'))}</div>`;
}

function rowHtml(row) {
  return `<tr>
    <td><div class="strong">${esc(t(row.label))}</div><div class="agent-note">${esc(t(row.note))}</div></td>
    <td>${destination(row.href, row.fallback)}</td>
  </tr>`;
}

function linkRows() {
  const sessionId = state.sessionId || null;
  const dispatchId = state.dispatchId || null;
  return [
    {
      label: 'tele.tokens',
      note: 'tele.tokens.note',
      href: dashboardUrl('otel-tokens', 'session_id', sessionId),
      fallback: 'tele.tokens.none',
    },
    {
      label: 'tele.trace',
      note: 'tele.trace.note',
      /* The id goes into a TraceQL string literal, so it is escaped the way the
         query language expects rather than interpolated raw: an id carrying a
         quote or a backslash would otherwise end the literal early and turn the
         whole link into a syntax error instead of a search. */
      href: dispatchId ? tempoExploreUrl(`{ span.harness.dispatch_id = "${dispatchId.replace(/[\\"]/g, '\\$&')}" }`) : null,
      fallback: 'tele.trace.none',
    },
  ].map(rowHtml).join('');
}

/* The panels that used to live here. Each one names the spec that carries it
 * now, so the reader is sent somewhere instead of being told "removed". */
const RETIRED = ['tele.retired.tasks', 'tele.retired.efficiency', 'tele.retired.logs', 'tele.retired.session'];

export function renderTelemetry() {
  const host = $('telemetry-body');
  if (!host) return;
  host.innerHTML = `<div class="table-wrap"><table class="tele-table"><thead><tr>
      <th>${esc(t('tele.colWhat'))}</th><th>${esc(t('tele.colWhere'))}</th>
    </tr></thead><tbody>${linkRows()}</tbody></table></div>
    <p class="caption mono">${esc(t('tele.base', { base: GRAFANA_BASE }))}</p>
    <h3 class="agents-group">${esc(t('tele.retired.title'))}</h3>
    <p class="caption">${esc(t('tele.retired.caption'))}</p>
    <ul class="tele-retired">${RETIRED.map((key) => `<li>${esc(t(key))}</li>`).join('')}</ul>`;
}
