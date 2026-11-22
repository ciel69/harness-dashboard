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

export const VIEWS = ['overview', 'tasks', 'money', 'agents', 'projects', 'rules', 'evals', 'review', 'session'];

export const state = {
  data: null,
  view: 'overview',
  grain: 'week',
  costGrain: 'day',
  effMode: 'total',
  effPair: null,
  lang: initialLang(),
  density: readStored(DENSITY_KEY, ['compact', 'full']) || 'compact',
  filters: { q: '', repo: '', outcome: '', mode: '', runtime: '', spec: '', minMax: '', maxMax: '' },
  sort: { key: 'createdAtParsed', dir: -1 },
  selected: null,
  pendingTask: null,
  sessionId: null,
  logsAgent: '*',
  logsWindow: 'all',
  loading: false,
};

export const $ = (id) => document.getElementById(id);

export const actions = { setView: () => {}, setLang: () => {}, refresh: () => {} };
