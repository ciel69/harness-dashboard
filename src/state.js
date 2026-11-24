'use strict';

/* Global state and DOM helpers. No imports. */

export const SVG_NS = 'http://www.w3.org/2000/svg';
export const LANG_KEY = 'harness.lang';
export const DENSITY_KEY = 'harness.density';
export const METRIC_KEY = 'harness.metric';

export function readStored(key, allowed) {
  try {
    const value = window.localStorage.getItem(key);
    return allowed.includes(value) ? value : null;
  } catch (error) {
    return null;
  }
}

export function writeStored(key, value) {
  try { window.localStorage.setItem(key, value); } catch (error) { /* private mode: keep the session choice */ }
}

export function initialLang() {
  const stored = readStored(LANG_KEY, ['ru', 'en']);
  if (stored) return stored;
  const browser = (navigator.language || 'en').toLowerCase();
  return browser.indexOf('ru') === 0 ? 'ru' : 'en';
}

/* The four transcript-era views are gone (otel-metrics task 11): `telemetry`
 * is where their links live now. */
export const VIEWS = ['overview', 'tasks', 'money', 'telemetry', 'projects', 'rules', 'evals', 'review'];

export const state = {
  data: null,
  view: 'overview',
  grain: 'week',
  costGrain: 'day',
  lang: initialLang(),
  density: readStored(DENSITY_KEY, ['compact', 'full']) || 'compact',
  filters: { q: '', repo: '', outcome: '', mode: '', runtime: '', spec: '', minMax: '', maxMax: '' },
  sort: { key: 'createdAtParsed', dir: -1 },
  selected: null,
  pendingTask: null,
  /* The two ids a Grafana link can be addressed with: a session (`#session/<id>`
   * used to be the drill-down screen) and a dispatch (`?dispatch=<id>`). Null
   * means "no link" - never a link to an empty dashboard. */
  sessionId: null,
  dispatchId: null,
  loading: false,
};

export const $ = (id) => document.getElementById(id);

export const actions = { setView: () => {}, setLang: () => {}, refresh: () => {} };
