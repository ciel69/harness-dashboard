'use strict';

import { t, kindLabel } from './i18n.js';
import { esc } from './format.js';

export function chip(status, label, title) {
  return `<span class="chip chip-${esc(status || 'neutral')}"${title ? ` title="${esc(title)}"` : ''}>${esc(label)}</span>`;
}

/* The index version beside a number: a score without its version is a number from an unknown era. */
export function versionBadge(version) {
  if (!version) return '';
  return `<span class="ver" title="${esc(t('effm.verTip', { version }))}">${esc(version)}</span>`;
}

export function statusWord(status) {
  return t(`status.${status || 'unknown'}`);
}

/* A green chip on every card is noise: the left border already carries the
   status, so only a problem or a missing number gets a word. */
export function statusChip(status, label, title) {
  if (status === 'green' || status === 'neutral') return '';
  return chip(status, label || statusWord(status), title);
}

export function warnMark(kinds) {
  if (!kinds || !kinds.length) return '';
  const text = kinds.map((kind) => kindLabel(kind)).join(', ');
  return `<svg class="warn-mark" width="10" height="10" viewBox="0 0 10 10" role="img" aria-label="${esc(text)}" style="vertical-align:baseline;margin-left:4px"><title>${esc(text)}</title><path d="M5 1 L9.4 9 L0.6 9 Z" fill="#e35b5f"/></svg>`;
}

export function codeBlock(command) {
  return `<div class="code-block"><code>${esc(command)}</code>` +
    `<button type="button" class="copy-btn" data-copy="${esc(command)}">${esc(t('app.copy'))}</button></div>`;
}

export function kpiCard(options) {
  return `<div class="kpi" data-status="${esc(options.status || 'neutral')}"${options.valueTitle ? ` title="${esc(options.valueTitle)}"` : ''}>
    <div class="kpi-head">
      <span class="kpi-label"${options.title ? ` title="${esc(options.title)}"` : ''}>${esc(options.label)}</span>
      ${statusChip(options.status || 'neutral', options.statusLabel, options.title)}
    </div>
    <div class="kpi-value">${options.value}${options.unit ? `<small>${esc(options.unit)}</small>` : ''}</div>
    <div class="kpi-sub">${options.sub || ''}</div>
  </div>`;
}

export function showBanner(id, text) {
  const banner = document.getElementById(id);
  banner.textContent = text;
  banner.hidden = false;
}

export function hideBanner(id) {
  document.getElementById(id).hidden = true;
}

export function setStatusDot(status) {
  const dot = document.getElementById('status-dot');
  dot.dataset.status = status;
  dot.title = t(`app.dot.${status}`) || status;
}

export function flash(button, text) {
  const original = button.textContent;
  button.textContent = text;
  setTimeout(() => { button.textContent = original; }, 1100);
}
