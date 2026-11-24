'use strict';

/* Harness dashboard client. No frameworks, no external assets: charts are hand-built SVG. */

import { fetchState, forgetTags } from './api.js';
import { SVG_NS, LANG_KEY, DENSITY_KEY, METRIC_KEY, VIEWS, state, $, readStored, writeStored, initialLang, actions } from './state.js';
import { ESCAPES, DASH, esc, num, int, money, moneyCell, moneyExact, compactNum, exactNum, cellClass, dayRange, shortTime, shortDateTime } from './format.js';
import { I18N, t, fieldLabel, kindLabel, applyStaticLang } from './i18n.js';
import { chip, statusWord, statusChip, warnMark, codeBlock, kpiCard, showBanner, hideBanner, setStatusDot, flash } from './dom.js';
import { svgEl, niceStep, hostWidth, visibleBuckets } from './charts/svg.js';
import { factorValue, medianOf, dayTipHtml, tipCard, priceTipCard, chartBand, openChartTip, placeChartTip, closeChartTip, scheduleChartTipClose, cancelChartTipClose, FACTOR_LABEL } from './tips.js';
import { renderSpendChart } from './charts/spend.js';
import { renderHeatmap } from './views/heatmap.js';
import { renderTelemetry } from './views/telemetry.js';
import { registerCursor, setCursorDay, getCursorDay } from './charts/cursor.js';

/* Tip close is deferred so the pointer can travel from a chart band into the
   tip itself (it carries the copy button). */



/* A green chip on every card is noise: the left border already carries the
   status, so only a problem or a missing number gets a word. */



/* ------------------------------------------------------------------ */
/* boot                                                                */
/* ------------------------------------------------------------------ */

const JOB_FRAME_GRACE_MS = 10000; // a running job with no frame this long is checked with one GET
const TRANSPORT = 'sse'; // 'poll' brings the 15 s timer and the job polling back

/* `#session/<id>` used to be the drill-down screen. The screen is gone; the
 * hash now only supplies the session id that the Telemetry view's token link
 * points at, so an old bookmark still leads somewhere useful. */
const SESSION_HASH_PREFIX = 'session/';

function idFromHash(hash, prefix) {
  const raw = String(hash || '').replace(/^#/, '');
  if (!raw.startsWith(prefix)) return null;
  /* A hash is a path, not a query string: stop at `?`/`&` so an id never
     swallows whatever a hand-edited URL appended after it. */
  const id = raw.slice(prefix.length).split(/[?&\s]/)[0];
  try { return decodeURIComponent(id) || null; } catch (error) { return null; }
}

function init() {
  applyStaticLang();

  document.querySelectorAll('.tabs button').forEach((button) => {
    button.addEventListener('click', () => setView(button.dataset.view));
  });

  /* A project card is a plain `href="#projects/<repo>"` link: a fragment
     navigation pushes a history entry by itself, so Back returns to the index
     while a tab click only replaces the hash and never grows the history. */

  /* "All projects" is also a plain hash link, but a hash equal to the current
     one fires no hashchange, so the index never came back. The click is handled
     here instead of relying on the router. */
  const backLink = document.querySelector('#projects-detail .back-link');
  if (backLink) {
    backLink.addEventListener('click', (event) => {
      event.preventDefault();
      state.project = null;
      history.replaceState(null, '', '#projects');
      renderProjects();
    });
  }
  $('refresh').addEventListener('click', () => loadData());

  $('lang-switch').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-lang]');
    if (button) setLang(button.dataset.lang);
  });

  $('chart-grain').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-grain]');
    if (!button) return;
    state.grain = button.dataset.grain;
    document.querySelectorAll('#chart-grain button').forEach((item) => {
      item.classList.toggle('on', item.dataset.grain === state.grain);
    });
    if (state.data) renderChart();
  });

  ['cost-grain', 'money-grain'].forEach((id) => {
    const host = $(id);
    if (!host) return;
    host.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-grain]');
      if (!button) return;
      state.costGrain = button.dataset.grain;
      syncCostGrain();
      if (state.data) {
        renderEfficiency();
        renderMoney();
      }
    });
  });

  $('money-top-table').addEventListener('click', (event) => {
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    setView('tasks');
    openTask(row.dataset.key);
  });

  const tip = $('chart-tip');
  if (tip) {
    tip.addEventListener('mouseenter', () => {
      cancelChartTipClose();
    });
    tip.addEventListener('mouseleave', closeChartTip);
  }

  document.addEventListener('click', (event) => {
    if (!tip || tip.hidden) return;
    if (tip.contains(event.target)) return;
    if (event.target.closest && event.target.closest('.eff-band')) return;
    closeChartTip();
  });
  window.addEventListener('scroll', closeChartTip, { passive: true });

  $('task-density').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-density]');
    if (button) setDensity(button.dataset.density);
  });

  $('task-table-wrap').addEventListener('click', (event) => {
    const header = event.target.closest('th[data-sort]');
    if (header) {
      const key = header.dataset.sort;
      if (state.sort.key === key) state.sort.dir *= -1;
      else state.sort = { key, dir: key === 'createdAtParsed' || header.dataset.type === 'num' ? -1 : 1 };
      renderTaskTable();
      return;
    }
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) return; // price cell opens tip, not panel
    const row = event.target.closest('tr[data-key]');
    if (row) openTask(row.dataset.key);
  });
  $('task-table-wrap').addEventListener('mouseenter', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const key = priceCell.dataset.key;
    const row = state.data.ledger.find((r) => r.key === key);
    if (!row) return;
    openChartTip(priceTipCard(row), event.clientX, event.clientY);
  }, true);
  // mouseout, not mouseleave: leaving the cell for the tip itself must keep the card
  // open, and the pointer has to cross other cells to reach it.
  $('task-table-wrap').addEventListener('mouseout', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const to = event.relatedTarget;
    if (to && (to === priceCell || priceCell.contains(to))) return;
    if (to && to.closest && to.closest('#chart-tip')) return;
    scheduleChartTipClose();
  }, true);
  $('task-table-wrap').addEventListener('focusin', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (!priceCell) return;
    const key = priceCell.dataset.key;
    const row = state.data.ledger.find((r) => r.key === key);
    if (!row) return;
    const rect = priceCell.getBoundingClientRect();
    openChartTip(priceTipCard(row), rect.left + rect.width / 2, rect.top + rect.height);
  });
  $('task-table-wrap').addEventListener('focusout', (event) => {
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) scheduleChartTipClose();
  });
  $('task-table-wrap').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const priceCell = event.target.closest('td.price-cell');
    if (priceCell) {
      event.preventDefault();
      return; // price cell doesn't open panel on Enter/Space
    }
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    event.preventDefault();
    openTask(row.dataset.key);
  });

  $('task-filters').addEventListener('input', onFilterInput);
  $('task-filters').addEventListener('change', onFilterInput);
  $('task-filters').addEventListener('click', (event) => {
    if (event.target.closest('[data-reset]')) {
      state.filters = { q: '', repo: '', outcome: '', mode: '', runtime: '', spec: '', minMax: '', maxMax: '' };
      renderTasks();
    }
  });

  $('scrim').addEventListener('click', closeTask);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeChartTip();
      closeTask();
    }
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    const text = button.getAttribute('data-copy') || '';
    try {
      await navigator.clipboard.writeText(text);
      flash(button, t('app.copied'));
    } catch (err) {
      const code = button.parentElement && button.parentElement.querySelector('code');
      if (code) {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        flash(button, t('app.selected'));
      }
    }
  });

  let resizeTimer = null;
  window.addEventListener('resize', () => {
    if (!state.data) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      /* Charts bake their measured width into the viewBox, so a resize has to
         redraw the visible view: the same one renderer setView uses. */
      const render = VIEW_RENDERERS[state.view];
      if (render) render();
    }, 120);
  });

  syncDensityButtons();
  syncCostGrain();
  $('generated').textContent = t('app.loading');

  /* The two ids a Grafana link in the Telemetry view can be addressed with.
     They used to route to the session drill-down screen, which is gone: the
     hash and the query string are read here only to fill those links. */
  state.sessionId = idFromHash(location.hash, SESSION_HASH_PREFIX);
  state.dispatchId = new URLSearchParams(location.search).get('dispatch') || null;
  /* `#session/<id>` no longer names a screen of its own: an old bookmark opens
     the Telemetry view, which is where the session's token link lives. */
  const initial = state.sessionId ? 'telemetry' : (location.hash || '').replace('#', '');
  const [initialView, ...rest] = initial.split('/');
  if (initialView === 'tasks' && rest.length) {
    state.pendingTask = decodeURIComponent(rest.join('/'));
  }
  // Same rule as the hashchange handler: `#projects/<repo>/spec/<name>` opens the
  // project, and a reload of that URL must not fall back to the index.
  if (initialView === 'projects' && rest.length >= 3 && rest[rest.length - 2] === 'spec') {
    state.project = decodeURIComponent(rest.slice(0, -2).join('/'));
  } else {
    state.project = initialView === 'projects' && rest.length ? decodeURIComponent(rest.join('/')) : null;
  }
  setView(VIEWS.includes(initialView) ? initialView : 'overview', false);
  /* A hash edited by hand (or a link pasted into the same tab) still switches
     the view instead of silently doing nothing. `#projects/<repo>` opens that
     project's page. */
  window.addEventListener('hashchange', () => {
    /* `#session/<id>` is no longer a screen; it now only sets the session the
       token link points at, and lands on the Telemetry view that holds it. */
    const sid = idFromHash(location.hash, SESSION_HASH_PREFIX);
    if (sid) {
      state.sessionId = sid;
      setView('telemetry', false);
      return;
    }
    const raw = (location.hash || '').replace('#', '');
    const [view, ...parts] = raw.split('/');
    if (!VIEWS.includes(view)) return;
    
    /* Handle #projects/<repo>/spec/<name> */
    if (view === 'projects' && parts.length >= 3 && parts[parts.length - 2] === 'spec') {
      const repo = parts.slice(0, -2).join('/');
      state.project = decodeURIComponent(repo);
    } else {
      state.project = view === 'projects' && parts.length ? decodeURIComponent(parts.join('/')) : null;
    }
    
    setView(view, false);
  });
  loadData();
  
  let refreshInterval = null;
  let events = null;

  function startAutoRefresh() {
    if (refreshInterval) return;
    refreshInterval = setInterval(() => {
      if (document.visibilityState === 'visible' && !state.loading) {
        loadData();
      }
    }, 15000);
  }

  function stopAutoRefresh() {
    if (refreshInterval) {
      clearInterval(refreshInterval);
      refreshInterval = null;
    }
  }

  function closeEvents() {
    if (events) {
      events.close();
      events = null;
    }
  }

  function parseFrame(event) {
    try { return JSON.parse(event.data); } catch (error) { return null; }
  }

  function connectEvents() {
    if (events) return;
    events = new EventSource('/api/events');
    /* The server sends no `event:` line: the frame type is in the JSON body,
       so named listeners would never fire. One onmessage dispatches on it. */
    const handlers = {
      hello: () => {},
      ping: () => {},
      job: (message) => onJobFrame(message.payload),
      invalidate: (message) => {
        const sections = message.payload && message.payload.sections;
        if (Array.isArray(sections) && sections.length) refreshSections(sections);
        else loadData();
      },
      reload: () => {
        forgetTags();
        loadData();
      },
    };
    events.onmessage = (event) => {
      const message = parseFrame(event);
      const handler = message && handlers[message.type];
      if (handler) handler(message);
    };
  }

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      if (TRANSPORT === 'poll') startAutoRefresh();
      else {
        connectEvents();
        loadData();
      }
    } else if (TRANSPORT === 'poll') {
      stopAutoRefresh();
    } else {
      closeEvents();
    }
  });

  if (TRANSPORT === 'poll') startAutoRefresh();
  else if (document.visibilityState === 'visible') connectEvents();
}

async function refreshSections(names) {
  let answer;
  try {
    answer = await fetchState('?sections=' + names.join(','));
  } catch (error) {
    setStatusDot('error');
    return;
  }
  if (answer.status === 304) return;
  if (answer.status < 200 || answer.status >= 300 || !answer.json || !state.data) return;
  Object.keys(answer.json).forEach((key) => {
    if (key === 'revision' || key === 'generatedAt') return;
    state.data[key] = answer.json[key];
  });
  state.data.revision = answer.json.revision;
  if (answer.json.ledger) decorateRows(state.data.ledger || []);
  setStatusDot('ok');
  renderAll();
}

function syncCostGrain() {
  ['cost-grain', 'money-grain'].forEach((id) => {
    const host = $(id);
    if (!host) return;
    host.querySelectorAll('button[data-grain]').forEach((button) => {
      button.classList.toggle('on', button.dataset.grain === state.costGrain);
      button.setAttribute('aria-pressed', String(button.dataset.grain === state.costGrain));
    });
  });
}

function setLang(lang) {
  if (lang !== 'ru' && lang !== 'en') return;
  if (lang === state.lang) return;
  state.lang = lang;
  writeStored(LANG_KEY, lang);
  applyStaticLang();
  if (state.data) renderAll();
  else $('generated').textContent = t('app.loading');
}
actions.setLang = setLang;


function setDensity(density) {
  if (density !== 'compact' && density !== 'full') return;
  if (density === state.density) return;
  state.density = density;
  writeStored(DENSITY_KEY, density);
  syncDensityButtons();
  if (state.data) renderTaskTable();
}

function syncDensityButtons() {
  document.querySelectorAll('#task-density button').forEach((button) => {
    button.classList.toggle('on', button.dataset.density === state.density);
    button.setAttribute('aria-pressed', String(button.dataset.density === state.density));
  });
}


/* Every view has exactly one renderer, the one renderAll uses too: showing a
   view must draw the whole view, not a hand-picked subset of it (the spend
   chart and the activity calendar used to stay stale that way). */
const VIEW_RENDERERS = {
  overview: renderOverview,
  tasks: renderTasks,
  money: renderMoney,
  telemetry: renderTelemetry,
  projects: renderProjects,
  rules: renderRules,
  evals: renderEvals,
  review: renderReview,
};

function setView(view, push = true) {
  state.view = view;
  /* A tab click is fresh navigation, not "return to the page I left": the
     Projects tab means the index. A hash-driven call (push === false) keeps the
     deep-linked project page. */
  if (push && view === 'projects') state.project = null;
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.setAttribute('aria-selected', String(button.dataset.view === view));
  });
  document.querySelectorAll('.view').forEach((section) => {
    section.hidden = section.id !== `view-${view}`;
  });
  if (view !== 'tasks') hidePanel();
  if (push) history.replaceState(null, '', `#${view}`);
  if (!state.data) return;
  const render = VIEW_RENDERERS[view];
  if (render) render();
}
actions.setView = setView;


async function loadData() {
  if (state.loading) return;
  state.loading = true;
  setStatusDot('loading');

  let body = null;
  try {
    const answer = await fetchState('');
    if (answer.status === 304 && state.data) {
      hideBanner('error-banner');
      setStatusDot('ok');
      state.loading = false;
      return;
    }
    body = answer.json;
    if (answer.status < 200 || answer.status >= 300) throw new Error((body && body.error) || `HTTP ${answer.status}`);
  } catch (error) {
    setStatusDot('error');
    showBanner('error-banner', t('app.loadError', { msg: error.message }));
    state.loading = false;
    return;
  }

  /* The payload is good from here on: a rendering problem must not be reported
     as a network failure, and one broken section must not blank the others. */
  state.data = body;
  decorateRows(body.ledger || []);
  hideBanner('error-banner');
  setStatusDot('ok');
  renderAll();
  /* The first setView ran before the payload existed and returned early, so the
     active view (a deep-linked project page, for instance) renders now. */
  setView(state.view, false);
  state.loading = false;
}

/* Old ledger rows carry no cost fields at all; a row without a priced billing
   is unknown, not free. Everything money-related hangs off this one flag. */
/* Same normalisation as serve.py: the ledger writes one spec three ways
   (`E:\\...\\specs\\x\\tasks.md`, `e:/x/tasks.md`, `.kiro/specs/x/tasks.md`), so
   the filter must group by the directory name, not the raw path. */
function specName(spec) {
  if (!spec) return '';
  const parts = String(spec).trim().split(/[\\/]+/).filter((part) => part && part !== '.');
  if (!parts.length) return '';
  if (parts[parts.length - 1].indexOf('.') !== -1) parts.pop();
  return parts.length ? parts[parts.length - 1] : '';
}

function decorateRows(rows) {
  rows.forEach((row) => {
    const priced = (row.costReported || 0) > 0;
    row.isPriced = priced;
    row.specName = specName(row.spec);
    row.costGateRub = priced
      ? (row.costGateRoutineRub || 0) + (row.costGateDeepRub || 0)
      : null;
  });
}

/* A server started before the billing fields existed returns no summary.cost.
   The view then shows dashes and an empty state instead of throwing. */
const EMPTY_COST = {
  totalRub: null, workRub: null, gateRoutineRub: null, gateDeepRub: null,
  pricedTasks: 0, rows: 0, unpricedTasks: 0, tasksWithCostField: 0,
  coveragePct: null, deepSharePct: null, foreignRequests: null,
  unfilteredTasks: 0, unfilteredRequests: null,
  pricedMergedTasks: 0, perMergedRub: null,
};

const EMPTY_TOKENS = {
  in: null, out: null, cache: null, total: null,
  tasksWithTokens: 0, tasksWithTokensMerged: 0, coveragePct: null, perMerged: null,
};

function summaryCost(summary) {
  return (summary && summary.cost) || EMPTY_COST;
}

function summaryTokens(summary) {
  return (summary && summary.tokens) || EMPTY_TOKENS;
}




/* ------------------------------------------------------------------ */
/* freshness indicator (ledger vs Orca state) and build status         */
/* ------------------------------------------------------------------ */

/* The client is a generated bundle: say so when it is absent or older than
   its sources, and always with the command that fixes it. */
function renderBuildStatus(summary) {
  const banner = $('build-status');
  if (!banner) return;
  const build = summary && summary.build;
  if (build && build.status === 'ok') {
    banner.hidden = true;
    banner.textContent = '';
    return;
  }
  if (build && build.status === 'stale') {
    const changed = Array.isArray(build.changed) ? build.changed : [];
    banner.textContent = t('build.stale', { n: changed.length });
    banner.title = changed.join('\n');
    banner.hidden = false;
    return;
  }
  banner.textContent = t('build.missing');
  banner.title = (build && build.command) || 'npm run build';
  banner.hidden = false;
}

function renderFreshnessLine(summary) {
  const line = $('freshness-line');
  if (!summary || !summary.freshness) {
    line.hidden = true;
    return;
  }
  
  const fresh = summary.freshness;
  if (!fresh.stale) {
    line.hidden = true;
    return;
  }
  
  let text = '';
  let titleText = '';
  let severity = 'warn'; // 'warn' or 'quiet'
  
  if (fresh.status === 'unknown') {
    text = t('app.freshness.unknown');
    titleText = (fresh.warnings || []).join('; ');
    severity = 'warn';
  } else if (fresh.behind > 0) {
    text = t('app.freshness.behind', { 
      orcaTasks: fresh.orcaTasks, 
      ledgerRows: fresh.ledgerRows 
    });
    titleText = fresh.command || '';
    severity = 'warn';
  } else {
    text = t('app.freshness.stale', { 
      ledgerAt: shortDateTime(fresh.ledgerAt),
      orcaAt: shortDateTime(fresh.orcaAt)
    });
    titleText = fresh.command || '';
    severity = 'quiet';
  }
  
  line.textContent = text;
  line.title = titleText;
  line.className = 'freshness-line' + (severity === 'quiet' ? ' quiet' : '');
  
  if (fresh.command) {
    line.classList.add('clickable');
    line.dataset.copy = fresh.command;
    line.style.cursor = 'pointer';
  } else {
    line.classList.remove('clickable');
    delete line.dataset.copy;
    line.style.cursor = 'default';
  }
  
  line.hidden = false;
}

/* ------------------------------------------------------------------ */
/* sync line (summary.sync)                                           */
/* ------------------------------------------------------------------ */

/* How many stalled keys the red line can name before it counts the rest. The
   line is one row of chrome: three names keep it readable, the tooltip carries
   the whole list. */
const STALLED_SHOWN = 3;

/* A number the server did not send is not zero: `null` and a missing field both
   fall back to the caller's own arithmetic. Negative values clamp to 0 the way
   the server clamps its own lag, so a clock skew never prints "-30s ago". */
function finiteOr(value, fallback) {
  if (value === null || value === undefined) return fallback;
  const number = Number(value);
  if (!Number.isFinite(number)) return fallback;
  return number < 0 ? 0 : number;
}

/* Task keys as the line and the tooltip can print them: strings only, trimmed,
   blanks dropped. A non-array (`stalledKeys: "a/1"`) names no work at all, which
   keeps the caller on its honest fallback instead of printing a stray name. */
function stalledKeyList(keys) {
  return (Array.isArray(keys) ? keys : [])
    .filter((key) => typeof key === 'string')
    .map((key) => key.trim())
    .filter(Boolean);
}

/* `stalledKeys` as the text of the red line: the first three names, then the
   count of the rest, so a long queue never pushes the sentence off the row. */
function stalledKeysShort(keys) {
  const list = stalledKeyList(keys);
  if (!list.length) return DASH;
  const head = list.slice(0, STALLED_SHOWN).join(', ');
  const rest = list.length - STALLED_SHOWN;
  return rest > 0 ? `${head} +${rest}` : head;
}

/* The sync line as data, so the three states can be read from a fixture instead
   of through the DOM. Returns null when the line has nothing to say.
   
   `stale` names the work that stalled, not the silence: a live worker that keeps
   writing screenshots into its worktree moves the journal and still commits
   nothing. `{n}` is the stall in minutes and `{keys}` the stalled tasks; a
   server that sends no `stalledKeys` yet (older backend) falls back to the
   journal silence, which is the only thing it can honestly say. */
export function syncLineView(sync) {
  if (!sync) return null;

  const lag = finiteOr(sync.lagSeconds, null);
  const hasLag = lag !== null;
  const source = sync.source === 'files' ? t('sync.files') : 'db';
  const keys = stalledKeyList(sync.stalledKeys);

  const historyFromFiles = finiteOr(sync.historyFromFiles, 0);
  const titleParts = [];
  if (historyFromFiles > 0) titleParts.push(t('sync.history', { n: int(historyFromFiles) }));
  /* The line shortens a long list; the tooltip never does. */
  if (keys.length > STALLED_SHOWN) titleParts.push(keys.join(', '));
  const title = titleParts.join(' \u00b7 ');

  if (sync.state === 'stale') {
    /* The line names the work that stalled. Without `stalledKeys` (a backend
       that does not send them yet) there is no work to name, so the fallback is
       the journal silence — `{n}` from `lagSeconds`, `{keys}` a dash. */
    const hasKeys = keys.length > 0;
    const stallMinutes = finiteOr(sync.stallMinutes, null);
    const minutes = hasKeys && stallMinutes !== null
      ? Math.round(stallMinutes)
      : (hasLag ? Math.round(lag / 60) : null);
    /* Nothing to measure at all: the line has nothing to say. */
    if (minutes === null) return null;
    return {
      text: t('sync.stalled', { n: minutes, keys: hasKeys ? stalledKeysShort(keys) : DASH }),
      className: 'sync-line stale',
      title,
    };
  }

  if (!hasLag) return null;

  if (sync.state === 'idle') {
    return {
      text: t('sync.idle', { n: Math.max(1, Math.round(lag / 60)), source }),
      className: 'sync-line quiet',
      title,
    };
  }

  return {
    text: t('sync.line', { n: int(lag), source }),
    className: 'sync-line',
    title,
  };
}

function renderSyncLine(summary) {
  const line = $('sync-line');
  const view = syncLineView(summary && summary.sync);
  if (!view) {
    line.hidden = true;
    return;
  }
  line.textContent = view.text;
  line.className = view.className;
  line.title = view.title;
  line.hidden = false;
}

/* ------------------------------------------------------------------ */
/* render the overhead bucket (spend no task record owns)              */
/* ------------------------------------------------------------------ */

/* A chart host inside a hidden section measures zero width, so the renderer
   would fall back to a hard-coded width and bake it into the viewBox; CSS then
   stretches that narrow drawing into a wide card and everything inside it looks
   scaled down. `renderAll` runs over every view on every refresh, so the guard
   skips the draw instead: `setView` renders the view again once it is visible. */
function chartHostHidden(host) {
  if (!host || host.clientWidth > 0) return false;
  return !!(host.closest('[hidden]'));
}

function renderAll() {
  const data = state.data;
  $('generated').textContent = t('app.generated', { time: shortTime(data.generatedAt) });
  
  /* Freshness indicator next to generated-at date */
  renderFreshnessLine(data.summary);
  renderSyncLine(data.summary);
  renderBuildStatus(data.summary);
  
  const sources = data.sources || {};
  const hint = $('source-hint');
  hint.textContent = t('app.sources', {
    ledger: data.ledger.length,
    rules: data.rules.length,
    reviews: data.reviews.length,
    evals: sources.evalsPresent ? t('app.evalsPresent') : t('app.evalsMissing'),
  });
  hint.title = sources.ledger || '';

  if (data.warnings && data.warnings.length) {
    const head = data.warnings.slice(0, 4).join('\n');
    const more = data.warnings.length > 4 ? `\n${t('app.more', { n: data.warnings.length - 4 })}` : '';
    showBanner('warn-banner', t('app.warnBanner', { n: data.warnings.length, head, more }));
  } else {
    hideBanner('warn-banner');
  }

  /* One broken section reports itself and leaves the rest of the dashboard
     usable: a missing summary field must not cost the user the task table. */
  const failures = [];
  const guard = (name, fn) => {
    try {
      fn();
    } catch (error) {
      failures.push(`${name}: ${error.message}`);
    }
  };
  guard(t('tab.overview'), renderOverview);
  guard(t('tab.tasks'), renderTasks);
  guard(t('tab.money'), renderMoney);
  guard(t('tab.telemetry'), renderTelemetry);
  guard(t('tab.projects'), renderProjects);
  guard(t('tab.rules'), renderRules);
  guard(t('tab.evals'), renderEvals);
  guard(t('tab.review'), renderReview);

  if (failures.length) {
    const previous = data.warnings && data.warnings.length ? `${$('warn-banner').textContent}\n\n` : '';
    showBanner('warn-banner', previous + t('app.renderWarn', { list: failures.join('\n') }));
  }

  if (state.pendingTask) {
    const key = state.pendingTask;
    state.pendingTask = null;
    setView('tasks', false);
    if (data.ledger.some((row) => row.key === key)) openTask(key);
  } else if (state.selected) {
    /* A language or density change rebuilds the table; the open panel goes with it. */
    openTask(state.selected);
  }
}
actions.refresh = renderAll;


/* ------------------------------------------------------------------ */
/* overview                                                            */
/* ------------------------------------------------------------------ */


/* ------------------------------------------------------------------ */
/* the money headline: one total, its split and the Kiro estimate      */
/* ------------------------------------------------------------------ */

const PRICING_FILE_HINT = '%USERPROFILE%\\.config\\opencode\\state\\harness-credits-pricing.json';
const PRICING_INVALID_PREFIX = 'credits-pricing-invalid:';

/* `credits-pricing-invalid:<field>` becomes { field }; the field is null when
   the warning carries none, and the whole result is null without the warning. */
function pricingInvalidWarning(warnings) {
  const hit = (Array.isArray(warnings) ? warnings : [])
    .find((item) => typeof item === 'string' && item.startsWith(PRICING_INVALID_PREFIX));
  if (hit === undefined) return null;
  return { field: hit.slice(PRICING_INVALID_PREFIX.length).trim() || null };
}

function unpricedReasonLabel(reason) {
  const key = `money.reason.${reason}`;
  const dict = I18N[state.lang] || I18N.en;
  return dict[key] || I18N.en[key] || String(reason);
}

/* "no rate for the date: 12 row(s), no date: 1 row(s)" from valuation.unpriced. */
function unpricedReasonList(valuation) {
  const counts = new Map();
  (valuation.unpriced || []).forEach((item) => {
    const reason = item.unpricedReason || 'unknown';
    counts.set(reason, (counts.get(reason) || 0) + 1);
  });
  return Array.from(counts, ([reason, n]) => t('money.heroReason', { reason: unpricedReasonLabel(reason), n }));
}

/* The estimate as the headline shows it. Everything it needs comes in as an
   argument: the credits block and the top-level warnings.
   Returns { line, kind, details }: `kind` is 'estimate' or 'problem' (or null
   when there is nothing to say), `details` goes into the expandable part. */
function valuationView(credits, warnings, pricingPath) {
  const path = pricingPath || PRICING_FILE_HINT;
  const status = (credits && credits.valuationStatus) || 'missing';
  const valuation = credits && credits.valuation;
  const view = { line: null, kind: null, details: [] };

  if (status === 'invalid') {
    const problem = pricingInvalidWarning(warnings);
    view.kind = 'problem';
    view.line = problem && problem.field
      ? t('money.valuationInvalid', { path, field: problem.field })
      : t('money.valuationInvalidNoField', { path });
    return view;
  }
  if (status !== 'ok') {
    // A missing price file is an empty state, not a fault, but the line must still
    // name the file the owner has to create.
    view.kind = 'estimate';
    view.line = t('money.valuationMissing', { path });
    return view;
  }
  if (!valuation || !(valuation.credits > 0)) return view;

  view.kind = 'estimate';
  view.details.push(t('money.valuationScope'));
  const scope = t('money.valuationScopeShort');
  const reasons = unpricedReasonList(valuation);

  if (!Number.isFinite(valuation.estimatedRub)) {
    view.line = t('money.heroEstimateNone', {
      credits: num(valuation.credits, 1), rows: int(valuation.rows),
    }) + ` \u00b7 ${scope}` + (reasons.length ? ` \u00b7 ${reasons.join(', ')}` : '');
    return view;
  }

  view.line = t('money.heroEstimate', {
    value: money(valuation.estimatedRub),
    estimated: num(valuation.estimatedCredits, 0),
    credits: num(valuation.credits, 1),
    estRows: int(valuation.estimatedRows),
    rows: int(valuation.rows),
  }) + ` \u00b7 ${scope}`;
  // Rates are shown only when the server sent them; nothing is reconstructed.
  const tooltip = [];
  (valuation.rateRefs || []).forEach((ref) => {
    if (!ref || !Number.isFinite(ref.usdPerCredit) || !Number.isFinite(ref.rubPerUsd)
      || !ref.tierValidFrom || !ref.fxValidFrom) return;
    view.details.push(t('money.detailRate', {
      usd: String(ref.usdPerCredit),
      tierDate: ref.tierValidFrom,
      fx: String(ref.rubPerUsd),
      fxDate: ref.fxValidFrom,
      credits: num(ref.credits, 0),
      rub: money(ref.rub),
    }));
    tooltip.push(`${ref.rateRef} \u00b7 ${t('money.tipRate', {
      usd: String(ref.usdPerCredit), tierDate: ref.tierValidFrom,
      fx: String(ref.rubPerUsd), fxDate: ref.fxValidFrom,
    })}`);
  });
  if (tooltip.length) view.title = tooltip.join(' | ');
  if (valuation.unpricedCredits > 0) {
    view.details.push(t('money.detailUnpriced', {
      credits: num(valuation.unpricedCredits, 0), n: (valuation.unpriced || []).length,
    }) + (reasons.length ? ` \u00b7 ${reasons.join(', ')}` : ''));
  }
  return view;
}

/* Provider ids from `no-counter:<id>` warnings are named by providerName() below. */
/* A finite number or null: absence must never read as zero, so every money
   figure of the hero passes through here before it is printed. */
export function finiteRub(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/* The one line under the hero: what the providers' counters confirm, what is only
   an estimate, and who publishes no counter. A payload with no `confirmedRub` prints
   dashes, never numbers - absence must not read as zero. */
export function reconciliationLine(block) {
  if (!block || finiteRub(block.confirmedRub) === null) {
    return t('money.reconConfirmed', { value: DASH });
  }
  const estimate = finiteRub(block.estimatedRub) !== null
    ? `\u2248 ${money(block.estimatedRub)}`
    : t('money.reconNoData');
  const names = (block.warnings || [])
    .filter((code) => typeof code === 'string' && code.startsWith('no-counter:'))
    .map((code) => code.slice('no-counter:'.length))
    .map((id) => providerName(id));
  const parts = [
    t('money.reconConfirmed', { value: money(block.confirmedRub) }),
    t('money.reconEstimate', { value: estimate }),
  ];
  if (names.length) parts.push(t('money.reconNoCounter', { providers: names.join(', ') }));
  return parts.join(' \u00b7 ');
}

let heroDetailsOpen = false;
document.addEventListener('toggle', (event) => {
  const node = event.target;
  if (node && node.classList && node.classList.contains('kpi-detail')) heroDetailsOpen = node.open;
}, true);

/* One block for "how much was spent": the measured total (task bill plus spend
   no task record owns), its two parts and, apart and marked, the Kiro estimate.
   The big number is the confirmed part; the upper bound is a separate line. */
function totalSpentCard(summary, warnings) {
  const cost = summaryCost(summary);
  const overhead = summary.overhead || {};
  // One pipeline for every "task bill" number on the page: the ledger rollup.
  // The server's overhead.taskBillRub is dispatch-window money and differs by
  // construction, so it is not used here.
  const taskRub = Number.isFinite(cost.totalRub) ? cost.totalRub : null;
  const unlinkedRub = overhead.totalRub ?? null;
  const measuredTotal = (taskRub === null && unlinkedRub === null)
    ? null
    : (taskRub || 0) + (unlinkedRub || 0);
  
  const measured = overhead.sessions - overhead.coveredSessions;
  const sessions = measured > 0 ? `${overhead.pricedSessions}/${measured}` : DASH;
  const pricingPath = (state.data && state.data.sources && state.data.sources.pricing) || PRICING_FILE_HINT;
  const view = valuationView(summary.credits, warnings, pricingPath);
  
  // The hero is the confirmed part only (requirement 6.3): an estimate never
  // enters a sum with a measured figure, and the upper bound is its own line.
  const moneyBlock = summary.money || {};
  const confirmedRub = finiteRub(moneyBlock.confirmedRub);
  const upperBoundRub = finiteRub(moneyBlock.upperBoundRub);
  
  // The share is computed from the two numbers printed beside it, so the line
  // cannot contradict the hero it sits in.
  const sharePct = (measuredTotal && measuredTotal > 0 && unlinkedRub !== null)
    ? `${num((100 * unlinkedRub) / measuredTotal, 1)}%`
    : DASH;

  const missing = [];
  if (taskRub === null) missing.push(t('money.heroPartTasks'));
  if (unlinkedRub === null) missing.push(t('money.unlinked'));

  const lines = [
    ['', t('money.heroTasks', {
      label: t('money.heroPartTasks'), value: money(taskRub),
      priced: int(overhead.taskPricedRows), rows: int(overhead.taskRows),
    }) + ` \u2014 ${t('money.recordedVsSpend')}`],
    ['', t('money.heroOverhead', {
      label: t('money.unlinked'), value: money(unlinkedRub), sessions,
      share: sharePct,
    })],
  ];
  if (missing.length) lines.push(['is-missing', t('money.heroMissing', { parts: missing.join(', ') })]);
  if (upperBoundRub !== null) lines.push(['is-estimate', t('money.heroUpper', { value: money(upperBoundRub) })]);
  if (view.line) lines.push([view.kind === 'problem' ? 'is-problem' : 'is-estimate', view.line, view.title || null]);

  const details = (unlinkedRub === null ? [] : [t('money.overheadTitle')]).concat(view.details);

  const heroTitle = t('money.heroTitle');

  return `<div class="kpi kpi-hero" data-status="neutral">
    <div class="kpi-head">
      <span class="kpi-label" title="${esc(heroTitle)}">${esc(t('money.heroLabel'))}</span>
    </div>
    <div class="kpi-hero-body">
      <div class="kpi-value">${confirmedRub === null ? DASH : `${moneyCell(confirmedRub)}<small>${esc(t('unit.rub'))}</small>`}</div>
      <ul class="kpi-lines">${lines.map(([cls, text, tip]) => `<li${cls ? ` class="${cls}"` : ''}${tip ? ` title="${esc(tip)}"` : ''}>${esc(text)}</li>`).join('')}</ul>
    </div>
    <p class="kpi-recon" id="money-recon">${esc(reconciliationLine(summary.money))}</p>
    ${details.length ? `<details class="kpi-detail"${heroDetailsOpen ? ' open' : ''}>
      <summary>${esc(t('money.detailSummary'))}</summary>
      ${details.map((text) => `<p>${esc(text)}</p>`).join('')}
    </details>` : ''}
  </div>`;
}

function renderOverview() {
  const s = state.data.summary;
  const counts = s.counts;
  const work = s.workP90;
  const fix = s.fixShare;
  const violations = s.violations;
  const cost = summaryCost(s);

  const kinds = violations.byKind
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count);
  const violationSub = kinds.length
    ? kinds.map((entry) => `${esc(kindLabel(entry.kind))} <span class="mono">${entry.count}</span>`).join(' \u00b7 ')
    : t('viol.none');

  const cards = [
    kpiCard({
      label: t('overview.merged'),
      value: int(counts.merged),
      status: 'neutral',
      sub: t('overview.mergedSub', {
        rows: counts.rows, merged: counts.merged, active: counts.active, closed: counts.closed,
      }),
      title: t('overview.mergedTitle'),
    }),
    kpiCard({
      label: t('overview.workP90'),
      value: num(work.value, 1),
      unit: t('unit.min'),
      status: work.status,
      sub: t('overview.workSub', { limit: num(work.limit, 0), n: work.n, rows: counts.rows }),
      title: t('overview.workTitle'),
    }),
    kpiCard({
      label: t('overview.fixShare'),
      value: num(fix.value, 1),
      unit: '%',
      status: fix.status,
      sub: t('overview.fixSub', { withFix: fix.withFix, merged: fix.merged, limit: num(fix.limit, 0) }),
      title: t('overview.fixTitle'),
    }),
    kpiCard({
      label: t('overview.violations'),
      value: int(violations.total),
      status: violations.status,
      statusLabel: violations.total === 0 ? t('status.none') : statusWord(violations.status),
      sub: violationSub,
      title: t('overview.violTitle'),
    }),
  ];

  /* The one money headline goes first and spans the row; the per-merge average
     stays a small card because it is a rate, not a second total. */
  cards.unshift(totalSpentCard(s, state.data.warnings));
  cards.push(kpiCard({
    label: t('overview.perMerge'),
    value: moneyCell(cost.perMergedRub),
    unit: t('unit.rub'),
    status: 'neutral',
    sub: t('overview.perMergeSub', { n: cost.pricedMergedTasks }),
    title: t('overview.perMergeTitle'),
  }));

  $('kpis').innerHTML = cards.join('');

  const window = s.window || {};
  const period = $('kpi-period');
  if (period) {
    period.textContent = window.from && window.to
      ? t('overview.period', {
        range: dayRange(window.from, window.to), days: window.days, rows: window.rows,
      })
      : t('overview.periodEmpty');
  }

  /* Specs on disk line */
  const specsOnDisk = s.specsOnDisk || {};
  const specsLine = $('overview-specs-line');
  if (specsLine) {
    if (specsOnDisk.count > 0) {
      specsLine.hidden = false;
      const key = specsOnDisk.stale > 0 ? 'overview.specsOnDiskStale' : 'overview.specsOnDisk';
      const params = { count: specsOnDisk.count, undispatched: specsOnDisk.undispatched };
      if (specsOnDisk.stale > 0) params.stale = specsOnDisk.stale;
      const statusClass = specsOnDisk.stale > 0 ? 'warn' : '';
      specsLine.innerHTML = `<span class="${statusClass}">${esc(t(key, params))}</span> <a href="#projects">${esc(t('overview.specsLink'))}</a>`;
    } else {
      specsLine.hidden = true;
    }
  }

  const worst = [work.status, fix.status, violations.status].includes('red') ? 'red'
    : [work.status, fix.status, violations.status].includes('yellow') ? 'yellow' : 'green';

  /* The verdict names the limit it is talking about: a bare "limit exceeded"
     sends the reader hunting through the cards for the number. */
  const checks = [
    { status: work.status, text: t('verdict.listWork', { value: num(work.value, 1), limit: num(work.limit, 0) }) },
    { status: fix.status, text: t('verdict.listFix', { value: num(fix.value, 1), limit: num(fix.limit, 0) }) },
    { status: violations.status, text: t('verdict.listViol', { value: int(violations.total) }) },
  ];
  const flagged = checks.filter((check) => check.status !== 'green');
  const detail = flagged.length
    ? flagged.map((check) => check.text).join(' \u00b7 ')
    : t('verdict.allOk');

  $('verdict-line').innerHTML = chip(worst, t(`verdict.${worst}`));
  $('verdict-detail').textContent = detail;
  $('verdict-limits').textContent = t('verdict.limitsNote', {
    work: num(work.limit, 0), fix: num(fix.limit, 0),
  });
  $('verdict-limits').title = t('verdict.limitsSource', {
    work: num(work.limit, 0), fix: num(fix.limit, 0),
  });
  $('chip-legend').innerHTML = ['red', 'yellow', 'green'].map((status) =>
    `<span class="legend-item"><i class="swatch swatch-${status}"></i>${esc(t(`legend.${status}`))}</span>`).join('');

  renderEfficiency();
  renderSpendChart(s);
  renderProviderLine(s);
  renderHeatmap(s);

  renderChart();
  renderViolationChart();
}

/* ------------------------------------------------------------------ */
/* the providers' own bills, under the spend chart                     */
/* ------------------------------------------------------------------ */

/* The lines under "Траты по дням" that stop the board from pretending the
   priced rows are the whole bill: one short line per provider - what it charged
   for today next to what the board could attribute to work - and the total
   under them. The gap keeps its sign: a day the board over-estimated prints a
   negative value instead of a clamped zero.

   `spend.providers` is the list the backend builds, one entry per provider
   account it can read. `spend.provider` is the single PlusVibe line that came
   before it and is still rendered when the list is absent, so a stale server
   never blanks the caption.

   The three totals are read from the payload, never summed from the entries:
   the server totals what it could see for the day, which is not always the sum
   of the numbers it prints per provider, and a client-side total would then
   contradict the line above it. */
const PROVIDER_DAY_KEYS = 10; // "YYYY-MM-DD" of an ISO stamp, no date parsing
const RUB_SYMBOL = '\u20bd';
const USD_SYMBOL = '$';

/* Provider ids are display names, not translated: they are the vocabulary the
   invoice and the ledger use, and a name that followed the language switch
   would stop matching them. An id the map does not know prints as it came. */
const PROVIDER_NAMES = { plusvibe: 'PlusVibe', deepseek: 'DeepSeek', lmstudio: 'LM Studio' };

function utcDayKey(now) {
  if (now instanceof Date) return now.toISOString().slice(0, PROVIDER_DAY_KEYS);
  return String(now || new Date().toISOString()).slice(0, PROVIDER_DAY_KEYS);
}

/* One way to read a figure out of the payload: a number is a number, a string
   that parses is a number, and anything else - `null`, `""`, a word - is
   unknown, never 0. */
function figure(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

/* A ruble figure with its sign, or the words that say it was not measured:
   `null` must never print as `0 ₽`. The symbol travels inside the value rather
   than in the sentence, so a missing figure leaves no stray sign behind it. */
function rubles(value) {
  const number = figure(value);
  return number === null ? t('spend.notMeasured') : `${moneyCell(number)} ${RUB_SYMBOL}`;
}

function providerName(id) {
  const key = String(id === null || id === undefined ? '' : id).trim();
  if (!key) return DASH;
  return PROVIDER_NAMES[key.toLowerCase()] || key;
}

/* A balance is printed in the currency the account is kept in, and in the other
   one only when the first is missing: a ruble float is not a dollar balance. */
function balanceText(entry) {
  const currency = String((entry && entry.currency) || '').trim().toUpperCase();
  const rub = figure(entry && entry.balanceRub);
  const usd = figure(entry && entry.balanceUsd);
  const order = currency === 'USD'
    ? [[usd, USD_SYMBOL], [rub, RUB_SYMBOL]]
    : [[rub, RUB_SYMBOL], [usd, USD_SYMBOL]];
  for (const [value, symbol] of order) {
    if (value !== null) return `${num(value, 2)} ${symbol}`;
  }
  return t('spend.notMeasured');
}

/* Providers whose own API publishes no per-day figure: their line names the
   measured part and the balance instead of a total they never sent. A provider
   missing from this set that merely failed to send a figure today keeps the
   three-part line with "не измерено" in it - a line that claimed it publishes
   nothing would be a false statement about a provider that does. */
const NO_DAILY_FIGURE = ['deepseek'];

/* A provider that publishes its daily figure gets the three-part line; one that
   does not (DeepSeek) says so and shows the measured part and its balance
   instead of a total it never sent. */
function providerEntryLine(entry) {
  const id = String((entry && entry.id) || '').trim().toLowerCase();
  const name = providerName(entry && entry.id);
  const measured = rubles(entry && entry.measuredTodayRub);
  if (figure(entry && entry.providerTodayRub) === null && NO_DAILY_FIGURE.includes(id)) {
    return t('spend.provNoFigure', { name, measured, balance: balanceText(entry) });
  }
  return t('spend.prov', {
    name,
    total: rubles(entry && entry.providerTodayRub),
    measured,
    gap: rubles(entry && entry.gapRub),
  });
}

/* The total's provider figure covers only the providers that published one,
   while the attributed sum covers all of them - so the attributed figure can
   exceed it, and a reader who is not told why reads that as a broken total.
   The count of providers without a figure is what explains the gap; when every
   provider has one there is nothing to explain and the line keeps its plain
   form. */
function providerTotalLine(spend, list) {
  const missing = Array.isArray(list)
    ? list.filter((entry) => figure(entry && entry.providerTodayRub) === null).length
    : 0;
  const total = rubles(spend.totalProviderTodayRub);
  return t('spend.total', {
    total: missing
      ? `${total} ${t('spend.totalNoFigure', { n: missing })}`
      : total,
    measured: rubles(spend.totalMeasuredTodayRub),
    gap: rubles(spend.totalGapRub),
  });
}

/* `now` is the snapshot clock (`summary.generatedAt`), not the browser's: the
   server decided today from its own UTC clock, and a page must not disagree
   with the payload it was handed about what "today" means.

   Kept for a payload without `spend.providers`: it renders the figures through
   the same `rubles` rule as the list, so an unmeasured side reads "не измерено"
   here too instead of a bare dash. */
export function providerLineView(spend, now) {
  const today = utcDayKey(now);
  const provider = spend && spend.provider;
  /* Same coercion as `moneyCell`: the server sends a number, but a string total
     is a number too, and the file has one way to read a figure. */
  const raw = provider ? provider.spendTodayRub : null;
  const total = raw === null || raw === undefined || raw === '' ? NaN : Number(raw);
  const stamped = provider && String(provider.at || '').slice(0, PROVIDER_DAY_KEYS);
  const view = { text: t('spend.providerUnknown'), title: t('spend.providerWhy') };
  if (!Number.isFinite(total) || stamped !== today) return view;
  view.text = t('spend.provider', {
    total: rubles(total),
    measured: rubles(spend.measuredTodayRub),
    gap: rubles(spend.unattributedTodayRub),
  });
  return view;
}

/* The sessions OpenCode stored without a `cost`, priced by the rate the server
   blended from the priced dispatches of the same model. It is an estimate by
   construction - one priced row cannot separate input, output and cache tokens -
   so it keeps its own line and never enters a measured total.

   The `≈` lives in the sentence, not in the figure: a reader must not be able
   to lift the number out of the line and take it for a measured one.

   A block that prices nothing - absent, `null`, or a real 0 - renders no line at
   all. `0 ₽` would claim the unpriced work is worth nothing, and an empty line
   is noise; the session count is required for the same reason, because the
   sentence states how many sessions the figure covers and inventing that number
   is exactly what this block exists to avoid. */
function estimateView(spend) {
  const rub = figure(spend && spend.estimatedRub);
  const models = Array.isArray(spend && spend.estimatedByModel)
    ? spend.estimatedByModel.filter((entry) => entry && typeof entry === 'object')
    : [];
  const stated = figure(spend && spend.estimatedSessions);
  /* A payload without the count still carries it per model, and those are the
     same sessions cut by model rather than a second measurement. */
  const sessions = stated === null
    ? models.reduce((sum, entry) => sum + (figure(entry.sessions) || 0), 0)
    : stated;
  if (rub === null || rub <= 0 || sessions < 1) return null;
  const tooltip = models.map((entry) => t('spend.estimateModel', {
    model: String(entry.model === null || entry.model === undefined ? '' : entry.model).trim() || DASH,
    rub: moneyCell(figure(entry.rub)),
    tokens: exactNum(figure(entry.tokens)),
    sessions: int(figure(entry.sessions)),
  }));
  /* The sentence that keeps the block out of every measured total, so a reader
     hovering the breakdown cannot mistake the sum for the day's bill. */
  tooltip.push(t('spend.estimateWhy'));
  return {
    line: t('spend.estimate', { rub: moneyCell(rub), n: int(sessions) }),
    tooltip,
  };
}

/* The whole caption block: one line per provider in the list's order, then the
   total under them, then the estimate when the server priced unpriced sessions.
   Three payload shapes are honest and all are read:
   - no list at all (a server older than this block) keeps the single line it
     can fill, so a stale server never blanks the caption;
   - an empty list is the server saying it has no provider for today (an account
     line from another day), which is the same empty state the single line had;
   - a list renders its entries and always a total: a total the payload did not
     carry prints "не измерено" per its own figures instead of disappearing,
     because a missing line reads as "no providers" and that would be a lie. */
export function providerBlockView(spend, now) {
  const view = { lines: [], title: t('spend.providerWhy') };
  if (!spend) return view;
  const list = Array.isArray(spend.providers)
    ? spend.providers.filter((entry) => entry && typeof entry === 'object')
    : null;
  if (!list) {
    view.lines = [providerLineView(spend, now).text];
  } else if (!list.length) {
    view.lines = [t('spend.providerUnknown')];
  } else {
    view.lines = list.map(providerEntryLine);
    view.lines.push(providerTotalLine(spend, list));
  }
  /* The caption is one <p> with one title, so the estimate's breakdown joins the
     provider explanation instead of needing a second element: a native tooltip
     breaks on the newline, and the provider lines stay explained. */
  const estimate = estimateView(spend);
  if (estimate) {
    view.lines.push(estimate.line);
    view.title = [view.title].concat(estimate.tooltip).join('\n');
  }
  return view;
}

function renderProviderLine(summary) {
  const line = $('spend-provider');
  if (!line) return;
  const clock = (state.data && state.data.generatedAt) || new Date();
  const view = providerBlockView(summary && summary.spend, clock);
  /* One <p>, one line per entry, the total last: a block-level child would need
     its own container, and the caption already is one. */
  line.innerHTML = view.lines.map(esc).join('<br>');
  line.title = view.title;
  line.hidden = !view.lines.length;
}

/* ------------------------------------------------------------------ */
/* SVG charts                                                          */
/* ------------------------------------------------------------------ */




/* The summary always carries the full 12-week window. The chart trims leading
   and trailing empty buckets so a young ledger does not render as one bar in a
   field of nothing; the caption states how many buckets are shown. */

function renderChart() {
  if (!state.data) return;
  const host = $('chart-tasks');
  if (chartHostHidden(host)) return;
  host.innerHTML = '';
  const summary = state.data.summary;
  const allBuckets = state.grain === 'week' ? summary.weeks : summary.days;
  const windowed = visibleBuckets(allBuckets);
  const buckets = windowed.buckets;
  const grainLabel = state.grain === 'week' ? t('chart.weekly') : t('chart.daily');

  const W = hostWidth(host, 900);
  const M = { l: 34, r: 8, t: 10, b: 26 };
  const H = 216;
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const max = Math.max(1, ...buckets.map((b) => Math.max(b.merged, b.fix)));
  const step = niceStep(max);
  const yMax = step * Math.ceil(max / step);
  const y = (value) => M.t + ih - (value / yMax) * ih;

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img',
    'aria-label': t('chart.aria', { grain: grainLabel }),
  });

  for (let value = 0; value <= yMax + 1e-9; value += step) {
    const yy = y(value);
    svg.appendChild(svgEl('line', {
      class: value === 0 ? 'axis-line' : 'grid-line',
      x1: M.l, x2: W - M.r, y1: yy, y2: yy,
    }));
    svg.appendChild(svgEl('text', { x: M.l - 6, y: yy + 3.5, 'text-anchor': 'end' }, String(Math.round(value))));
  }

  const groupWidth = iw / buckets.length;
  const barWidth = Math.max(3, Math.min(16, groupWidth * 0.3));
  const gap = 1.5;

  buckets.forEach((bucket, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const mergedX = center - barWidth - gap / 2;
    const fixX = center + gap / 2;

    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(bucket.key, String(bucket.merged), t('chart.rowsSub', { n: bucket.total }), [
        [t('chart.mergedLegend'), String(bucket.merged)],
        [t('chart.fixLegend'), String(bucket.fix)],
      ]));

    if (bucket.merged === 0 && bucket.fix === 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-empty', x: center - barWidth - gap / 2, y: M.t + ih - 1.5,
        width: barWidth * 2 + gap, height: 1.5, rx: 1,
      }));
    }
    const mergedHeight = Math.max(bucket.merged > 0 ? 1.5 : 0, (bucket.merged / yMax) * ih);
    if (mergedHeight > 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-merged', x: mergedX, y: y(bucket.merged),
        width: barWidth, height: mergedHeight, rx: 2,
      }));
    }
    const fixHeight = Math.max(bucket.fix > 0 ? 1.5 : 0, (bucket.fix / yMax) * ih);
    if (fixHeight > 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-fix', x: fixX, y: y(bucket.fix),
        width: barWidth, height: fixHeight, rx: 2,
      }));
    }
    svg.appendChild(svgEl('text', {
      x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, bucket.key));
  });

  host.appendChild(svg);

  $('chart-legend').innerHTML =
    `<span><i class="swatch swatch-merged"></i>${esc(t('chart.legendMerged'))}</span>` +
    `<span><i class="swatch swatch-fix"></i>${esc(t('chart.legendFix'))}</span>`;

  const withData = buckets.filter((bucket) => bucket.total > 0);
  const mergedSum = buckets.reduce((acc, bucket) => acc + bucket.merged, 0);
  const fixSum = buckets.reduce((acc, bucket) => acc + bucket.fix, 0);
  const span = withData.length
    ? `${withData[0].start} \u2192 ${withData[withData.length - 1].end || withData[withData.length - 1].start}`
    : t('chart.noDated');
  const windowNote = windowed.trimmed
    ? t('chart.trimmed', { shown: buckets.length, total: allBuckets.length })
    : t('chart.buckets', { n: buckets.length });
  $('chart-caption').innerHTML = esc(t('chart.caption', {
    grain: grainLabel,
    window: windowNote,
    span,
    merged: mergedSum,
    fix: fixSum,
  }));
}

function renderViolationChart() {
  if (!state.data) return;
  const host = $('chart-violations');
  if (chartHostHidden(host)) return;
  host.innerHTML = '';
  const violations = state.data.summary.violations;

  const entries = [...violations.byKind].sort((a, b) => {
    if (a.computable !== b.computable) return a.computable ? -1 : 1;
    if (a.registered !== b.registered) return a.registered ? -1 : 1;
    return b.count - a.count;
  });

  $('viol-total').textContent = t('viol.total', { n: violations.total });

  const W = hostWidth(host, 460);
  const rowHeight = 27;
  const M = { l: Math.min(196, Math.max(120, W * 0.42)), r: 46, t: 4, b: 4 };
  const H = M.t + M.b + Math.max(1, entries.length) * rowHeight;
  const barSpace = Math.max(40, W - M.l - M.r);
  const max = Math.max(1, ...entries.map((entry) => entry.count));

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': t('viol.aria'),
  });

  if (!entries.length) {
    svg.appendChild(svgEl('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }, t('viol.noRegistry')));
    host.appendChild(svg);
    return;
  }

  entries.forEach((entry, index) => {
    const rowY = M.t + index * rowHeight;
    const barY = rowY + 7;
    const barH = 12;
    const width = entry.computable ? Math.max(entry.count > 0 ? 2 : 0, (entry.count / max) * barSpace) : 0;

    const label = kindLabel(entry.kind);
    svg.appendChild(svgEl('text', {
      x: 2, y: rowY + 16, class: 'label',
    }, label.length > 32 ? label.slice(0, 31) + '\u2026' : label));

    if (!entry.computable) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
        fill: 'none', stroke: '#2b3a49', 'stroke-dasharray': '3 3',
      }));
      svg.appendChild(svgEl('text', {
        x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value dim',
      }, t('viol.nA')));
      return;
    }

    svg.appendChild(svgEl('rect', {
      class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
    }));

    chartBand(svg, { x: M.l, y: rowY, width: barSpace, height: rowHeight },
      tipCard(kindLabel(entry.kind), String(entry.count), null, [
        [t('viol.colRule'), entry.ruleIds.length ? entry.ruleIds.join(', ') : t('viol.ownerNone')],
      ]));

    svg.appendChild(svgEl('rect', {
      x: M.l,
      y: barY,
      width,
      height: barH,
      rx: 2,
      class: 'bar-viol' + (entry.registered ? '' : ' unregistered'),
    }));

    svg.appendChild(svgEl('text', {
      x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value',
    }, String(entry.count)));
  });

  host.appendChild(svg);
}

const MIN_COST_SAMPLE = 8;

/* ------------------------------------------------------------------ */
/* money: spend chart, efficiency block, Money view                    */
/* ------------------------------------------------------------------ */

/* Bars are rubles spent per bucket (work + gates stacked); the line is what a
   single merged task cost in that bucket. Money only ever comes from rows whose
   billing was priced, so the coverage travels with every caption. */
function renderCostChart(opts) {
  const host = $(opts.host);
  if (!host) return false;
  if (chartHostHidden(host)) return false;
  host.innerHTML = '';
  const all = state.costGrain === 'week' ? state.data.summary.weeks : state.data.summary.days;
  const windowed = visibleBuckets(all);
  const buckets = windowed.buckets;
  const grainLabel = state.costGrain === 'week' ? t('chart.weekly') : t('chart.daily');
  const legend = $(opts.legend);
  const caption = $(opts.caption);

  // Build overhead per bucket from perDay
  const overhead = state.data.summary.overhead;
  const overheadPerBucket = {};
  if (overhead && overhead.perDay && overhead.perDay.length > 0) {
    buckets.forEach((bucket) => {
      const bucketStart = bucket.start;
      const bucketEnd = bucket.end || bucket.start;
      const daysInBucket = overhead.perDay.filter((day) => {
        return day.at >= bucketStart && day.at <= bucketEnd;
      });
      const overheadSum = daysInBucket.reduce((sum, day) => {
        const sessionRub = day.sessionRub || 0;
        const residualRub = day.residualRub || 0;
        return sum + sessionRub + residualRub;
      }, 0);
      overheadPerBucket[bucket.key] = overheadSum;
    });
  }

  const hasAnyOverhead = Object.values(overheadPerBucket).some((val) => val > 0);
  const pricedBuckets = buckets.filter((bucket) => (bucket.cost || 0) > 0 || (overheadPerBucket[bucket.key] || 0) > 0);
  if (!pricedBuckets.length) {
    host.innerHTML = `<p class="chart-empty">${esc(t('eff.noCost'))}</p>`;
    if (legend) legend.innerHTML = '';
    if (caption) caption.textContent = '';
    return false;
  }

  const W = hostWidth(host, 720);
  const H = opts.height || 210;
  const M = { l: 48, r: 54, t: 10, b: 26 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;

  const maxCost = Math.max(...pricedBuckets.map((bucket) => 
    (bucket.cost || 0) + (overheadPerBucket[bucket.key] || 0)));
  const costStep = niceStep(maxCost, 1);
  const costMax = costStep * Math.max(1, Math.ceil(maxCost / costStep));

  const perMerge = pricedBuckets.map((bucket) => (
    bucket.pricedMerged > 0 ? bucket.cost / bucket.pricedMerged : null));
  const perValues = perMerge.filter((value) => value !== null);
  const maxPer = perValues.length ? Math.max(...perValues) : 0;
  const perStep = niceStep(Math.max(maxPer, 0.0001), 0.01);
  const perMax = perStep * Math.max(1, Math.ceil(maxPer / perStep));

  const yCost = (value) => M.t + ih - (value / costMax) * ih;
  const yPer = (value) => M.t + ih - (value / perMax) * ih;

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img',
    'aria-label': t('eff.aria', { grain: grainLabel }),
  });

  for (let value = 0; value <= costMax + 1e-9; value += costStep) {
    const yy = yCost(value);
    svg.appendChild(svgEl('line', {
      class: value === 0 ? 'axis-line' : 'grid-line',
      x1: M.l, x2: W - M.r, y1: yy, y2: yy,
    }));
    svg.appendChild(svgEl('text', { x: M.l - 6, y: yy + 3.5, 'text-anchor': 'end' }, String(Math.round(value))));
  }

  const groupWidth = iw / pricedBuckets.length;
  const barWidth = Math.max(4, Math.min(26, groupWidth * 0.45));
  const baseY = M.t + ih;

  pricedBuckets.forEach((bucket, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const work = bucket.costWork || 0;
    const gate = bucket.costGate || 0;
    const overheadCost = overheadPerBucket[bucket.key] || 0;

    const tipRows = [
      [t('eff.legendWork'), `${moneyCell(work)} ${t('unit.rub')}`],
      [t('eff.legendGate'), `${moneyCell(gate)} ${t('unit.rub')}`],
    ];
    
    if (overheadCost > 0) {
      tipRows.push([t('money.overheadLegend'), `${moneyCell(overheadCost)} ${t('unit.rub')}`]);
    }
    
    tipRows.push([t('money.colPerMergeShort'), bucket.pricedMerged ? `${moneyCell((bucket.cost || 0) / bucket.pricedMerged)} ${t('unit.rub')}` : DASH]);

    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(bucket.key,
        bucket.priced ? `${moneyCell(bucket.cost || 0)} ${t('unit.rub')}` : DASH,
        t('chart.pricedSub', { priced: bucket.priced || 0, rows: bucket.total || 0 }), tipRows));

    if (work > 0) {
      const height = Math.max(1, (work / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-merged', x: center - barWidth / 2, y: baseY - height,
        width: barWidth, height, rx: 2,
      }));
    }
    if (gate > 0) {
      const height = Math.max(1, (gate / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-fix', x: center - barWidth / 2, y: baseY - (work / costMax) * ih - height,
        width: barWidth, height, rx: 2,
      }));
    }
    if (overheadCost > 0) {
      const stackedSoFar = (work + gate) / costMax * ih;
      const height = Math.max(1, (overheadCost / costMax) * ih);
      svg.appendChild(svgEl('rect', {
        class: 'bar-overhead', x: center - barWidth / 2, y: baseY - stackedSoFar - height,
        width: barWidth, height, rx: 2,
      }));
    }

    svg.appendChild(svgEl('text', {
      x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, bucket.key));
  });

  const points = pricedBuckets
    .map((bucket, index) => ({ x: M.l + index * groupWidth + groupWidth / 2, value: perMerge[index] }))
    .filter((point) => point.value !== null);
  /* A single priced bucket is a number, not a trend: no line, no right axis. */
  const showLine = points.length > 1;

  if (showLine) {
    for (let value = 0; value <= perMax + 1e-9; value += perStep) {
      const yy = yPer(value);
      const label = value >= 10 ? String(Math.round(value)) : value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
      svg.appendChild(svgEl('text', {
        x: W - M.r + 6, y: yy + 3.5, 'text-anchor': 'start', class: 'value dim',
      }, label));
    }
    svg.appendChild(svgEl('polyline', {
      class: 'cost-line',
      points: points.map((point) => `${point.x},${yPer(point.value)}`).join(' '),
    }));
    points.forEach((point, index) => {
      const bucket = pricedBuckets.filter((item, i) => perMerge[i] !== null)[index];
      const dot = svgEl('circle', { class: 'cost-dot', cx: point.x, cy: yPer(point.value), r: 2.6 });
      dot.appendChild(svgEl('title', {}, `${bucket.key}: ${num(point.value, 2)} ${t('unit.rub')} \u00b7 ${bucket.pricedMerged}/${bucket.merged}`));
      svg.appendChild(dot);
    });
  }

  host.appendChild(svg);

  if (legend) {
    legend.innerHTML =
      `<span><i class="swatch swatch-merged"></i>${esc(t('eff.legendWork'))}</span>` +
      `<span><i class="swatch swatch-fix"></i>${esc(t('eff.legendGate'))}</span>` +
      (hasAnyOverhead ? `<span><i class="swatch swatch-overhead"></i>${esc(t('money.overheadLegend'))}</span>` : '') +
      (showLine ? `<span><i class="swatch swatch-line"></i>${esc(t('eff.legendLine'))}</span>` : '');
  }

  const cost = summaryCost(state.data.summary);
  const coverage = t('eff.coverageNote', { priced: cost.pricedTasks, rows: cost.tasksWithCostField });
  const thin = cost.pricedTasks < MIN_COST_SAMPLE || pricedBuckets.length < 2
    ? ` \u00b7 ${t('eff.thin', { tasks: cost.pricedTasks, buckets: pricedBuckets.length })}`
    : '';
  if (caption) {
    const base = t(showLine ? 'eff.caption' : 'eff.captionBars', { grain: grainLabel, coverage });
    caption.innerHTML = esc(base) + esc(thin);
  }
  return true;
}

/* Efficiency as a percentage per day. The index is server-side (see
   bucket_efficiency): 100% minus the average of three frictions — rework share,
   share of tasks over the 30 min box, share with a continuation after a gate —
   each saturating at half the bucket. Money and tokens are partial-coverage
   data, so they ride in the tooltip and the day card instead of moving the
   score. The median is the reference: above it the day was better than typical. */

function efficiencyDays() {
  /* Use spend.days as the date axis source: both charts share the same dates */
  const spendDays = (state.data.summary.spend && state.data.summary.spend.days) || [];
  const summaryDays = state.data.summary.days || [];

  if (!spendDays.length) {
    /* Fallback to old behavior if spend data is not available */
    return summaryDays.filter((bucket) => bucket.eff !== null && bucket.eff !== undefined);
  }

  /* Map spend days to efficiency days, keeping nulls for gaps */
  const effMap = new Map();
  summaryDays.forEach((bucket) => {
    if (bucket.eff !== null && bucket.eff !== undefined) {
      effMap.set(bucket.start, bucket);
    }
  });

  return spendDays.map((spendDay) => {
    const effDay = effMap.get(spendDay.date);
    return effDay || { start: spendDay.date, eff: null };
  });
}

/* The trend's own reading: summary.efficiency.trend, the server's break at the
   switch from v1 to v2. The client draws what the server split; it never joins
   two segments, and never computes a difference across the break (5.6.1 rule 4:
   two rubrics are not a trend). A payload without a trend block keeps the old
   one-rubric series and the v1 badge, so an older server still renders. */
function efficiencyTrend() {
  const block = state.data.summary && state.data.summary.efficiency;
  const trend = block && block.trend;
  if (!trend) {
    const days = efficiencyDays();
    return {
      version: (block && block.version) || 'v1',
      days,
      segments: [{ version: (block && block.version) || 'v1', points: days }],
      break: null,
      boundary: null,
    };
  }
  const byDate = new Map();
  efficiencyDays().forEach((day) => {
    if (day.eff !== null && day.eff !== undefined) byDate.set(day.start, day);
  });
  const segments = (trend.segments || []).map((segment) => ({
    version: segment[0] ? segment[0].version : '?',
    points: segment.map((point) => {
      const day = byDate.get(point.date) || { start: point.date };
      return { ...day, start: point.date, eff: point.value, version: point.version };
    }),
  }));
  const latest = segments.length ? segments[segments.length - 1].version : null;
  return {
    version: latest || (block && block.version) || 'v1',
    days: efficiencyDays(),
    segments,
    break: trend.break || null,
    boundary: trend.boundary || null,
    headline: trend.headline || null,
  };
}

function renderEfficiencyTrend() {
  const host = $('chart-cost');
  if (chartHostHidden(host)) return;
  const legend = $('cost-legend');
  const scale = $('eff-scale');
  host.innerHTML = '';
  host.classList.remove('ready');

  const reading = efficiencyTrend();
  const allDays = reading.days;
  const points = reading.segments.reduce((acc, segment) => acc.concat(segment.points), []);
  const days = points.filter((d) => d.eff !== null && d.eff !== undefined);
  const crossed = Boolean(reading.break);

  if (days.length < 2) {
    host.innerHTML = `<p class="chart-empty">${esc(t('eff.notEnough'))}</p>`;
    if (legend) legend.innerHTML = '';
    if (scale) scale.textContent = '';
    return;
  }

  const median = medianOf(days.map((bucket) => bucket.eff));
  $('eff-median').textContent = t('eff.medianShort', { value: num(median, 0) });

  const W = Math.max(320, host.clientWidth || 640);
  const H = 210;
  const M = { l: 42, r: 46, t: 14, b: 24 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;

  /* Band of 45-75 on a 0-100 axis is a straight line; the window is padded and
     rounded so the shape reads, while labels keep real percentages. */
  const values = days.map((bucket) => bucket.eff);
  let lo = Math.max(0, Math.floor((Math.min(...values) - 8) / 10) * 10);
  let hi = Math.min(100, Math.ceil((Math.max(...values) + 8) / 10) * 10);
  if (hi - lo < 30) {
    const centre = (hi + lo) / 2;
    lo = Math.max(0, Math.round((centre - 15) / 5) * 5);
    hi = Math.min(100, lo + 30);
  }
  const y = (percent) => M.t + ih - ((percent - lo) / (hi - lo)) * ih;
  const zeroY = y(median);

  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: 'svg',
    role: 'img', 'aria-label': t('eff.aria'),
  });

  const defs = svgEl('defs');
  const clipPos = svgEl('clipPath', { id: `eff-pos-${Math.random().toString(36).slice(2, 8)}` });
  clipPos.appendChild(svgEl('rect', { x: M.l, y: M.t, width: iw, height: Math.max(0, zeroY - M.t) }));
  const clipNeg = svgEl('clipPath', { id: `eff-neg-${Math.random().toString(36).slice(2, 8)}` });
  clipNeg.appendChild(svgEl('rect', {
    x: M.l, y: zeroY, width: iw, height: Math.max(0, M.t + ih - zeroY),
  }));
  defs.appendChild(clipPos);
  defs.appendChild(clipNeg);
  svg.appendChild(defs);

  const ticks = svgEl('g', { class: 'ticks series-in' });
  const tickStep = Math.max(5, Math.round((hi - lo) / 4 / 5) * 5);
  for (let tick = lo; tick <= hi + 1e-9; tick += tickStep) {
    const yy = y(tick);
    ticks.appendChild(svgEl('line', { class: 'grid-line', x1: M.l, x2: W - M.r, y1: yy, y2: yy }));
    ticks.appendChild(svgEl('text', {
      x: M.l - 8, y: yy, 'text-anchor': 'end', 'dominant-baseline': 'central', class: 'label',
    }, `${Math.round(tick)}%`));
  }
  svg.appendChild(ticks);

  /* Use allDays for spacing to match spend chart */
  const step = iw / Math.max(1, allDays.length - 1);

  /* Build segments: break on a null day, and **also** where the rubric changed.
     The server already split the series by version; a client that joined the
     pieces would draw the v1 → v2 jump as if the harness had moved. */
  const indexOf = new Map(allDays.map((day, index) => [day.start, index]));
  const segments = [];
  reading.segments.forEach((piece) => {
    let currentSegment = [];
    piece.points.forEach((dayData) => {
      const index = indexOf.has(dayData.start) ? indexOf.get(dayData.start) : -1;
      if (index >= 0 && dayData.eff !== null && dayData.eff !== undefined) {
        currentSegment.push({
          bucket: dayData,
          version: piece.version,
          x: M.l + index * step,
          y: y(dayData.eff),
          index,
        });
      } else if (currentSegment.length > 0) {
        segments.push(currentSegment);
        currentSegment = [];
      }
    });
    if (currentSegment.length > 0) {
      segments.push(currentSegment);
      currentSegment = [];
    }
  });

  const series = svgEl('g', { class: 'series series-in' });
  
  /* Draw each segment separately */
  segments.forEach((segment) => {
    if (segment.length > 1) {
      const base = segment.map((point) => `${point.x},${point.y}`).join('L');
      const areaPath = `M${segment[0].x},${zeroY}L${base}L${segment[segment.length - 1].x},${zeroY}Z`;
      const areaPos = svgEl('path', { class: 'eff-area pos', d: areaPath });
      areaPos.setAttribute('clip-path', `url(#${clipPos.getAttribute('id')})`);
      const areaNeg = svgEl('path', { class: 'eff-area neg', d: areaPath });
      areaNeg.setAttribute('clip-path', `url(#${clipNeg.getAttribute('id')})`);
      series.appendChild(areaPos);
      series.appendChild(areaNeg);
      
      series.appendChild(svgEl('polyline', {
        class: 'eff-line',
        points: segment.map((point) => `${point.x},${point.y}`).join(' '),
      }));
    }
  });

  svg.appendChild(svgEl('line', {
    class: 'eff-zero', x1: M.l, x2: W - M.r, y1: zeroY, y2: zeroY,
  }));

  svg.appendChild(series);

  /* The break: a vertical seam at the switch date, the label beside it, and the
     v1/v2 word under each side's x-axis. Drawn only when the window crosses the
     boundary - a break never crossed is not announced. */
  if (crossed && reading.boundary && indexOf.has(reading.boundary)) {
    const seamX = M.l + indexOf.get(reading.boundary) * step;
    const seam = svgEl('g', { class: 'eff-break' });
    seam.appendChild(svgEl('line', {
      class: 'eff-break-line', x1: seamX, x2: seamX, y1: M.t, y2: M.t + ih,
    }));
    seam.appendChild(svgEl('text', {
      class: 'eff-break-label', x: seamX + 6, y: M.t + 11, 'text-anchor': 'start',
    }, t('eff.breakLabel')));
    seam.appendChild(svgEl('text', {
      class: 'eff-break-version mono', x: seamX - 6, y: M.t + ih - 5, 'text-anchor': 'end',
    }, 'v1'));
    seam.appendChild(svgEl('text', {
      class: 'eff-break-version mono', x: seamX + 6, y: M.t + ih - 5, 'text-anchor': 'start',
    }, 'v2'));
    seam.appendChild(svgEl('title', {},
      t('eff.breakHint', { label: t('eff.breakLabel'), from: allDays[0].start, date: reading.boundary })));
    svg.appendChild(seam);
  }

  const allPoints = segments.flat();
  const last = allPoints.length ? allPoints[allPoints.length - 1] : null;
  
  if (last) {
    series.appendChild(svgEl('circle', { class: 'eff-last-ring', cx: last.x, cy: last.y, r: 5 }));
    series.appendChild(svgEl('circle', { class: 'eff-last-dot', cx: last.x, cy: last.y, r: 2.5 }));
    series.appendChild(svgEl('text', {
      class: 'eff-last-label', x: Math.min(W - M.r + 8, last.x + 10),
      y: Math.max(M.t + 8, last.y - 9), 'text-anchor': 'start',
    }, `${num(last.bucket.eff, 0)}%`));
  }

  /* Shared cursor */
  const cursor = svgEl('g', { class: 'cursor' });
  const curLine = svgEl('line', { class: 'cur-line', y1: M.t, y2: M.t + ih, x1: 0, x2: 0 });
  const curRing = svgEl('circle', { class: 'cur-ring', r: 5, cx: 0, cy: 0 });
  const curDot = svgEl('circle', { class: 'cur-dot', r: 2, cx: 0, cy: 0 });
  cursor.appendChild(curLine);
  cursor.appendChild(curRing);
  cursor.appendChild(curDot);
  svg.appendChild(cursor);

  function showCursor(point) {
    curLine.setAttribute('x1', point.x);
    curLine.setAttribute('x2', point.x);
    curRing.setAttribute('cx', point.x);
    curRing.setAttribute('cy', point.y);
    curDot.setAttribute('cx', point.x);
    curDot.setAttribute('cy', point.y);
    cursor.classList.add('show');
  }
  function hideCursor() {
    cursor.classList.remove('show');
  }

  /* Register cursor handler for efficiency chart */
  registerCursor('efficiency', (date) => {
    if (!date) {
      hideCursor();
      return;
    }
    const dayIndex = allDays.findIndex((d) => d.start === date);
    if (dayIndex === -1) {
      hideCursor();
      return;
    }
    const dayData = allDays[dayIndex];
    if (dayData.eff === null || dayData.eff === undefined) {
      hideCursor();
      return;
    }
    const x = M.l + dayIndex * step;
    const yPos = y(dayData.eff);
    showCursor({ x, y: yPos });
  });

  const bandWidth = Math.max(20, step);
  /* A day's own rubric: `v2` on and after the boundary, `v1` before it. The
     tooltip's badge must name the version the number was scored by, never the
     block's latest one - a v1 point with a v2 badge is a mixed rubric. */
  const versionOf = (dayData) => dayData.version
    || ((crossed && reading.boundary && dayData.start >= reading.boundary) ? 'v2' : 'v1');

  allDays.forEach((dayData, index) => {
    const hasEff = dayData.eff !== null && dayData.eff !== undefined;
    const x = M.l + index * step;

    const tip = hasEff
      ? dayTipHtml({ ...dayData, version: versionOf(dayData) }, median)
      : tipCard(dayData.start, null, null, [[t('eff.detailMerged'), DASH]]);

    const band = svgEl('rect', {
      class: 'eff-band',
      x: Math.max(M.l, x - bandWidth / 2), y: M.t,
      width: Math.min(bandWidth, W - M.r - Math.max(M.l, x - bandWidth / 2)),
      height: ih,
      'data-day': dayData.start,
    });
    band.addEventListener('mouseenter', (event) => {
      setCursorDay(dayData.start);
      openChartTip(tip, event.clientX, event.clientY);
    });
    band.addEventListener('mouseleave', () => {
      setCursorDay(null);
      scheduleChartTipClose();
    });
    band.addEventListener('click', (event) => {
      setCursorDay(dayData.start);
      openChartTip(tip, event.clientX, event.clientY);
    });
    svg.appendChild(band);

    if (hasEff) {
      const yPos = y(dayData.eff);
      const group = svgEl('g', {
        class: 'eff-point',
        tabindex: '0',
        role: 'button',
        'aria-label': t('eff.pointAria', {
          date: dayData.start, value: num(dayData.eff, 1),
        }),
      });
      group.appendChild(svgEl('circle', {
        cx: x, cy: yPos, r: 3, class: 'eff-dot',
        fill: dayData.eff >= median ? 'var(--pos)' : 'var(--neg)',
      }));
      group.appendChild(svgEl('text', {
        x, y: H - 8, 'text-anchor': 'middle', class: 'label',
      }, dayData.start.slice(5))); // MM-DD
      group.addEventListener('focus', () => {
        setCursorDay(dayData.start);
        const box = band.getBoundingClientRect();
        openChartTip(tip, box.left + box.width / 2, box.top + 20);
      });
      group.addEventListener('blur', () => {
        setCursorDay(null);
        closeChartTip();
      });
      svg.appendChild(group);
    }
  });
  
  /* Keyboard navigation */
  host.setAttribute('tabindex', '0');
  host.addEventListener('keydown', (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    
    const currentDay = getCursorDay();
    const currentIndex = currentDay ? allDays.findIndex((d) => d.start === currentDay) : -1;
    let nextIndex = currentIndex;
    
    if (event.key === 'ArrowLeft' && nextIndex > 0) nextIndex -= 1;
    if (event.key === 'ArrowRight' && nextIndex < allDays.length - 1) nextIndex += 1;
    
    if (nextIndex !== currentIndex && nextIndex >= 0) {
      const nextDay = allDays[nextIndex];
      setCursorDay(nextDay.start);
      const tip = nextDay.eff !== null ? dayTipHtml(nextDay, median) : tipCard(nextDay.start, null, null, [[t('eff.detailMerged'), DASH]]);
      const box = host.getBoundingClientRect();
      const x = M.l + nextIndex * step;
      openChartTip(tip, box.left + x, box.top + 20);
    }
  });

  host.appendChild(svg);
  requestAnimationFrame(() => host.classList.add('ready'));

  if (legend) {
    legend.innerHTML =
      `<span><i class="swatch swatch-under"></i>${esc(t('eff.aboveMedian'))}</span>` +
      `<span><i class="swatch swatch-over"></i>${esc(t('eff.belowMedian'))}</span>` +
      `<span><i class="swatch swatch-line"></i>${esc(t('eff.medianLine', { value: num(median, 0) }))}</span>` +
      (crossed
        ? `<span class="legend-break"><i class="swatch swatch-break"></i>${esc(t('eff.breakTitle', { date: reading.boundary }))}</span>`
        : `<span class="legend-hint">${esc(t('eff.hoverHint'))}</span>`);
  }
  if (scale) {
    scale.innerHTML = esc(t('eff.scale'));
    scale.title = t('eff.scaleWeights');
  }
}





/* Price cell tooltip: breaks down the combined ≈ total into OpenCode exact and
   Kiro estimate with rate ref, or shows the reason when one or both are missing. */


/* A column that carries a tip: the whole slice is the target, not the bar. The
   tip is pinned next to the pointer once, so it never chases the hand. */

/* The tip is pinned next to the pointer, not to the column: a card anchored to
   a wide band sits a whole column away from the hand, and the close delay runs
   out before the pointer arrives. 16px away is always one short move. */



/* The tip holds a copy button, so it must survive the trip from the band to the
   card: leaving a band schedules a close, entering the tip cancels it. */

function renderEfficiency() {
  if (!state.data) return;
  const cost = summaryCost(state.data.summary);
  const tokens = summaryTokens(state.data.summary);
  const allDays = efficiencyDays();
  /* Filter out days without eff for median and last */
  const days = allDays.filter((bucket) => bucket.eff !== null && bucket.eff !== undefined);
  const median = medianOf(days.map((bucket) => bucket.eff));
  const last = days.length ? days[days.length - 1] : null;
  const delta = median !== null && last ? last.eff - median : null;

  const covered = cost.coveragePct === null ? DASH : `${num(cost.coveragePct, 0)}%`;
  const stats = [
    ['eff.statMedian', median === null ? DASH : `${num(median, 0)}%`,
      t('eff.statMedianNote', { n: days.length })],
    ['eff.statLast', last ? `${num(last.eff, 1)}%` : DASH,
      delta === null ? DASH : t('eff.statLastNote', {
        sign: delta >= 0 ? '+' : '\u2212', value: num(Math.abs(delta), 1),
      })],
    ['overview.fixShare', num(state.data.summary.fixShare.value, 0) + '%',
      t('eff.statReworkNote', { limit: num(state.data.summary.fixShare.limit, 0) })],
    ['eff.statCostPerMerge', money(cost.perMergedRub),
      t('eff.statCostNote', { n: cost.pricedMergedTasks })],
    ['eff.statPriced', covered,
      t('eff.coverageNote', { priced: cost.pricedTasks, rows: cost.tasksWithCostField })],
  ];

  $('eff-stats').innerHTML = stats.map(([label, value, note]) => `
    <div class="eff-stat">
      <div class="k">${esc(t(label))}</div>
      <div class="v">${value}</div>
      <div class="n">${esc(note)}</div>
    </div>`).join('');

  renderEfficiencyTrend();
}


/* Projects: an index of repositories and a page per repository. The route is
   #projects/<repo>, so a project can grow its own charts without touching the
   index. Money follows the same rules as everywhere: priced rows only, a dash
   where nothing was priced. */
function projectSpecs(repo) {
  return (state.data.summary.specs || []).filter((spec) => spec.repo === repo);
}

function projectRows(repo) {
  return state.data.ledger.filter((row) => row.repo === repo);
}

function projectTotals(project) {
  const hasTotal = project.totalRub !== null && project.totalRub !== undefined;
  const hasCost = project.costRub !== null && project.costRub !== undefined;
  const hasCredits = project.creditsRub !== null && project.creditsRub !== undefined;
  
  let spend, spendTitle;
  if (hasTotal) {
    spend = `≈ ${moneyCell(project.totalRub)}`;
    const parts = [
      hasCost
        ? `${'OpenCode'} ${moneyCell(project.costRub)} ${t('unit.rub')}`
        : `${'OpenCode'} ${t('money.notMeasured')}`,
      project.overheadRub !== null && project.overheadRub !== undefined
        ? `${t('projects.overheadLabel')} ${moneyCell(project.overheadRub)} ${t('unit.rub')}`
        : `${t('projects.overheadLabel')} ${t('money.notMeasured')}`,
      hasCredits
        ? `${'Kiro'} ≈ ${moneyCell(project.creditsRub)} ${t('unit.rub')}`
        : `${'Kiro'} ${t('money.notMeasured')}`,
    ];
    spendTitle = parts.join(' \u00b7 ');
  } else if (hasCost) {
    spend = moneyCell(project.costRub);
    spendTitle = undefined;
  } else {
    spend = null;
    spendTitle = undefined;
  }
  
  const hasPerMerge = project.perMergedRub !== null && project.perMergedRub !== undefined;
  const perMerge = hasPerMerge
    ? (hasCredits ? `≈ ${moneyCell(project.perMergedRub)}` : moneyCell(project.perMergedRub))
    : DASH;
  const perMergeTitle = hasPerMerge ? t('overview.perMergeTitle') : t('money.notMeasured');
  
  return [
    [t('projects.total'), spend, t('unit.rub'), t('projects.totalSubOne', { specs: project.specs }), spendTitle],
    [t('projects.perMerge'), perMerge, t('unit.rub'), t('projects.perMergeSub', { n: project.pricedMerged }), perMergeTitle],
    [t('projects.tasksKpi'), int(project.tasks), '', t('projects.tasksSub', { merged: project.merged, specs: project.specs }), undefined],
    [t('projects.pricedKpi'), int(project.priced), '', t('projects.pricedSub', { priced: project.priced, tasks: project.tasks }), undefined],
  ].map(([label, value, unit, sub, valueTitle]) => kpiCard({
    label, value, unit: unit || undefined, status: 'neutral', sub, valueTitle,
  })).join('');
}

function projectOverheadLine(project) {
  const hasSessions = project.overheadSessions !== null && project.overheadSessions !== undefined;
  const hasRub = project.overheadRub !== null && project.overheadRub !== undefined;
  const hasCredits = project.overheadCredits !== null && project.overheadCredits !== undefined;
  if (!hasSessions && !hasRub && !hasCredits) {
    return `<p class="project-overhead dim">${esc(t('projects.overheadNoData'))}</p>`;
  }
  const parts = [];
  if (hasRub) parts.push(`${moneyCell(project.overheadRub)} ${t('unit.rub')}`);
  if (hasCredits) parts.push(`${num(project.overheadCredits, 2)} ${t('unit.credits')}`);
  if (hasSessions) parts.push(`${int(project.overheadSessions)} ${t('projects.sessions')}`);
  const title = t('projects.overheadTitle', {
    priced: int(project.overheadPricedSessions),
    sessions: int(project.overheadSessions),
  });
  return `<p class="project-overhead" title="${esc(title)}">${esc(t('projects.overheadLabel'))}: ${esc(parts.join(' \u00b7 '))}</p>`;
}

function renderProjects() {
  if (!state.data) return;
  const projects = state.data.summary.projects || [];
  const index = $('projects-index');
  const detail = $('projects-detail');
  const grid = $('projects-grid');

  if (!projects.length) {
    index.hidden = false;
    detail.hidden = true;
    grid.innerHTML = `<p class="empty-cell">${esc(t('projects.empty'))}</p>`;
    return;
  }

  const repo = state.project;
  const project = repo ? projects.find((item) => item.repo === repo) : null;

  if (!project) {
    index.hidden = false;
    detail.hidden = true;
    const missing = repo
      ? `<p class="caption">${esc(t('projects.missing', { repo }))}</p>`
      : '';
    grid.innerHTML = missing + projects.map((item) => {
      const hasTotal = item.totalRub !== null && item.totalRub !== undefined;
      const hasCost = item.costRub !== null && item.costRub !== undefined;
      const hasCredits = item.creditsRub !== null && item.creditsRub !== undefined;
      
      let spend, spendTitle;
      if (hasTotal) {
        spend = `≈ ${moneyCell(item.totalRub)} ${t('unit.rub')}`;
        spendTitle = [
          hasCost
            ? `${'OpenCode'} ${moneyCell(item.costRub)} ${t('unit.rub')}`
            : `${'OpenCode'} ${t('money.notMeasured')}`,
          item.overheadRub !== null && item.overheadRub !== undefined
            ? `${t('projects.overheadLabel')} ${moneyCell(item.overheadRub)} ${t('unit.rub')}`
            : `${t('projects.overheadLabel')} ${t('money.notMeasured')}`,
          hasCredits
            ? `${'Kiro'} ≈ ${moneyCell(item.creditsRub)} ${t('unit.rub')}`
            : `${'Kiro'} ${t('money.notMeasured')}`,
        ].join(' · ');
      } else if (hasCost) {
        spend = `${moneyCell(item.costRub)} ${t('unit.rub')}`;
        spendTitle = '';
      } else {
        spend = DASH;
        spendTitle = '';
      }
      
      const hasPerMerge = item.perMergedRub !== null && item.perMergedRub !== undefined;
      const per = hasPerMerge && hasCredits ? `≈ ${moneyCell(item.perMergedRub)} ${t('unit.rub')}` : 
                  hasPerMerge ? `${moneyCell(item.perMergedRub)} ${t('unit.rub')}` : DASH;
      
      /* Count specs on disk for this project */
      const specsOnDisk = state.data?.summary?.specsOnDisk;
      const projectSpecs = specsOnDisk?.items?.filter((s) => s.repo === item.repo) || [];
      const specsDiskCount = projectSpecs.length;
      const undispatchedCount = projectSpecs.filter((s) => !s.dispatched).length;
      
      const specsInfo = specsDiskCount > 0 && undispatchedCount > 0
        ? ` (${undispatchedCount} ${t('projects.specNotDispatched').toLowerCase()})`
        : specsDiskCount > 0
        ? ` (${specsDiskCount})`
        : '';
      
      const hasRub = item.overheadRub !== null && item.overheadRub !== undefined;
      const hasCred = item.overheadCredits !== null && item.overheadCredits !== undefined;
      const overheadCompact = (hasRub || hasCred)
        ? `<div class="pc-row dim"><span>${esc(t('projects.overheadLabel'))}</span><span class="mono">${
          hasRub ? `${moneyCell(item.overheadRub)} ${t('unit.rub')}` : `${num(item.overheadCredits, 2)} ${t('unit.credits')}`
        }</span></div>`
        : '';
      
      return `<a class="project-card" href="#projects/${encodeURIComponent(item.repo)}" ${spendTitle ? `title="${esc(spendTitle)}"` : ''}>
        <div class="pc-head">
          <span class="pc-name">${esc(item.repo)}</span>
          <span class="pc-go" aria-hidden="true">→</span>
        </div>
        <div class="pc-spend">${spend}</div>
        <div class="pc-row"><span>${esc(t('projects.tasksKpi'))}</span><span class="mono">${int(item.tasks)}</span></div>
        <div class="pc-row"><span>${esc(t('projects.perMerge'))}</span><span class="mono">${per}</span></div>
        <div class="pc-row"><span>${esc(t('projects.pricedKpi'))}</span><span class="mono">${int(item.priced)} / ${int(item.tasks)}</span></div>
        ${overheadCompact}
        <div class="pc-row dim"><span>${esc(t('projects.specsCount', { n: item.specs }))}${specsInfo}</span><span class="mono">${item.tokens === null ? DASH : compactNum(item.tokens)}</span></div>
      </a>`;
    }).join('');
    return;
  }

  index.hidden = true;
  detail.hidden = false;
  $('project-title').textContent = project.repo;
  $('project-meta').textContent = t('projects.meta', {
    tasks: project.tasks, merged: project.merged, specs: project.specs,
  });
  $('project-kpis').innerHTML = projectTotals(project);
  $('project-overhead').innerHTML = projectOverheadLine(project);

  const specs = projectSpecs(project.repo);
  $('project-specs-count').textContent = t('projects.specsCount', { n: specs.length });
  $('project-specs').innerHTML = specs.length
    ? `<table><thead><tr>
        <th>${esc(t('money.colSpec'))}</th>
        <th class="num">${esc(t('money.colTasks'))}</th>
        <th class="num">${esc(t('money.colMerged'))}</th>
        <th class="num">${esc(t('money.colPricedShort'))}</th>
        <th class="num">${esc(t('projects.colSpent'))}</th>
        <th class="num">${esc(t('money.colPerMergeShort'))}</th>
        <th class="num">${esc(t('money.colTokensShort'))}</th>
      </tr></thead><tbody>
      ${specs.map((spec) => {
        const hasTotal = spec.totalRub !== null && spec.totalRub !== undefined;
        const hasCost = spec.costRub !== null && spec.costRub !== undefined;
        const hasCredits = spec.creditsRub !== null && spec.creditsRub !== undefined;
        
        let spent, spentTitle;
        if (hasTotal) {
          spent = `≈ ${moneyCell(spec.totalRub)}`;
          const parts = [];
          if (hasCost) parts.push(`OpenCode ${moneyCell(spec.costRub)} ₽`);
          if (hasCredits) parts.push(`Kiro ≈ ${moneyCell(spec.creditsRub)} ₽`);
          spentTitle = parts.join(' · ');
        } else if (hasCost) {
          spent = moneyCell(spec.costRub);
          spentTitle = '';
        } else {
          spent = `<span class="dim">${DASH}</span>`;
          spentTitle = '';
        }
        
        const hasPerMerge = spec.perMergedRub !== null && spec.perMergedRub !== undefined;
        const perMerge = hasPerMerge && hasCredits ? `≈ ${moneyCell(spec.perMergedRub)}` : 
                        hasPerMerge ? moneyCell(spec.perMergedRub) : `<span class="dim">${DASH}</span>`;
        
        return `<tr>
          <td class="strong">${esc(spec.name || t('money.noSpec'))}</td>
          <td class="num">${int(spec.tasks)}</td>
          <td class="num">${int(spec.merged)}</td>
          <td class="num ${spec.priced ? '' : 'dim'}">${int(spec.priced)}</td>
          <td class="num ${hasTotal || hasCost ? '' : 'dim'}" ${spentTitle ? `title="${esc(spentTitle)}"` : ''}>${spent}</td>
          <td class="num ${hasPerMerge ? '' : 'dim'}">${perMerge}</td>
          <td class="num dim">${spec.tokens === null ? DASH : compactNum(spec.tokens)}</td>
        </tr>`;
      }).join('')}
      </tbody></table>`
    : `<p class="empty-cell">${esc(t('money.specsEmpty'))}</p>`;

  renderProjectSpecsOnDisk(project.repo);
  renderProjectChart(project);
}

/* Render specs on disk table for a project page */
function renderProjectSpecsOnDisk(repo) {
  const container = $('project-specs-disk');
  if (!container) return;
  
  const specsOnDisk = state.data?.summary?.specsOnDisk;
  if (!specsOnDisk || !specsOnDisk.items) {
    container.hidden = true;
    return;
  }

  const projectSpecs = specsOnDisk.items.filter((item) => item.repo === repo);
  
  if (!projectSpecs.length) {
    container.hidden = true;
    return;
  }

  container.hidden = false;
  $('project-specs-disk-count').textContent = t('projects.specsCount', { n: projectSpecs.length });
  
  const hash = window.location.hash;
  const match = hash.match(/#projects\/([^/]+)\/spec\/(.+)$/);
  const highlightSpec = match && decodeURIComponent(match[2]);

  const tbody = projectSpecs.map((spec) => {
    const markers = [];
    if (!spec.dispatched) markers.push(`<span class="spec-marker not-dispatched">${esc(t('projects.specNotDispatched'))}</span>`);
    if (spec.stale) markers.push(`<span class="spec-marker stale">${esc(t('projects.specStale'))}</span>`);
    if (spec.inProgress > 0) markers.push(`<span class="spec-marker in-progress">${esc(t('projects.specInProgress'))}</span>`);
    
    const markersHtml = markers.length ? `<div class="spec-markers">${markers.join('')}</div>` : '';
    const progress = spec.inProgress > 0 ? `<strong>${spec.done}/${spec.total}</strong>` : `${spec.done}/${spec.total}`;
    const mtime = spec.mtime ? spec.mtime.slice(0, 10) : DASH;
    const rowClass = highlightSpec === spec.spec ? 'spec-row highlighted' : 'spec-row';
    const rowId = `spec-${spec.spec}`;

    return `<tr class="${rowClass}" id="${rowId}">
      <td class="strong">${esc(spec.spec)}</td>
      <td class="num">${progress}</td>
      <td>${esc(spec.mode || DASH)}</td>
      <td class="mono dim">${mtime}</td>
      <td>${markersHtml}</td>
    </tr>`;
  }).join('');

  $('project-specs-disk-table').innerHTML = `<table><thead><tr>
    <th>${esc(t('projects.colSpec'))}</th>
    <th class="num">${esc(t('projects.colProgress'))}</th>
    <th>${esc(t('projects.colMode'))}</th>
    <th>${esc(t('projects.colMtime'))}</th>
    <th>${esc(t('projects.colStatus'))}</th>
  </tr></thead><tbody>${tbody}</tbody></table>`;

  /* Scroll to highlighted spec after render */
  if (highlightSpec) {
    setTimeout(() => {
      const row = document.getElementById(`spec-${highlightSpec}`);
      if (row) {
        row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      } else {
        /* Spec not found, show message */
        const msg = document.createElement('p');
        msg.className = 'caption';
        msg.style.color = 'var(--warn)';
        msg.textContent = t('projects.specNotFound', { name: highlightSpec });
        container.insertBefore(msg, container.firstChild);
      }
    }, 100);
  }
}

/* One chart per project page, computed from that project's own rows: merged
   tasks per day with the priced rubles of that day in the tooltip. */
function renderProjectChart(project) {
  const host = $('project-chart');
  const caption = $('project-chart-caption');
  const note = $('project-chart-note');
  if (!host) return;
  if (chartHostHidden(host)) return;
  host.innerHTML = '';

  const rows = projectRows(project.repo);
  const byDay = new Map();
  rows.forEach((row) => {
    const day = (row.createdAtParsed || '').slice(0, 10);
    if (!day) return;
    const bucket = byDay.get(day) || { day, merged: 0, total: 0, cost: 0, priced: 0 };
    bucket.total += 1;
    if (row.outcome === 'merged') bucket.merged += 1;
    if (row.isPriced) {
      bucket.cost += row.costRub || 0;
      bucket.priced += 1;
    }
    byDay.set(day, bucket);
  });

  const days = [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day)).slice(-14);
  if (!days.length) {
    host.innerHTML = `<p class="chart-empty">${esc(t('projects.chartEmpty'))}</p>`;
    if (caption) caption.textContent = '';
    if (note) note.textContent = '';
    return;
  }

  const W = Math.max(320, host.clientWidth || 640);
  const H = 180;
  const M = { l: 36, r: 12, t: 12, b: 24 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;
  const max = Math.max(1, ...days.map((day) => day.merged));
  const step = niceStep(max, 1);
  const top = step * Math.ceil(max / step);
  const y = (value) => M.t + ih - (value / top) * ih;

  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`, class: 'svg', role: 'img',
    'aria-label': t('projects.chartAria', { repo: project.repo }),
  });

  for (let tick = 0; tick <= top + 1e-9; tick += step) {
    const yy = y(tick);
    svg.appendChild(svgEl('line', { class: 'grid-line', x1: M.l, x2: W - M.r, y1: yy, y2: yy }));
    svg.appendChild(svgEl('text', { x: M.l - 8, y: yy, 'text-anchor': 'end', 'dominant-baseline': 'central', class: 'label' }, String(Math.round(tick))));
  }

  const groupWidth = iw / days.length;
  const barWidth = Math.min(26, Math.max(4, groupWidth * 0.5));
  days.forEach((day, index) => {
    const center = M.l + index * groupWidth + groupWidth / 2;
    const height = Math.max(day.merged > 0 ? 2 : 0, (day.merged / top) * ih);
    chartBand(svg, { x: M.l + index * groupWidth, y: M.t, width: groupWidth, height: ih },
      tipCard(day.day, String(day.merged), null, [
        [t('money.colMerged'), `${int(day.merged)} / ${int(day.total)}`],
        [t('eff.detailCost'), day.priced ? money(day.cost) : DASH],
      ]));

    svg.appendChild(svgEl('rect', {
      class: 'bar-merged', x: center - barWidth / 2, y: M.t + ih - height,
      width: barWidth, height, rx: 2,
    }));
    svg.appendChild(svgEl('text', { x: center, y: H - 8, 'text-anchor': 'middle', class: 'label' }, day.day.slice(8)));
  });

  host.appendChild(svg);

  if (note) note.textContent = t('projects.chartNote', { n: days.length });
  if (caption) {
    caption.textContent = t('projects.chartCaption', {
      merged: project.merged, tasks: project.tasks,
    });
  }
}

function renderMoney() {
  if (!state.data) return;
  const summary = state.data.summary;
  const cost = summaryCost(summary);
  const credits = summary.credits || {};
  const overhead = summary.overhead || {};
  const kpis = $('money-kpis');
  const note = $('money-note');

  $('money-total').innerHTML = totalSpentCard(summary, state.data.warnings);

  if (!cost.pricedTasks) {
    $('money-roles-caption').textContent = '';
    kpis.innerHTML = `<div class="empty-state" style="grid-column:1/-1">
      <h3>${esc(t('money.empty'))}</h3>
      <p>${esc(t('money.emptyBody'))}</p>
    </div>`;
    $('money-chart').innerHTML = '';
    $('money-legend').innerHTML = '';
    $('money-caption').textContent = '';
    $('money-top-count').textContent = '';
    $('money-top-table').innerHTML = `<p class="empty-cell">${esc(t('money.empty'))}</p>`;
    note.textContent = '';
    renderOverhead();
    renderProjectSpend();
    return;
  }

  const pct = (value, total) => (total ? `${num((100 * value) / total, 0)}%` : DASH);
  const total = cost.totalRub;

  /* The three role cards split the task part only. They sit under a caption that
     says so, and none of them is a total of its own. */
  $('money-roles-caption').textContent = t('money.rolesCaption', {
    total: money(total),
    priced: cost.pricedTasks,
    rows: cost.tasksWithCostField,
    unpriced: cost.unpricedTasks,
  }) + ` — ${t('money.recordedVsSpend')}`;

  kpis.innerHTML = [
    kpiCard({
      label: t('money.work'),
      value: moneyCell(cost.workRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: `${pct(cost.workRub || 0, total)} \u00b7 ${t('eff.legendWork')}`,
    }),
    kpiCard({
      label: t('money.gateRoutine'),
      value: moneyCell(cost.gateRoutineRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: `${pct(cost.gateRoutineRub || 0, total)} \u00b7 ${t('eff.legendGate')}`,
    }),
    kpiCard({
      label: t('money.gateDeep'),
      value: moneyCell(cost.gateDeepRub),
      unit: t('unit.rub'),
      status: 'neutral',
      sub: t('money.deepSub', { pct: cost.deepSharePct === null ? DASH : `${num(cost.deepSharePct, 0)}%` }),
    }),
  ].join('');

  const noteItems = [
    credits.tasksWithCredits
      ? t('money.creditsNote', { value: `${num(credits.total, 2)} ${t('unit.credits')}` })
      : '',
    cost.unfilteredTasks
      ? t('money.unfilteredNote', {
        tasks: cost.unfilteredTasks,
        req: cost.unfilteredRequests === null ? DASH : int(cost.unfilteredRequests),
      })
      : '',
  ];

  // Overhead note
  if (overhead.pricedDays > 0) {
    noteItems.push(t('money.overheadNote', { priced: overhead.pricedDays }));
  }
  if (overhead.account) {
    noteItems.push(t('money.overheadAccount', {
      balance: moneyCell(overhead.account.balanceRub),
      date: overhead.account.at,
      total: moneyCell(overhead.account.providerTotalRub),
    }));
  }

  note.textContent = noteItems.filter(Boolean).join(' ');

  $('money-permerge').textContent = cost.perMergedRub === null
    ? ''
    : t('money.perMergeStat', { value: money(cost.perMergedRub) });

  renderCostChart({
    host: 'money-chart', legend: 'money-legend', caption: 'money-caption', height: 240,
  });

  const rows = state.data.ledger
    .filter((row) => row.isPriced)
    .sort((a, b) => (b.costRub || 0) - (a.costRub || 0))
    .slice(0, 10);

  $('money-top-count').textContent = t('money.topCount', { n: cost.pricedTasks });
  $('money-top-table').innerHTML = `<table><thead><tr>
      <th>${esc(t('money.colTask'))}</th><th>${esc(t('money.colRepo'))}</th><th>${esc(t('money.colOutcome'))}</th>
      <th class="num">${esc(t('money.colTotal'))}</th><th class="num">${esc(t('money.colWork'))}</th>
      <th class="num">${esc(t('money.colGate'))}</th><th class="num">${esc(t('money.colTokens'))}</th>
    </tr></thead><tbody>
    ${rows.map((row) => `<tr data-key="${esc(row.key)}" tabindex="0">
      <td class="strong">${esc(row.task)}</td>
      <td class="dim">${esc(row.repo)}</td>
      <td>${outcomeBadge(row.outcome)}</td>
      <td class="num" title="${esc(moneyExact(row.costRub))}">${moneyCell(row.costRub)}</td>
      <td class="num dim">${moneyCell(row.costWorkRub)}</td>
      <td class="num dim">${moneyCell(row.costGateRub)}</td>
      <td class="num dim">${compactNum(row.tokensIn)}</td>
    </tr>`).join('')}
    </tbody></table>`;

  $('money-caption').innerHTML += ` \u00b7 ${esc(cost.foreignRequests
    ? t('money.foreign', { n: cost.foreignRequests })
    : t('money.foreignNone'))}`;

  renderOverhead();
  renderProjectSpend();
  renderSpecs();
}

/* Spend per project: the store's own prices, the PlusVibe bill's share and the part
   of the confirmed total the store cannot see. Rows keep the payload's order. A
   currency or amount that is absent prints a dash, never 0. */
function renderProjectSpend() {
  const host = $('money-projects');
  if (!host) return;
  const block = (state.data.summary || {}).spendByProject || {};
  const rows = block.rows || [];
  const count = $('money-projects-count');
  const alloc = $('money-projects-alloc');
  const residual = $('money-projects-residual');
  const unknown = $('money-projects-unknown');
  const part = (value, symbol) => (Number.isFinite(value) ? `${moneyCell(value)} ${symbol}` : DASH);

  if (!rows.length) {
    host.innerHTML = `<p class="empty-cell">${esc(t('money.projEmpty'))}</p>`;
    [count, alloc, residual, unknown].forEach((node) => { if (node) node.textContent = ''; });
    return;
  }

  if (count) count.textContent = t('money.projCount', { n: rows.length });
  host.innerHTML = `<table><thead><tr>
      <th>${esc(t('money.projColProject'))}</th>
      <th class="num">${esc(t('money.projColSessions'))}</th>
      <th class="num">${esc(t('money.colTokensShort'))}</th>
      <th class="num">${esc(t('unit.rub'))}</th>
      <th class="num">$</th>
      <th class="num">${esc(t('money.projColRub'))}</th>
      <th class="num">${esc(t('money.projColShare'))}</th>
      <th>${esc(t('money.projColSort'))}</th>
    </tr></thead><tbody>
    ${rows.map((row) => {
    const parts = row.parts || {};
    const rubText = Number.isFinite(row.rub) ? moneyCell(row.rub) : DASH;
    const shareText = Number.isFinite(row.allocatedRub) ? moneyCell(row.allocatedRub) : DASH;
    const unpriced = row.unpricedSessions > 0
      ? ` title="${esc(t('money.projUnpriced', { n: row.unpricedSessions }))}"` : '';
    return `<tr>
        <td class="strong">${esc(row.project)}</td>
        <td class="num"${unpriced}>${int(row.sessions)}</td>
        <td class="num${row.tokens > 0 ? '' : ' dim'}"${row.tokens > 0 ? ` title="${esc(exactNum(row.tokens))}"` : ''}>${row.tokens > 0 ? compactNum(row.tokens) : DASH}</td>
        <td class="num">${part(parts.RUB, t('unit.rub'))}</td>
        <td class="num">${part(parts.USD, '$')}</td>
        <td class="num${rubText === DASH ? ' dim' : ''}" title="${esc(Number.isFinite(row.rub) ? moneyExact(row.rub) : t('value.notPriced'))}">${rubText}</td>
        <td class="num${shareText === DASH ? ' dim' : ''}">${shareText}</td>
        <td class="dim">${esc(t(`money.projKind.${row.kind}`) === `money.projKind.${row.kind}` ? (row.kind || DASH) : t(`money.projKind.${row.kind}`))}</td>
      </tr>`;
  }).join('')}
    </tbody></table>`;

  const a = block.allocation;
  if (alloc) {
    alloc.textContent = a && Number.isFinite(a.billRub)
      ? t('money.projAlloc', {
        bill: money(a.billRub), window: a.window || DASH, source: a.weightSource || DASH,
      })
      : '';
  }
  const r = block.residual;
  if (residual) {
    residual.textContent = r && Number.isFinite(r.unexplainedRub) && Number.isFinite(r.confirmedRub)
      ? t('money.projResidual', {
        value: money(r.unexplainedRub), total: money(r.confirmedRub), note: r.note || DASH,
      })
      : '';
  }
  const cu = block.currencyUnknown;
  if (unknown) {
    unknown.textContent = cu && cu.amount > 0
      ? t('money.projUnknown', { amount: moneyCell(cu.amount), n: int(cu.sessions) })
      : '';
  }
}

/* Overhead: top sessions, gaps table. Shows empty state when no overhead data. */
function renderOverhead() {
  const overhead = state.data?.summary?.overhead;
  const overheadPanel = $('money-overhead-panel');
  const gapsPanel = $('money-gaps-panel');
  const overheadHost = $('money-overhead');
  const gapsHost = $('money-gaps');
  const overheadCount = $('money-overhead-count');
  const gapsCount = $('money-gaps-count');

  if (!overhead || (overhead.totalRub == null && (!overhead.topSessions || overhead.topSessions.length === 0))) {
    if (overheadPanel) overheadPanel.style.display = 'none';
    if (gapsPanel) gapsPanel.style.display = 'none';
    return;
  }

  // Show panels
  if (overheadPanel) overheadPanel.style.display = '';
  if (gapsPanel) gapsPanel.style.display = '';

  // Top sessions table
  if (overheadHost && overhead.topSessions && overhead.topSessions.length > 0) {
    const sessions = overhead.topSessions;
    if (overheadCount) {
      overheadCount.textContent = t('money.topSessionsCount', { n: overhead.sessions });
    }

    overheadHost.innerHTML = `<table><thead><tr>
        <th>${esc(t('money.colDate'))}</th>
        <th>${esc(t('money.colAgent'))}</th>
        <th>${esc(t('money.colModel'))}</th>
        <th>${esc(t('money.colRepo'))}</th>
        <th>${esc(t('money.colTitle'))}</th>
        <th class="num">${esc(t('money.colTotal'))}</th>
        <th class="num">${esc(t('col.tokensIn'))}</th>
        <th class="num">${esc(t('col.tokensOut'))}</th>
        <th class="num">${esc(t('col.cache'))}</th>
        <th class="num" title="${esc(t('money.colShareTitle'))}">${esc(t('money.colShare'))}</th>
      </tr></thead><tbody>
      ${sessions.map((row) => {
        const costDisplay = row.priced 
          ? moneyCell(row.costRub) 
          : (row.unpricedReason === 'covered-by-residual' 
            ? `<span class="dim" title="${esc(row.unpricedReason)}">${esc(t('money.coveredByResidual'))}</span>`
            : `<span class="dim" title="${esc(row.unpricedReason || '')}">${esc(t('money.notMeasured'))}</span>`);
        
        const share = row.priced && overhead.sessionRub && overhead.sessionRub > 0
          ? num((100 * row.costRub) / overhead.sessionRub, 1) + '%'
          : DASH;
        
        const modelDisplay = row.model ? esc(row.model) : DASH;
        const hotChip = row.hot ? ` <span class="chip chip-red hot">${esc(t('money.hot'))}</span>` : '';
        
        const tokensInDisplay = row.tokensIn === 0 && row.tokensOut > 0
          ? `<span class="dim" title="${esc(t('field.tokensMissing'))}">${esc(t('money.notMeasured'))}</span>`
          : (row.tokensIn !== null ? compactNum(row.tokensIn) : DASH);

        return `<tr>
          <td class="mono dim">${esc(row.at)}</td>
          <td class="dim">${esc(row.agent || DASH)}</td>
          <td class="dim">${modelDisplay}</td>
          <td class="dim">${esc(row.repo || DASH)}</td>
          <td style="max-width:300px;white-space:normal">${esc(row.title || DASH)}${hotChip}</td>
          <td class="num">${costDisplay}</td>
          <td class="num dim">${tokensInDisplay}</td>
          <td class="num dim">${row.tokensOut !== null ? compactNum(row.tokensOut) : DASH}</td>
          <td class="num dim">${row.cacheRead !== null ? compactNum(row.cacheRead) : DASH}</td>
          <td class="num dim">${share}</td>
        </tr>`;
      }).join('')}
      </tbody></table>`;
  } else if (overheadHost) {
    overheadHost.innerHTML = `<p class="empty-cell">${esc(t('money.overheadEmpty'))}</p>
      <pre class="empty-cell" style="font-size:11px;background:#f8f8f8;padding:8px;border-radius:4px;margin-top:8px">${esc(t('money.overheadEmptyCommand'))}</pre>`;
    if (overheadCount) overheadCount.textContent = '';
  }

  // Gaps table
  if (gapsHost && overhead.gaps && overhead.gaps.length > 0) {
    const gaps = overhead.gaps;
    if (gapsCount) {
      gapsCount.textContent = t('money.gapsCount', { n: gaps.length });
    }

    gapsHost.innerHTML = `<table><thead><tr>
        <th>${esc(t('money.colDate'))}</th>
        <th class="num">${esc(t('money.colProvider'))}</th>
        <th class="num">${esc(t('money.colTask'))}</th>
        <th class="num">${esc(t('money.colResidual'))}</th>
      </tr></thead><tbody>
      ${gaps.map((row) => `<tr>
        <td class="mono dim">${esc(row.at)}</td>
        <td class="num">${moneyCell(row.providerTotalRub)}</td>
        <td class="num dim">${moneyCell(row.taskRub)}</td>
        <td class="num ${(row.residualRub || 0) < 0 ? 'viol' : ''}">${moneyCell(row.residualRub)}</td>
      </tr>`).join('')}
      </tbody></table>`;
  } else if (gapsHost) {
    gapsHost.innerHTML = `<p class="empty-cell">${esc(t('money.overheadEmpty'))}</p>`;
    if (gapsCount) gapsCount.textContent = '';
  }
}

/* Cost per spec: the same honesty rules as the task list - sums only over priced
   rows, coverage in the header, a dash where nothing was priced. */
function renderSpecs() {
  const host = $('money-specs');
  if (!host) return;
  const specs = state.data.summary.specs || [];
  const count = $('money-specs-count');
  const note = $('money-specs-note');

  if (!specs.length) {
    host.innerHTML = `<p class="empty-cell">${esc(t('money.specsEmpty'))}</p>`;
    if (count) count.textContent = '';
    if (note) note.textContent = '';
    return;
  }

  const priced = specs.filter((spec) => spec.costRub !== null);
  const totalPriced = priced.reduce((sum, spec) => sum + spec.costRub, 0);
  const tasks = specs.reduce((sum, spec) => sum + spec.tasks, 0);

  if (count) count.textContent = t('money.specsCount', { tasks, specs: specs.length });
  if (note) {
    note.textContent = t('money.specsCaption', {
      priced: priced.length,
      specs: specs.length,
      avg: priced.length ? money(totalPriced / priced.length) : DASH,
    });
  }

  host.innerHTML = `<table><thead><tr>
      <th>${esc(t('money.colSpec'))}</th>
      <th class="num">${esc(t('money.colTasks'))}</th>
      <th class="num">${esc(t('money.colMerged'))}</th>
      <th class="num">${esc(t('money.colPricedShort'))}</th>
      <th class="num">${esc(t('money.colSpent'))}</th>
      <th class="num">${esc(t('money.colPerMergeShort'))}</th>
      <th class="num">${esc(t('money.colTokensShort'))}</th>
    </tr></thead><tbody>
    ${specs.map((spec) => {
    const name = spec.name || t('money.noSpec');
    const spent = spec.costRub === null ? `<span class="dim">${DASH}</span>` : moneyCell(spec.costRub);
    const perMerge = spec.perMergedRub === null ? `<span class="dim">${DASH}</span>` : moneyCell(spec.perMergedRub);
    return `<tr>
        <td class="strong" style="white-space:normal;max-width:340px">
          <div>${esc(name)}</div>
          <div class="dim" style="font-size:11px">${esc(spec.repo)}</div>
        </td>
        <td class="num">${int(spec.tasks)}</td>
        <td class="num">${int(spec.merged)}</td>
        <td class="num ${spec.priced ? '' : 'dim'}">${int(spec.priced)}</td>
        <td class="num" title="${esc(spec.costRub === null ? t('value.notPriced') : moneyExact(spec.costRub))}">${spent}</td>
        <td class="num ${spec.perMergedRub === null ? 'dim' : ''}" title="${esc(t('money.colPerMergeShort'))}">${perMerge}</td>
        <td class="num dim">${spec.tokens === null ? DASH : compactNum(spec.tokens)}</td>
      </tr>`;
  }).join('')}
    </tbody></table>`;
}

/* ------------------------------------------------------------------ */
/* tasks                                                               */
/* ------------------------------------------------------------------ */

function rubTitle(row) {
  if (!row.isPriced) return t('value.notPriced');
  const parts = [];
  if (row.costWorkRub !== null && row.costWorkRub !== undefined) {
    parts.push(`${fieldLabel('costWorkRub')} ${money(row.costWorkRub)}`);
  }
  if (row.costGateRub !== null && row.costGateRub !== undefined) {
    parts.push(`${fieldLabel('costGateRoutineRub')} + ${fieldLabel('costGateDeepRub')} ${money(row.costGateRub)}`);
  }
  return parts.length ? parts.join(' \u00b7 ') : t('value.notPriced');
}

function creditsTitle(row) {
  const parts = [];
  if (row.creditsWork !== null && row.creditsWork !== undefined) {
    parts.push(`${fieldLabel('creditsWork')} ${num(row.creditsWork, 3)} ${t('unit.credits')}`);
  }
  if (row.creditsGate !== null && row.creditsGate !== undefined) {
    parts.push(`${fieldLabel('creditsGate')} ${num(row.creditsGate, 3)} ${t('unit.credits')}`);
  }
  return parts.length ? parts.join(' \u00b7 ') : t('field.creditsTitle');
}

function unpricedTitle(row) {
  return row.isPriced ? '' : ` title="${esc(t('value.notPriced'))}"`;
}

function rubCell(row, value) {
  const shown = row.isPriced ? moneyCell(value) : DASH;
  return `<td class="${cellClass('num', row.isPriced ? '' : 'dim')}"${unpricedTitle(row)}>${shown}</td>`;
}

/* A dispatched task cannot have consumed zero input or output tokens: a stored
   zero there is the producer's "not collected", so it is shown as unknown. A
   zero cache read is real, and stays a zero. */
function tokenCell(row, key) {
  const value = row[key];
  const missing = value === null || value === undefined || (value === 0 && key !== 'cacheRead');
  return `<td class="${cellClass('num', missing ? 'dim' : '')}"${missing ? ` title="${esc(t('field.tokensMissing'))}"` : ''}>${missing ? DASH : compactNum(value)}</td>`;
}

/* Compact is the default: nine columns a human can scan. The rest of the
   ledger is one click away under "All fields", and every field is in the panel. */
const TASK_COLUMNS = [
  { key: 'task', label: 'col.task', type: 'text', compact: true,
    cell: (row) => `<td class="strong">${esc(row.task)}${warnMark(row.violationKinds)}</td>` },
  { key: 'taskNum', label: 'col.taskNum', type: 'text',
    cell: (row) => `<td class="mono dim">${esc(row.taskNum || DASH)}</td>` },
  { key: 'repo', label: 'col.repo', type: 'text', compact: true,
    cell: (row) => `<td class="dim">${esc(row.repo)}</td>` },
  { key: 'outcome', label: 'col.outcome', type: 'text', compact: true,
    cell: (row) => `<td>${outcomeBadge(row.outcome)}</td>` },
  { key: 'claim', label: 'col.claim', type: 'text', compact: true,
    cell: (row) => {
      const claim = row.claim || {};
      const marker = claim.specMarker;
      let glyph = '○';
      let glyphTitle = t('claim.notStarted');
      
      if (marker === '~') {
        glyph = '◐';
        glyphTitle = t('claim.inWork');
      } else if (marker === 'x') {
        glyph = '●';
        glyphTitle = t('claim.done');
      }
      
      const minutes = (typeof claim.minutesSinceStart === 'number')
        ? ` ${int(claim.minutesSinceStart)} мин`
        : '';
      
      const chips = [];
      if (claim.stale === true) {
        chips.push(`<span class="chip chip-red" style="font-size: 10px; padding: 1px 4px;">${esc(t('claim.noCommit'))}</span>`);
      }
      if (claim.orphan === true) {
        chips.push(`<span class="chip chip-red" style="font-size: 10px; padding: 1px 4px;">${esc(t('claim.orphan'))}</span>`);
      }
      
      const chipHtml = chips.length ? ` ${chips.join(' ')}` : '';
      const glyphColor = marker === '~' ? 'color: var(--blue);' : marker === 'x' ? 'color: var(--green);' : '';
      
      return `<td><span style="${glyphColor}" title="${esc(glyphTitle)}">${glyph}</span>${esc(minutes)}${chipHtml}</td>`;
    } },
  { key: 'mode', label: 'col.mode', type: 'text',
    cell: (row) => `<td class="dim">${esc(row.mode || DASH)}</td>` },
  { key: 'runtime', label: 'col.runtime', type: 'text',
    cell: (row) => `<td class="dim">${esc(row.runtime || DASH)}</td>` },
  { key: 'attempts', label: 'col.attempts', type: 'num',
    cell: (row) => `<td class="num">${int(row.attempts)}</td>` },
  { key: 'continuations', label: 'col.continuations', type: 'num',
    cell: (row) => `<td class="${cellClass('num', (row.continuations || 0) > 0 ? 'viol' : '')}">${int(row.continuations)}</td>` },
  { key: 'gateRounds', label: 'col.gateRounds', type: 'num',
    cell: (row) => `<td class="num">${int(row.gateRounds)}</td>` },
  /* Rubles first: this is the bill. Kiro credits are a different unit and get
     their own column, never a ruble sign. */
  { key: 'costRub', label: 'col.cost', type: 'num', compact: true,
    cell: (row) => {
      const costRub = row.costRub || 0;
      const creditsRub = (row.creditsEstimate && row.creditsEstimate.rub) || 0;
      const total = costRub + creditsRub;
      const hasEstimate = row.creditsEstimate && row.creditsEstimate.rub !== null;
      const hasReason = row.creditsEstimate && row.creditsEstimate.reason;
      
      let displayed = DASH;
      let cls = 'num dim';
      
      if (row.isPriced && hasEstimate) {
        // Both known: show combined with ≈
        displayed = `≈ ${moneyCell(total)}`;
        cls = 'num';
      } else if (row.isPriced && !hasEstimate) {
        // Only measured known
        displayed = moneyCell(costRub);
        cls = 'num';
      } else if (!row.isPriced && hasEstimate) {
        // Only estimate known
        displayed = `≈ ${moneyCell(creditsRub)}`;
        cls = 'num estimate';
      }
      
      return `<td class="${cellClass(cls)} price-cell" data-key="${esc(row.key)}" tabindex="0">${displayed}</td>`;
    } },
  { key: 'costWorkRub', label: 'col.costWork', type: 'num',
    cell: (row) => rubCell(row, row.costWorkRub) },
  { key: 'costGateRub', label: 'col.costGate', type: 'num',
    cell: (row) => rubCell(row, row.costGateRub) },
  { key: 'credits', label: 'col.credits', type: 'num',
    cell: (row) => `<td class="${cellClass('num', row.credits === null ? 'dim' : '')}" title="${esc(creditsTitle(row))}">${row.credits === null ? DASH : num(row.credits, 2)}</td>` },
  { key: 'tokensIn', label: 'col.tokensIn', type: 'num',
    cell: (row) => tokenCell(row, 'tokensIn') },
  { key: 'tokensOut', label: 'col.tokensOut', type: 'num',
    cell: (row) => tokenCell(row, 'tokensOut') },
  { key: 'cacheRead', label: 'col.cache', type: 'num',
    cell: (row) => tokenCell(row, 'cacheRead') },
  { key: 'workMinutesMax', label: 'col.workMax', type: 'num', compact: false, title: 'col.workMaxTitle',
    cell: (row) => {
      const value = row.workMinutesMax;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="${cellClass('num', value > 30 ? 'viol' : '')}">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'minutesToFirstGate', label: 'col.toGate', type: 'num', compact: false,
    cell: (row) => {
      const value = row.minutesToFirstGate;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="${cellClass('num', value > 90 ? 'viol' : '')}" title="Время от создания задачи до первого гейта">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'fixRounds', label: 'col.fixRounds', type: 'num', compact: false,
    cell: (row) => `<td class="num">${int(row.fixRounds)}</td>` },
  { key: 'minutesTotal', label: 'col.total', type: 'num', title: 'col.totalTitle',
    cell: (row) => {
      const value = row.minutesTotal;
      if (value === null || value === undefined) return `<td class="num dim">${DASH}</td>`;
      const hours = value >= 60 ? ` (${num(value / 60, 1)} ${t('unit.hour')})` : '';
      return `<td class="num">${num(value, 1)} ${t('unit.min')}${hours}</td>`;
    } },
  { key: 'finalVerdict', label: 'col.verdict', type: 'text', compact: false,
    cell: (row) => `<td>${verdictText(row.finalVerdict)}</td>` },
  { key: 'createdAtParsed', label: 'col.created', type: 'text', compact: true,
    cell: (row) => `<td class="mono dim">${shortTime(row.createdAtParsed)}</td>` },
];

function visibleColumns() {
  return state.density === 'full' ? TASK_COLUMNS : TASK_COLUMNS.filter((column) => column.compact);
}

function outcomeBadge(outcome) {
  const status = { merged: 'green', closed: 'neutral', active: 'blue', open: 'yellow' }[outcome] || 'neutral';
  return `<span class="chip chip-${status}">${esc(outcome || 'unknown')}</span>`;
}

function verdictText(verdict) {
  if (!verdict) return `<span class="dim">${DASH}</span>`;
  const status = verdict === 'APPROVED' ? 'green' : verdict === 'CHANGES REQUESTED' ? 'red' : 'neutral';
  return `<span class="chip chip-${status}">${esc(verdict)}</span>`;
}

function filteredRows() {
  const f = state.filters;
  const query = f.q.trim().toLowerCase();
  const minMax = f.minMax === '' ? null : Number(f.minMax);
  const maxMax = f.maxMax === '' ? null : Number(f.maxMax);
  return state.data.ledger.filter((row) => {
    if (f.repo && row.repo !== f.repo) return false;
    if (f.spec && row.specName !== f.spec) return false;
    if (f.outcome && row.outcome !== f.outcome) return false;
    if (f.mode && row.mode !== f.mode) return false;
    if (f.runtime && row.runtime !== f.runtime) return false;
    if (minMax !== null && !(row.workMinutesMax !== null && row.workMinutesMax >= minMax)) return false;
    if (maxMax !== null && !(row.workMinutesMax !== null && row.workMinutesMax <= maxMax)) return false;
    if (query) {
      const haystack = [row.key, row.task, row.taskNum, row.spec, row.agent, row.model, row.runId, row.parent]
        .filter(Boolean).join(' ').toLowerCase();
      if (!haystack.includes(query)) return false;
    }
    return true;
  });
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  return [...rows].sort((a, b) => {
    const av = a[key];
    const bv = b[key];
    const aMissing = av === null || av === undefined || av === '';
    const bMissing = bv === null || bv === undefined || bv === '';
    if (aMissing && bMissing) return 0;
    if (aMissing) return 1;
    if (bMissing) return -1;
    if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * dir;
    return String(av).localeCompare(String(bv), undefined, { numeric: true }) * dir;
  });
}

function uniqueValues(key) {
  return [...new Set(state.data.ledger.map((row) => row[key]).filter((value) => value !== null && value !== ''))].sort();
}

function selectField(name, label, values) {
  const current = state.filters[name];
  return `<div class="field"><label for="f-${name}">${esc(label)}</label>
    <select id="f-${name}" data-filter="${name}">
      <option value="">${esc(t('filter.all'))}</option>
      ${values.map((value) => `<option value="${esc(value)}"${value === current ? ' selected' : ''}>${esc(value)}</option>`).join('')}
    </select></div>`;
}

function onFilterInput(event) {
  const input = event.target.closest('[data-filter]');
  if (!input) return;
  state.filters[input.dataset.filter] = input.value;
  renderTaskTable();
}

function renderTasks() {
  if (!state.data) return;
  renderTaskFilters();
  renderTaskTable();
}

function renderTaskFilters() {
  const repoValues = uniqueValues('repo');
  const outcomeValues = uniqueValues('outcome');
  const modeValues = uniqueValues('mode');
  const runtimeValues = uniqueValues('runtime');
  const specValues = uniqueValues('specName');
  /* A select with no values is a dead control; the ledger simply has no such field filled. */
  $('task-filters').innerHTML = [
    `<div class="field grow"><label for="f-q">${esc(t('filter.search'))}</label><input id="f-q" data-filter="q" type="search" placeholder="${esc(t('filter.searchHint'))}" value="${esc(state.filters.q)}"></div>`,
    repoValues.length > 1 ? selectField('repo', t('filter.repo'), repoValues) : '',
    specValues.length ? selectField('spec', t('filter.spec'), specValues) : '',
    outcomeValues.length > 1 ? selectField('outcome', t('filter.outcome'), outcomeValues) : '',
    modeValues.length ? selectField('mode', t('filter.mode'), modeValues) : '',
    runtimeValues.length > 1 ? selectField('runtime', t('filter.runtime'), runtimeValues) : '',
    `<div class="field"><label for="f-minMax">${esc(t('filter.workMin'))}</label><input id="f-minMax" data-filter="minMax" type="number" step="1" min="0" value="${esc(state.filters.minMax)}"></div>`,
    `<div class="field"><label for="f-maxMax">${esc(t('filter.workMax'))}</label><input id="f-maxMax" data-filter="maxMax" type="number" step="1" min="0" value="${esc(state.filters.maxMax)}"></div>`,
    `<button type="button" class="btn reset" data-reset>${esc(t('filter.reset'))}</button>`,
  ].join('');
}

function renderTaskTable() {
  const wrap = $('task-table-wrap');
  const columns = visibleColumns();
  const rows = sortRows(filteredRows());
  const total = state.data.ledger.length;
  const violating = rows.filter((row) => (row.violationKinds || []).length).length;
  $('task-count').innerHTML = t('tasks.count', {
    shown: `<span class="mono">${rows.length}</span>`,
    total,
    violating: `<span class="mono">${violating}</span>`,
  });

  const head = columns.map((column) => {
    const active = state.sort.key === column.key;
    const arrow = active ? `<span class="arrow">${state.sort.dir === 1 ? '\u25b2' : '\u25bc'}</span>` : '';
    const label = t(column.label);
    // A column may explain what it measures; the sort hint then follows it.
    // What the column measures, when it needs saying; otherwise the sort hint alone.
    const tip = column.title ? t(column.title) : t('tasks.sortBy', { label });
    return `<th class="sortable ${column.type === 'num' ? 'num' : ''}" data-sort="${column.key}" data-type="${column.type}"
      title="${esc(tip)}">${esc(label)}${arrow}</th>`;
  }).join('');

  const body = rows.length
    ? rows.map((row) => {
      const cells = columns.map((column) => column.cell(row)).join('');
      const selected = state.selected === row.key ? ' selected' : '';
      return `<tr data-key="${esc(row.key)}" tabindex="0" class="${selected.trim()}">${cells}</tr>`;
    }).join('')
    : `<tr><td colspan="${columns.length}" class="empty-cell">${esc(t('tasks.empty'))}</td></tr>`;

  wrap.innerHTML = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;

  if (state.selected) {
    const stillThere = rows.some((row) => row.key === state.selected);
    if (!stillThere) closeTask();
  }
}

/* ------------------------------------------------------------------ */
/* task side panel                                                     */
/* ------------------------------------------------------------------ */

const PANEL_GROUPS = [
  ['group.identity', ['key', 'repo', 'task', 'taskNum', 'spec', 'base', 'baseCommit', 'mergeHead', 'runId', 'parent', 'outcome', 'mode']],
  ['group.rounds', ['attempts', 'continuations', 'workFailed', 'workWithExit', 'gateRounds', 'fixRounds', 'deepGates', 'finalVerdict']],
  ['group.time', ['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax', 'tzUnknown']],
  ['group.cost', ['costRub', 'costWorkRub', 'costGateRoutineRub', 'costGateDeepRub', 'costCoverage', 'costUnfiltered', 'costForeign']],
  ['group.tokens', ['tokensIn', 'tokensOut', 'cacheRead']],
  ['group.credits', ['credits', 'creditsWork', 'creditsGate', 'creditCap', 'overCap']],
  ['group.runtime', ['runtime', 'model', 'agent', 'effort', 'createdAt']],
];

const MINUTE_KEYS = new Set(['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax']);
const RUB_KEYS = new Set(['costRub', 'costWorkRub', 'costGateRoutineRub', 'costGateDeepRub']);
const CREDIT_KEYS = new Set(['credits', 'creditsWork', 'creditsGate', 'creditCap']);
const TOKEN_KEYS = new Set(['tokensIn', 'tokensOut', 'cacheRead']);

function fieldViolation(key, row) {
  if (key === 'workMinutesMax') return (row.workMinutesMax || 0) > 30;
  if (key === 'continuations') return (row.continuations || 0) > 0;
  if (key === 'minutesToFirstGate') return (row.minutesToFirstGate || 0) > 90;
  if (key === 'costRub') return row.costReported !== null && !row.isPriced;
  return false;
}

function coverageText(row) {
  const priced = row.costPriced;
  const unpriced = row.costUnpriced;
  if (priced === null && unpriced === null) {
    return { html: DASH, missing: true, title: t('value.notPriced') };
  }
  const known = (priced || 0) + (unpriced || 0);
  const html = t('field.costCoverageValue', { priced: int(priced || 0), total: int(known) });
  return { html, title: t('value.notPriced') };
}

function fieldValue(key, row) {
  if (key === 'costCoverage') return coverageText(row);
  const value = row[key];
  if (value === null || value === undefined || value === '') {
    const missingTitle = RUB_KEYS.has(key) || TOKEN_KEYS.has(key) ? t('value.notPriced') : t('field.missing');
    return { html: DASH, missing: true, title: missingTitle };
  }
  if (typeof value === 'boolean') return { html: value ? t('bool.yes') : t('bool.no') };
  if (MINUTE_KEYS.has(key)) return { html: `${num(value, 1)} ${t('unit.min')}` };
  if (RUB_KEYS.has(key)) return { html: moneyExact(value), title: t('field.creditsTitle') };
  /* Kiro credits are not rubles and never borrow the ruble sign. */
  if (CREDIT_KEYS.has(key)) return { html: `${num(value, 3)} ${t('unit.credits')}` };
  if (TOKEN_KEYS.has(key)) {
    if (value === 0 && key !== 'cacheRead') {
      return { html: DASH, missing: true, title: t('field.tokensMissing') };
    }
    return { html: exactNum(value) };
  }
  if (key === 'createdAt' || key === 'createdAtParsed') return { html: shortTime(value) };
  if (key === 'outcome') return { html: outcomeBadge(value) };
  if (key === 'finalVerdict') return { html: verdictText(value) };
  return { html: esc(value) };
}

function openTask(key) {
  const row = state.data.ledger.find((item) => item.key === key);
  if (!row) return;
  state.selected = key;
  document.querySelectorAll('#task-table-wrap tr[data-key]').forEach((tr) => {
    tr.classList.toggle('selected', tr.dataset.key === key);
  });
  history.replaceState(null, '', `#tasks/${encodeURIComponent(key)}`);

  const panel = $('task-panel');
  const kinds = row.violationKinds || [];
  const chips = [
    outcomeBadge(row.outcome),
    ...kinds.map((kind) => chip('red', kindLabel(kind), kind)),
    row.tzUnknown ? chip('yellow', t('panel.tzUnknown')) : '',
    row.overCap ? chip('red', t('panel.overCap')) : '',
    /* Rubles were counted but the model was unknown, so the work/gate split is
       a best effort and the task says so instead of looking exact. */
    (row.costUnfiltered || 0) > 0
      ? chip('yellow', t('panel.unfilteredChip', { n: row.costUnfiltered }), t('panel.unfilteredTitle'))
      : '',
  ].filter(Boolean).join('');

  const groups = PANEL_GROUPS.map(([titleKey, keys]) => {
    const rowsHtml = keys.map((fieldKey) => {
      const value = fieldValue(fieldKey, row);
      const violating = fieldViolation(fieldKey, row);
      const cls = ['v', value.missing ? 'missing' : '', violating ? 'viol' : ''].filter(Boolean).join(' ');
      return `<div class="k" title="${esc(fieldKey)}">${esc(fieldLabel(fieldKey))}</div>
        <div class="${cls}"${value.title ? ` title="${esc(value.title)}"` : ''}>${value.html}</div>`;
    }).join('');
    return `<h3 class="group">${esc(t(titleKey))}</h3><div class="kv">${rowsHtml}</div>`;
  }).join('');

  const violationNote = kinds.length
    ? `<p class="revert-note">${esc(t('panel.breaks', { kinds: kinds.map(kindLabel).join(', ') }))}</p>`
    : `<p class="caption">${esc(t('panel.noViolation'))}</p>`;

  const overheadNote = row.isPriced
    ? `<p class="caption dim">${esc(t('money.overheadExcluded'))}</p>`
    : '';

  panel.innerHTML = `
    <div class="panel-head">
      <h2>${esc(row.task)} <span class="mono dim">${esc(row.repo)}</span></h2>
      <button type="button" class="btn" id="panel-close">${esc(t('panel.close'))}</button>
    </div>
    <div class="chips">${chips}</div>
    ${violationNote}
    ${overheadNote}
    <p class="caption">${esc(t('panel.caption'))}</p>
    ${groups}`;

  panel.hidden = false;
  $('scrim').hidden = false;
  const close = $('panel-close');
  if (close) close.addEventListener('click', closeTask);
  panel.scrollTop = 0;
}

function hidePanel() {
  const panel = $('task-panel');
  if (panel.hidden) return;
  panel.hidden = true;
  $('scrim').hidden = true;
  state.selected = null;
  document.querySelectorAll('#task-table-wrap tr.selected').forEach((tr) => tr.classList.remove('selected'));
}

function closeTask() {
  if ($('task-panel').hidden) return;
  hidePanel();
  if (state.view === 'tasks') history.replaceState(null, '', '#tasks');
}

/* ------------------------------------------------------------------ */
/* rules                                                               */
/* ------------------------------------------------------------------ */

const VERDICT_CLASS = {
  keep: 'green',
  revert: 'red',
  gathering: 'blue',
  unmeasured: 'neutral',
  'awaiting-probe': 'yellow',
  unknown: 'neutral',
};

function ruleVerdict(rule, decision) {
  if (rule.status === 'reverted') return 'revert';
  if (decision && decision.verdict) return decision.verdict;
  if (rule.status === 'active') return 'gathering';
  if (rule.status === 'legacy') return 'unmeasured';
  if (rule.status === 'proposed') return 'awaiting-probe';
  return 'unknown';
}

function decisionFor(id) {
  const reviews = state.data.reviews;
  for (let index = reviews.length - 1; index >= 0; index -= 1) {
    const found = (reviews[index].decide || []).find((entry) => entry.id === id);
    if (found) return found;
  }
  return null;
}

function renderRules() {
  if (!state.data) return;
  const rules = state.data.rules;
  const counts = state.data.summary.violations.byRule;
  const byRule = new Map(counts.map((entry) => [entry.id, entry]));
  const latest = state.data.reviews[state.data.reviews.length - 1];

  const byStatus = {};
  rules.forEach((rule) => { byStatus[rule.status] = (byStatus[rule.status] || 0) + 1; });
  $('rules-count').textContent = t('rules.count', {
    n: rules.length,
    by: Object.keys(byStatus).sort().map((key) => `${byStatus[key]} ${key}`).join(' \u00b7 ') || DASH,
  }) + (latest ? t('rules.tailDecisions', { date: latest.date }) : t('rules.tailNone'));

  if (!rules.length) {
    $('rules-body').innerHTML = `<p class="empty-cell">${esc(t('rules.empty'))}</p>`;
    return;
  }

  const body = rules.map((rule) => {
    const decision = decisionFor(rule.id);
    const verdict = ruleVerdict(rule, decision);
    const reverted = verdict === 'revert';
    const before = decision && decision.before !== null && decision.before !== undefined ? String(decision.before) : DASH;
    const after = decision && decision.after !== null && decision.after !== undefined ? String(decision.after) : DASH;
    const ledgerCount = byRule.get(rule.id);
    const measured = ledgerCount
      ? (ledgerCount.computable ? t('rules.inLedger', { n: ledgerCount.count }) : t('rules.fromLedgerNa'))
      : '';
    const thresholds = rule.thresholds || {};
    const thresholdText = [
      thresholds.min_tasks !== undefined ? `min_tasks ${thresholds.min_tasks}` : '',
      thresholds.min_drop !== undefined ? `min_drop ${thresholds.min_drop}` : '',
      thresholds.max_fix_rise !== undefined ? `max_fix_rise ${thresholds.max_fix_rise}` : '',
    ].filter(Boolean).join(' \u00b7 ');

    return `<tr class="${reverted ? 'row-revert' : ''}">
      <td style="white-space:normal;max-width:340px">
        <div class="mono strong">${esc(rule.id)}</div>
        <div class="muted" style="font-size:11px">${esc(rule.text || '')}</div>
      </td>
      <td>${chip(rule.status === 'active' ? 'green' : rule.status === 'legacy' ? 'neutral' : rule.status === 'reverted' ? 'red' : 'yellow', rule.status || 'unknown')}</td>
      <td class="mono" style="font-size:10.5px">${esc(rule.metric || DASH)}${measured ? `<div class="dim">${esc(measured)}</div>` : ''}</td>
      <td class="num">${esc(before)} <span class="dim">\u2192</span> ${esc(after)}${decision && decision.tasks_after !== undefined ? `<div class="dim" style="font-size:10px">n=${esc(decision.tasks_after)}</div>` : ''}</td>
      <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}
        ${decision && decision.reason ? `<div class="dim" style="font-size:10.5px;white-space:normal;max-width:260px;margin-top:3px">${esc(decision.reason)}</div>` : ''}</td>
      <td class="num">${rule.costPerTaskMin === null ? DASH : `${num(rule.costPerTaskMin, 2)} ${esc(t('unit.rub'))}`}</td>
      <td class="dim mono" style="font-size:10px;white-space:normal;max-width:220px">${esc(rule.where || DASH)}${thresholdText ? `<div>${esc(thresholdText)}</div>` : ''}</td>
      <td>${reverted ? codeBlock(`harness-review.ps1 -Revoke ${rule.id} -Apply`) : ''}</td>
    </tr>`;
  }).join('');

  $('rules-body').innerHTML = `<table><thead><tr>
      <th>${esc(t('rules.colRule'))}</th><th>${esc(t('rules.colStatus'))}</th><th>${esc(t('rules.colMetric'))}</th>
      <th class="num">${esc(t('rules.colBeforeAfter'))}</th><th>${esc(t('rules.colVerdict'))}</th>
      <th class="num">${esc(t('rules.colCost'))}</th><th>${esc(t('rules.colWhere'))}</th><th>${esc(t('rules.colRevert'))}</th>
    </tr></thead><tbody>${body}</tbody></table>
    <p class="caption">${esc(t('rules.foot'))}</p>`;
}

/* ------------------------------------------------------------------ */
/* evals                                                               */
/* ------------------------------------------------------------------ */

function evalCommand(flags) {
  const suffix = flags ? ` ${flags}` : ' -Live -Record';
  return `powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1${suffix}`;
}

/* One button, one test. The server owns the cycle: dispatch, wait for the
   worker, judge, record. Modes, commands and Orca spaces live in "Advanced" so
   the panel stays a picker and a button. */
function evalArgv(mode, task) {
  const base = 'powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1';
  if (mode === 'control') return `${base} -Control`;
  if (mode === 'compare') return `${base} -Compare`;
  return `${base} -CheckResult -Task ${task || '<task>'} -Record`;
}

function renderEvalsRun(runs) {
  const host = $('evals-run');
  if (!host) return;
  const tasks = state.data.evalTasks || [];
  const canRun = state.data.allowRun === true && tasks.length > 0;
  const options = tasks.map((id) => `<option value="${esc(id)}">${esc(id)}</option>`).join('');

  host.innerHTML = `<div class="run-simple">
      <select class="run-task" aria-label="${esc(t('evals.pickTest'))}">${options}</select>
      ${canRun
        ? `<button type="button" class="btn run-main" id="evals-run-main">${esc(t('evals.runOne'))}</button>`
        : ''}
    </div>
    <p class="caption">${esc(canRun ? t('evals.runOneHint') : t('evals.runOff'))}</p>`;

  const button = $('evals-run-main');
  const select = host.querySelector('.run-task');
  if (button && select) {
    button.addEventListener('click', () => onRunClick(button, select.value));
  }
  const meta = $('evals-run-meta');
  if (meta) meta.textContent = t('evals.runMeta', { runs });
  renderEvalSpaces();
  renderEvalAdvanced(tasks);
}

/* What a run leaves in Orca, inside the Advanced section: a task whose worktree
   still exists can be closed once its result is judged. */
function renderEvalSpaces() {
  const host = $('evals-spaces');
  if (!host) return;
  const spaces = state.data.orcaSpaces;
  if (!Array.isArray(spaces)) {
    host.innerHTML = `<p class="caption warn-line">${esc(t('evals.spacesStale'))}</p>`;
    return;
  }
  const open = spaces.filter((space) => space.status !== 'closed' || space.exists);
  if (!open.length) {
    host.innerHTML = `<p class="caption">${esc(t('evals.spacesEmpty'))}</p>`;
    return;
  }
  const canRun = state.data.allowRun === true;
  host.innerHTML = `<table class="spaces-table"><tbody>
    ${open.map((space) => `<tr class="${space.exists ? 'space-live' : ''}">
      <td class="mono strong">${esc(space.task || space.key)}</td>
      <td>${chip(space.status === 'closed' ? 'neutral' : 'blue', space.status || '?')}</td>
      <td class="mono dim" style="white-space:normal;max-width:380px">${esc(space.path || DASH)}${space.exists ? '' : ` <span class="dim">(${esc(t('evals.spaceGone'))})</span>`}</td>
      <td class="num">${canRun && space.status !== 'closed'
        ? `<button type="button" class="btn space-close" data-task="${esc(space.task)}">${esc(t('evals.spaceClose'))}</button>`
        : ''}</td>
    </tr>`).join('')}
    </tbody></table>`;
  host.querySelectorAll('.space-close').forEach((button) => {
    button.addEventListener('click', () => runEval('close', button.dataset.task, false, button));
  });
}

/* The old modes, kept as copyable commands for the terminal. */
function renderEvalAdvanced(tasks) {
  const host = $('evals-advanced');
  if (!host) return;
  const modes = [
    ['control', t('evals.advControl')],
    ['compare', t('evals.advCompare')],
    ['check', t('evals.advCheck')],
  ];
  host.innerHTML = modes.map(([mode, label]) => `<div class="run-row">
      <div class="run-label">${esc(label)}</div>
      <div class="run-actions">${codeBlock(evalArgv(mode, tasks[0]))}</div>
    </div>`).join('');
}

function onRunClick(button, task) {
  void runEval('run', task, true, button);
}

async function runEval(mode, task, record, button) {
  const result = $('evals-run-result');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = t('evals.runRunning');
  if (result) {
    result.hidden = false;
    result.dataset.state = 'running';
    result.textContent = t('evals.runRunning');
  }
  const started = Date.now();
  try {
    const response = await fetch('/api/eval-run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, task, record }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    /* The run is a background job: the request only starts it, so a reload or a
       dropped connection cannot lose the result or kill the run. */
    const job = await pollEvalJob(body.jobId, started);
    if (result) {
      result.dataset.state = job.ok ? 'ok' : 'fail';
      const head = t('evals.runArgv', {
        argv: (job.argv || []).join(' '), sec: job.seconds || 0, code: job.code ?? '—',
      });
      const note = job.writes && job.ok ? `\n\n${t('evals.runWrote')}` : '';
      /* "worktree is gone" is the runner's way of saying the Orca record points at
         a directory that no longer exists: the run has nothing to judge. Say what
         to do instead of leaving the raw line as the answer. */
      const gone = /worktree is gone/i.test(job.output || '')
        ? `\n\n${t('evals.worktreeGone')}` : '';
      result.textContent = `${head}${note}${gone}\n\n${job.output || t('evals.runNoOutput')}`.trim();
    }
  } catch (error) {
    if (result) {
      result.dataset.state = 'fail';
      result.textContent = t('evals.runFailed', { msg: error.message });
    }
  } finally {
    button.disabled = false;
    button.textContent = label;
    if (state.data) {
      await loadData();
      noteSpaceOutcome(mode, task);
    }
  }
}

/* "Запустил — и ничего не появилось" is the question a Live run must answer by
   itself: name the Orca space of that task and its state after the run. */
function noteSpaceOutcome(mode, task) {
  const result = $('evals-run-result');
  if (!result || !task) return;
  const spaces = state.data.orcaSpaces;
  if (!Array.isArray(spaces)) {
    result.textContent += `\n\n${t('evals.spacesStale')}`;
    return;
  }
  const space = spaces.find((item) => item.task === task);
  if (mode === 'close') {
    result.textContent += `\n\n${space && space.status === 'closed'
      ? t('evals.spaceClosedNote', { task })
      : t('evals.spaceStillOpen', { task })}`;
    return;
  }
  if (mode !== 'live') return;
  result.textContent += `\n\n${space
    ? t('evals.spaceAfter', { key: space.key, status: space.status, path: space.path || DASH })
    : t('evals.spaceAfterNone', { task })}`;
}

/* Job frames from /api/events. `waiters` holds the jobs this panel started;
   `early` keeps the latest frame of an id nobody waits for yet, because the
   frame can beat the POST response. Another tab's ids just age out of it. */
const evalJobs = { waiters: new Map(), early: new Map() };

function onJobFrame(payload) {
  const id = payload && payload.id;
  if (!id) return;
  const waiter = evalJobs.waiters.get(id);
  if (!waiter) {
    evalJobs.early.set(id, payload);
    if (evalJobs.early.size > 20) evalJobs.early.delete(evalJobs.early.keys().next().value);
    return;
  }
  if (payload.state === 'started') { waiter.touch(); return; } // already shown as running
  /* output_tail is absent on started and "" for a run that printed nothing. */
  waiter.finish({
    state: 'done', ok: payload.ok === true, code: payload.exitCode,
    cancelled: payload.state === 'cancelled',
    output: typeof payload.output_tail === 'string' ? payload.output_tail : '',
  });
}

/* One GET at the start for what the frame does not carry (argv, writes); the
   end of the job arrives as a frame, so nothing polls while it runs. */
function waitEvalJob(jobId, started) {
  const result = $('evals-run-result');
  return new Promise((resolve, reject) => {
    let info = {};
    let grace = null;
    const ticker = setInterval(() => {
      if (!result) return;
      const seconds = Math.round((Date.now() - started) / 1000);
      result.textContent = `${t('evals.runRunning')} ${seconds} ${t('evals.runSeconds')}`;
    }, 1000);
    const settle = (fn, value) => {
      clearInterval(ticker);
      clearTimeout(grace);
      evalJobs.waiters.delete(jobId);
      fn(value);
    };
    /* A lost final frame must not hang the panel: with no frame for the grace
       period, one GET reads the job, and a finished record settles it with the
       full output. A job still running is checked again after another period. */
    const armGrace = () => {
      if (!evalJobs.waiters.has(jobId)) return;
      clearTimeout(grace);
      grace = setTimeout(async () => {
        try {
          const response = await fetch(`/api/eval-job/${jobId}`, { cache: 'no-store' });
          const job = await response.json();
          if (response.status === 404) throw new Error(t('evals.runLost'));
          if (!response.ok) throw new Error(job.error || `HTTP ${response.status}`);
          if (job.state === 'done') settle(resolve, job);
          else armGrace();
        } catch (error) {
          settle(reject, error);
        }
      }, JOB_FRAME_GRACE_MS);
    };
    evalJobs.waiters.set(jobId, {
      touch: armGrace,
      finish: (frame) => settle(resolve, {
        ...info, ...frame, seconds: Math.round((Date.now() - started) / 100) / 10,
      }),
    });
    fetch(`/api/eval-job/${jobId}`, { cache: 'no-store' })
      .then(async (response) => {
        const job = await response.json();
        if (response.status === 404) throw new Error(t('evals.runLost'));
        if (!response.ok) throw new Error(job.error || `HTTP ${response.status}`);
        info = { argv: job.argv, writes: job.writes };
        if (job.state === 'done') { settle(resolve, job); return; }
        armGrace();
        const early = evalJobs.early.get(jobId);
        evalJobs.early.delete(jobId);
        if (early) onJobFrame(early);
      })
      .catch((error) => settle(reject, error));
  });
}

async function pollEvalJob(jobId, started) {
  const result = $('evals-run-result');
  const stop = $('evals-run-stop');
  if (stop) {
    stop.hidden = false;
    stop.onclick = () => {
      stop.disabled = true;
      void fetch(`/api/eval-job/${jobId}/cancel`, { method: 'POST' });
    };
  }
  try {
    if (TRANSPORT !== 'poll') return await waitEvalJob(jobId, started);
    for (;;) {
      const response = await fetch(`/api/eval-job/${jobId}`, { cache: 'no-store' });
      const job = await response.json();
      /* Jobs live in memory: a server restart loses the id, and a page that keeps
         polling forever looks like a hang. Say so instead. */
      if (response.status === 404) throw new Error(t('evals.runLost'));
      if (!response.ok) throw new Error(job.error || `HTTP ${response.status}`);
      if (job.state === 'done') return job;
      if (result) {
        const seconds = Math.round((Date.now() - started) / 1000);
        result.textContent = `${t('evals.runRunning')} ${seconds} ${t('evals.runSeconds')}`;
      }
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
  } finally {
    if (stop) {
      stop.hidden = true;
      stop.disabled = false;
      stop.onclick = null;
    }
  }
}

function renderEvals() {
  if (!state.data) return;
  const evals = state.data.evals;
  const meta = $('evals-meta');
  const body = $('evals-body');
  const sources = state.data.sources || {};
  renderEvalsRun(evals.length ? new Set(evals.map((row) => row.run)).size : 0);

  if (!evals.length) {
    meta.textContent = t('evals.noRuns');
    body.innerHTML = `<div class="empty-state">
      <h3>${esc(t('evals.emptyTitle'))}</h3>
      <p>${esc(t('evals.emptyBody', { file: sources.evals || 'evals.jsonl' }))}</p>
      <p>${esc(t('evals.emptyStep'))}</p>
      ${codeBlock(evalCommand('-Live -Record'))}
      <p class="caption">${esc(t('evals.emptyFoot'))}</p>
    </div>`;
    return;
  }

  const runInfo = new Map();
  evals.forEach((row) => {
    const at = row.atParsed || '';
    if (!runInfo.has(row.run)) {
      runInfo.set(row.run, { id: row.run, at, pass: 0, fail: 0, total: 0 });
    }
    const info = runInfo.get(row.run);
    info.total += 1;
    if (at && (!info.at || at < info.at)) info.at = at;
    if (row.result === 'pass') info.pass += 1;
    else if (row.result === 'fail') info.fail += 1;
  });
  const runs = [...runInfo.values()].sort((a, b) => (a.at || '').localeCompare(b.at || '') || a.id.localeCompare(b.id));
  /* -Live only dispatches: it writes nothing to evals.jsonl, so a dispatched task
     has no column and used to vanish from this table. An open Orca space is the
     record of that dispatch, so it becomes a row. */
  const dispatched = new Map();
  (state.data.orcaSpaces || []).forEach((space) => {
    if (space.status !== 'closed' && space.task) dispatched.set(space.task, space);
  });
  const tasks = [...new Set([...evals.map((row) => row.task), ...dispatched.keys()])]
    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

  const cellKey = (run, task) => `${run}\u0000${task}`;
  const cells = new Map();
  evals.forEach((row) => cells.set(cellKey(row.run, row.task), row));

  const regressions = [];
  const regressionCells = new Set();
  tasks.forEach((task) => {
    let previous = null;
    runs.forEach((run) => {
      const cell = cells.get(cellKey(run.id, task));
      if (!cell) return;
      if (previous && previous.result === 'pass' && cell.result === 'fail') {
        regressionCells.add(cellKey(run.id, task));
        regressions.push({ task, run: run.id, minutes: cell.minutes, credits: cell.credits, at: cell.atParsed });
      }
      previous = cell;
    });
  });

  meta.innerHTML = t('evals.meta', {
    runs: runs.length,
    rows: evals.length,
    tasks: tasks.length,
    reg: regressions.length
      ? `<span class="regression">${esc(t('evals.regressions', { n: regressions.length }))}</span>`
      : esc(t('evals.noRegressions')),
  });

  const head = `<th>${esc(t('evals.colTask'))}</th>` + runs.map((run) => {
    const rate = run.total ? Math.round((100 * run.pass) / run.total) : 0;
    return `<th class="run">${esc(run.id)}<span class="run-date">${esc(shortTime(run.at))} \u00b7 ${esc(t('evals.passRate', { n: rate }))}</span></th>`;
  }).join('') + (dispatched.size
    ? `<th class="run">${esc(t('evals.colDispatched'))}<span class="run-date">${esc(t('evals.colDispatchedSub'))}</span></th>`
    : '');

  const rows = tasks.map((task) => {
    const cellsHtml = runs.map((run) => {
      const cell = cells.get(cellKey(run.id, task));
      if (!cell) return `<td class="dim">${DASH}</td>`;
      const key = cellKey(run.id, task);
      const isRegression = regressionCells.has(key);
      const cls = isRegression ? 'cell-regression' : cell.result === 'pass' ? 'cell-pass' : 'cell-fail';
      const title = t('evals.cellTitle', {
        task,
        run: run.id,
        result: cell.result,
        minutes: cell.minutes !== null ? `${num(cell.minutes, 1)} ${t('unit.min')}` : t('evals.minutesMissing'),
        credits: cell.credits !== null ? `, ${money(cell.credits)}` : '',
        regression: isRegression ? t('evals.regressionNote') : '',
      });
      return `<td class="${cls}" title="${esc(title)}"><span class="eval-pill">${isRegression ? '\u25bc ' : ''}${esc(cell.result || '?')}<span class="mins">${num(cell.minutes, 1)}m</span></span></td>`;
    }).join('');
    const space = dispatched.get(task);
    /* A record whose worktree is gone cannot be judged: the runner would fail with
       "worktree is gone", so the table says it first instead of offering a button. */
    const dispatchCell = dispatched.size
      ? `<td class="dispatch-cell">${space
        ? (space.exists
          ? `<span class="chip chip-blue">${esc(t('evals.dispatched'))}</span>
             <button type="button" class="btn judge-btn" data-judge="${esc(task)}">${esc(t('evals.judge'))}</button>`
          : `<span class="chip chip-yellow">${esc(t('evals.dispatchLost'))}</span>`)
        : '<span class="dim">\u2014</span>'}</td>`
      : '';
    return `<tr><td class="task-name mono">${esc(task)}</td>${cellsHtml}${dispatchCell}</tr>`;
  }).join('');

  body.innerHTML = `<div class="table-wrap"><table class="matrix"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    ${dispatched.size ? `<p class="caption">${esc(t('evals.dispatchHint'))}</p>` : ''}
    <div class="legend" style="margin-top:8px">
      <span><i class="swatch" style="background:#3fbf8f"></i>${esc(t('evals.legendPass'))}</span>
      <span><i class="swatch" style="background:#e35b5f"></i>${esc(t('evals.legendFail'))}</span>
      <span><i class="swatch" style="background:#6b333b"></i>${esc(t('evals.legendRegression'))}</span>
    </div>
    ${regressions.length ? `<h3 style="margin-top:14px">${esc(t('evals.regressionsHead'))}</h3><table><thead><tr>
        <th>${esc(t('evals.colTask'))}</th><th>${esc(t('evals.colRun'))}</th>
        <th class="num">${esc(t('evals.colMinutes'))}</th><th class="num">${esc(t('evals.colCredits'))}</th>
      </tr></thead><tbody>
      ${regressions.map((item) => `<tr><td class="mono">${esc(item.task)}</td><td class="mono">${esc(item.run)}</td>
        <td class="num">${num(item.minutes, 1)}</td><td class="num">${moneyCell(item.credits)}</td></tr>`).join('')}
      </tbody></table>` : ''}`;

  body.querySelectorAll('.judge-btn').forEach((button) => {
    button.addEventListener('click', () => runEval('check', button.dataset.judge, true, button));
  });
}

/* ------------------------------------------------------------------ */
/* review                                                              */
/* ------------------------------------------------------------------ */

function reviewCommand() {
  const sources = (state.data && state.data.sources) || {};
  const ledger = sources.ledger || '';
  const stateDir = ledger.replace(/[\\/][^\\/]+$/, '');
  const opencode = stateDir.replace(/[\\/][^\\/]+$/, '');
  const script = opencode ? `${opencode}\\scripts\\harness-review.ps1` : 'harness-review.ps1';
  return `powershell -File ${script}`;
}

function derivedActions() {
  const actions = [];
  const rules = state.data.rules;
  const summary = state.data.summary;
  const legacy = rules.filter((rule) => rule.status === 'legacy').length;
  const proposed = rules.filter((rule) => rule.status === 'proposed').length;
  const active = rules.filter((rule) => rule.status === 'active').length;
  if (legacy) actions.push(t('action.legacy', { n: legacy }));
  if (proposed) actions.push(t('action.proposed', { n: proposed }));
  if (!active) actions.push(t('action.noActive'));
  if (summary.evals.runs === 0) actions.push(t('action.noEvals'));
  if (summary.workP90.status === 'red') actions.push(t('action.workRed', { value: num(summary.workP90.value, 1) }));
  if (summary.fixShare.status === 'red') actions.push(t('action.fixRed', { value: num(summary.fixShare.value, 1) }));
  return actions;
}

function renderReview() {
  if (!state.data) return;
  const host = $('review-body');
  const reviews = state.data.reviews;

  if (!reviews.length) {
    host.innerHTML = `<div class="panel empty-state">
      <h3>${esc(t('review.emptyTitle'))}</h3>
      <p>${esc(t('review.emptyBody'))}</p>
      ${codeBlock(reviewCommand())}
      <p class="caption">${esc(t('review.emptyFoot', { dir: state.data.sources.reviews }))}</p>
    </div>`;
    return;
  }

  const review = reviews[reviews.length - 1];
  const history = review.history || {};
  const parsed = review.parsed || null;
  const live = state.data.summary;
  const evals = review.evals || {};

  const stats = [
    [t('review.statMerged'), int(history.merged)],
    [t('review.statWorkP90'), `${num(history.workP90, 0)} ${t('unit.min')}`],
    [t('review.statFix'), `${num(history.fixShare, 0)}%`],
    [t('review.statViol'), int(history.violations)],
  ].map(([label, value]) => `<div class="stat"><div class="k">${esc(label)}</div><div class="v">${value}</div></div>`).join('');

  const propose = (review.propose || []).length
    ? `<ul>${review.propose.map((item) => `<li><span class="mono">${esc(item.rule || item.id || JSON.stringify(item))}</span>
        ${item.count !== undefined ? `<span class="dim">\u00b7 ${esc(t('review.occurrences', { n: item.count }))}</span>` : ''}</li>`).join('')}</ul>`
    : `<p class="nothing">${esc(t('review.nothingUncovered'))}</p>`;

  const decide = (review.decide || []).length
    ? `<div class="table-wrap"><table><thead><tr>
        <th>${esc(t('review.colRule'))}</th><th>${esc(t('review.colStatus'))}</th>
        <th class="num">${esc(t('review.colBeforeAfter'))}</th><th>${esc(t('review.colVerdict'))}</th>
        <th class="num">${esc(t('review.colNAfter'))}</th><th>${esc(t('review.colReason'))}</th>
      </tr></thead><tbody>
        ${review.decide.map((entry) => {
          const verdict = entry.verdict || 'unknown';
          const before = entry.before === null || entry.before === undefined ? DASH : esc(entry.before);
          const after = entry.after === null || entry.after === undefined ? DASH : esc(entry.after);
          return `<tr>
            <td class="mono strong">${esc(entry.id)}</td>
            <td class="dim">${esc(entry.status || DASH)}</td>
            <td class="num">${before} <span class="dim">\u2192</span> ${after}</td>
            <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}</td>
            <td class="num">${entry.tasks_after === undefined ? DASH : esc(entry.tasks_after)}</td>
            <td class="muted" style="white-space:normal;max-width:420px">${esc(entry.reason || '')}</td>
          </tr>`;
        }).join('')}
      </tbody></table></div>`
    : `<p class="nothing">${esc(t('review.noDecisions'))}</p>`;

  const revert = (review.revert || []).length
    ? `<ul>${review.revert.map((item) => {
      const id = item.id || item.rule || String(item);
      return `<li><span class="mono">${esc(id)}</span>${item.reason ? ` \u2014 ${esc(item.reason)}` : ''}
        ${codeBlock(`harness-review.ps1 -Revoke ${id} -Apply`)}</li>`;
    }).join('')}</ul>`
    : `<p class="nothing">${esc(t('review.nothingToRevert'))}</p>`;

  const regressions = (review.regressions || []).length
    ? `<div class="table-wrap"><table><thead><tr>
        <th>${esc(t('evals.colTask'))}</th><th>${esc(t('evals.colRun'))}</th>
        <th class="num">${esc(t('evals.colMinutes'))}</th><th class="num">${esc(t('evals.colCredits'))}</th>
      </tr></thead><tbody>
        ${review.regressions.map((item) => `<tr><td class="mono">${esc(item.task || DASH)}</td><td class="mono">${esc(item.run || DASH)}</td>
          <td class="num">${num(item.minutes, 1)}</td><td class="num">${moneyCell(item.credits)}</td></tr>`).join('')}
      </tbody></table></div>`
    : `<p class="nothing">${esc(t('review.noRegressions'))}</p>`;

  const actions = (parsed && parsed.nextActions && parsed.nextActions.length) ? parsed.nextActions : derivedActions();
  const actionsSource = (parsed && parsed.nextActions && parsed.nextActions.length)
    ? t('review.fromMarkdown') : t('review.derived');

  host.innerHTML = `
    <div class="panel">
      <div class="panel-head">
        <h2>${esc(t('review.latest', { date: review.date || t('review.undated') }))}</h2>
        <span class="muted mono">${esc(review.file)}${review.markdown ? ` + ${esc(review.markdown.file)}` : ''}</span>
      </div>
      <div class="review-grid">${stats}</div>
      <p class="caption">${parsed && parsed.historyLine
        ? esc(t('review.historyLine', { line: parsed.historyLine }))
        : esc(t('review.historyCaption'))}</p>
      <p class="caption">${esc(t('review.evalsAtReview', {
        runs: evals.runs ?? 0,
        rows: evals.rows ?? 0,
        liveRuns: live.evals.runs,
        liveRows: live.evals.rows,
      }))}</p>
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.propose'))} <span class="chip chip-neutral">${(review.propose || []).length}</span></h3>
      ${propose}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.decide'))} <span class="chip chip-neutral">${(review.decide || []).length}</span></h3>
      ${decide}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.revert'))} <span class="chip ${(review.revert || []).length ? 'chip-red' : 'chip-neutral'}">${(review.revert || []).length}</span></h3>
      ${revert}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.regressions'))} <span class="chip ${(review.regressions || []).length ? 'chip-red' : 'chip-neutral'}">${(review.regressions || []).length}</span></h3>
      ${regressions}
    </div>

    <div class="panel bucket">
      <h3>${esc(t('review.actions'))} <span class="chip chip-neutral">${esc(actionsSource)}</span></h3>
      <ol>${actions.map((action) => `<li>${esc(action)}</li>`).join('')}</ol>
      ${reviews.length > 1 ? `<p class="caption">${esc(t('review.moreFiles', { n: reviews.length, date: review.date }))}</p>` : ''}
    </div>`;
}

/* ------------------------------------------------------------------ */

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}

