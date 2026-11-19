'use strict';

import { t } from './i18n.js';

/* Formatting helpers. money/moneyExact append the ruble through t('unit.rub'). */

export const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

export function esc(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
}

export const DASH = '\u2014';

export function num(value, digits = 1) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return n.toFixed(digits);
}

export function int(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return String(Math.round(n));
}

/* Money is what the ledger calls credits, and it is denominated in rubles.
   Small amounts keep a third digit: 0.43 and 0.47 are different tasks. */
export function money(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  const digits = Math.abs(n) < 1 && n !== 0 ? 3 : 2;
  return `${n.toFixed(digits)} ${t('unit.rub')}`;
}

export function moneyCell(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return n.toFixed(Math.abs(n) < 1 && n !== 0 ? 3 : 2);
}

/* Exact rubles for the detail panel: billing keeps four decimals, and the
   difference between 0.4 and 0.44 is a real one. */
export function moneyExact(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return `${n.toFixed(4)} ${t('unit.rub')}`;
}

/* Tokens are read in millions; the exact figure lives in the task panel. */
export function compactNum(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (Math.abs(n) >= 1e4) return `${(n / 1e3).toFixed(1)}k`;
  return String(Math.round(n));
}

export function exactNum(value) {
  if (value === null || value === undefined) return DASH;
  const n = Number(value);
  if (!Number.isFinite(n)) return DASH;
  return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u2009');
}

export function cellClass(...parts) {
  return parts.filter(Boolean).join(' ');
}

/* "2026-11-13" and "2026-11-18" -> "13.11 – 18.11.2026": the year once. */
export function dayRange(from, to) {
  const a = String(from || '').split('-');
  const b = String(to || '').split('-');
  if (a.length !== 3 || b.length !== 3) return `${from || DASH} \u2013 ${to || DASH}`;
  const start = a[0] === b[0] ? `${a[2]}.${a[1]}` : `${a[2]}.${a[1]}.${a[0]}`;
  return `${start} \u2013 ${b[2]}.${b[1]}.${b[0]}`;
}

export function shortTime(isoValue) {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return esc(text);
  return match[4] ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}` : `${match[1]}-${match[2]}-${match[3]}`;
}

/* "2026-11-18T15:23" -> "18.11 15:23" */
export function shortDateTime(isoValue) {
  if (!isoValue) return DASH;
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return text;
  if (!match[4]) return `${match[3]}.${match[2]}`;
  return `${match[3]}.${match[2]} ${match[4]}`;
}
