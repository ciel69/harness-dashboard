'use strict';

/* Harness dashboard client. No frameworks, no external assets: charts are hand-built SVG. */

const SVG_NS = 'http://www.w3.org/2000/svg';

const state = {
  data: null,
  view: 'overview',
  grain: 'week',
  filters: { q: '', repo: '', outcome: '', mode: '', runtime: '', minMax: '', maxMax: '' },
  sort: { key: 'createdAtParsed', dir: -1 },
  selected: null,
  pendingTask: null,
  loading: false,
};

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ */
/* formatting helpers                                                  */
/* ------------------------------------------------------------------ */

const ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function esc(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ESCAPES[ch]);
}

function num(value, digits = 1) {
  if (value === null || value === undefined) return '\u2014';
  const n = Number(value);
  if (!Number.isFinite(n)) return '\u2014';
  return n.toFixed(digits);
}

function int(value) {
  if (value === null || value === undefined) return '\u2014';
  const n = Number(value);
  if (!Number.isFinite(n)) return '\u2014';
  return String(Math.round(n));
}

function cellClass(...parts) {
  return parts.filter(Boolean).join(' ');
}

function shortTime(isoValue) {
  if (!isoValue) return '\u2014';
  const text = String(isoValue);
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})T?(\d{2}:\d{2})?/);
  if (!match) return esc(text);
  return match[4] ? `${match[1]}-${match[2]}-${match[3]} ${match[4]}` : `${match[1]}-${match[2]}-${match[3]}`;
}

function chip(status, label, title) {
  return `<span class="chip chip-${esc(status || 'neutral')}"${title ? ` title="${esc(title)}"` : ''}>${esc(label)}</span>`;
}

function statusWord(status) {
  return { red: 'over limit', yellow: 'watch', green: 'within limit', unknown: 'no data', neutral: 'no limit' }[status] || 'unknown';
}

function warnMark(kinds) {
  if (!kinds || !kinds.length) return '';
  return `<svg class="warn-mark" width="10" height="10" viewBox="0 0 10 10" role="img" aria-label="violation" style="vertical-align:baseline;margin-left:4px"><title>${esc(kinds.join(', '))}</title><path d="M5 1 L9.4 9 L0.6 9 Z" fill="#e35b5f"/></svg>`;
}

function codeBlock(command) {
  return `<div class="code-block"><code>${esc(command)}</code>` +
    `<button type="button" class="copy-btn" data-copy="${esc(command)}">copy</button></div>`;
}

/* ------------------------------------------------------------------ */
/* boot                                                                */
/* ------------------------------------------------------------------ */

function init() {
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.addEventListener('click', () => setView(button.dataset.view));
  });
  $('refresh').addEventListener('click', () => loadData());
  $('chart-grain').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-grain]');
    if (!button) return;
    state.grain = button.dataset.grain;
    document.querySelectorAll('#chart-grain button').forEach((item) => {
      item.classList.toggle('on', item.dataset.grain === state.grain);
    });
    if (state.data) renderChart();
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
    const row = event.target.closest('tr[data-key]');
    if (row) openTask(row.dataset.key);
  });
  $('task-table-wrap').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    const row = event.target.closest('tr[data-key]');
    if (!row) return;
    event.preventDefault();
    openTask(row.dataset.key);
  });

  $('task-filters').addEventListener('input', onFilterInput);
  $('task-filters').addEventListener('change', onFilterInput);
  $('task-filters').addEventListener('click', (event) => {
    if (event.target.closest('[data-reset]')) {
      state.filters = { q: '', repo: '', outcome: '', mode: '', runtime: '', minMax: '', maxMax: '' };
      renderTasks();
    }
  });

  $('scrim').addEventListener('click', closeTask);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeTask();
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    const text = button.getAttribute('data-copy') || '';
    try {
      await navigator.clipboard.writeText(text);
      flash(button, 'copied');
    } catch (err) {
      const code = button.parentElement && button.parentElement.querySelector('code');
      if (code) {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        flash(button, 'selected');
      }
    }
  });

  let resizeTimer = null;
  window.addEventListener('resize', () => {
    if (!state.data) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { renderChart(); renderViolationChart(); }, 120);
  });

  const initial = (location.hash || '').replace('#', '');
  const [initialView, ...rest] = initial.split('/');
  if (initialView === 'tasks' && rest.length) {
    state.pendingTask = decodeURIComponent(rest.join('/'));
  }
  setView(['overview', 'tasks', 'rules', 'evals', 'review'].includes(initialView) ? initialView : 'overview', false);
  loadData();
}

function flash(button, text) {
  const original = button.textContent;
  button.textContent = text;
  setTimeout(() => { button.textContent = original; }, 1100);
}

function setView(view, push = true) {
  state.view = view;
  document.querySelectorAll('.tabs button').forEach((button) => {
    button.setAttribute('aria-selected', String(button.dataset.view === view));
  });
  document.querySelectorAll('.view').forEach((section) => {
    section.hidden = section.id !== `view-${view}`;
  });
  if (view !== 'tasks') hidePanel();
  if (push) history.replaceState(null, '', `#${view}`);
  if (view === 'overview' && state.data) {
    renderChart();
    renderViolationChart();
  }
}

async function loadData() {
  if (state.loading) return;
  state.loading = true;
  setStatusDot('loading');
  try {
    const response = await fetch('/api/state', { cache: 'no-store' });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    state.data = body;
    hideBanner('error-banner');
    setStatusDot('ok');
    renderAll();
  } catch (error) {
    setStatusDot('error');
    showBanner('error-banner', `Cannot load /api/state: ${error.message}`);
  } finally {
    state.loading = false;
  }
}

function setStatusDot(status) {
  const dot = $('status-dot');
  dot.dataset.status = status;
  dot.title = { ok: 'server ok', error: 'request failed', loading: 'loading', unknown: 'unknown' }[status] || status;
}

function showBanner(id, text) {
  const banner = $(id);
  banner.textContent = text;
  banner.hidden = false;
}

function hideBanner(id) {
  $(id).hidden = true;
}

/* ------------------------------------------------------------------ */
/* render orchestration                                                */
/* ------------------------------------------------------------------ */

function renderAll() {
  const data = state.data;
  $('generated').textContent = `generated ${shortTime(data.generatedAt)}Z`;
  const sources = data.sources || {};
  $('source-hint').textContent =
    `${data.ledger.length} ledger rows \u00b7 ${data.rules.length} rules \u00b7 ` +
    `${data.reviews.length} review(s) \u00b7 evals ${sources.evalsPresent ? 'present' : 'missing (empty state)'}`;
  $('source-hint').title = sources.ledger || '';

  if (data.warnings && data.warnings.length) {
    const head = data.warnings.slice(0, 4).join('\n');
    const more = data.warnings.length > 4 ? `\n\u2026 ${data.warnings.length - 4} more` : '';
    showBanner('warn-banner', `Source warnings (${data.warnings.length}):\n${head}${more}`);
  } else {
    hideBanner('warn-banner');
  }

  renderOverview();
  renderTasks();
  renderRules();
  renderEvals();
  renderReview();

  if (state.pendingTask) {
    const key = state.pendingTask;
    state.pendingTask = null;
    setView('tasks', false);
    if (data.ledger.some((row) => row.key === key)) openTask(key);
  }
}

/* ------------------------------------------------------------------ */
/* overview                                                            */
/* ------------------------------------------------------------------ */

function kpiCard(options) {
  return `<div class="kpi" data-status="${esc(options.status || 'neutral')}">
    <div class="kpi-head">
      <span class="kpi-label">${esc(options.label)}</span>
      ${chip(options.status || 'neutral', options.statusLabel || statusWord(options.status), options.title)}
    </div>
    <div class="kpi-value">${options.value}${options.unit ? `<small>${esc(options.unit)}</small>` : ''}</div>
    <div class="kpi-sub">${options.sub || ''}</div>
  </div>`;
}

function renderOverview() {
  const s = state.data.summary;
  const counts = s.counts;
  const work = s.workP90;
  const fix = s.fixShare;
  const violations = s.violations;
  const credits = s.credits;

  const kinds = violations.byKind
    .filter((entry) => entry.count > 0)
    .sort((a, b) => b.count - a.count);
  const violationSub = kinds.length
    ? kinds.map((entry) => `${esc(entry.kind)} <span class="mono">${entry.count}</span>`).join(' \u00b7 ')
    : 'nothing recorded against a rule';

  const cards = [
    kpiCard({
      label: 'Merged tasks',
      value: int(counts.merged),
      status: 'neutral',
      statusLabel: 'no limit',
      sub: `${counts.rows} rows \u00b7 ${counts.active} active \u00b7 ${counts.closed} closed`,
      title: 'Tasks with outcome=merged in the ledger',
    }),
    kpiCard({
      label: 'Work p90',
      value: num(work.value, 1),
      unit: 'min',
      status: work.status,
      statusLabel: statusWord(work.status),
      sub: `limit <span class="mono">${num(work.limit, 0)}</span> \u00b7 n=${work.n} measured \u00b7 ${work.missing} null`,
      title: '90th percentile of workMinutesMax; null is missing, not zero',
    }),
    kpiCard({
      label: 'Fix-round share',
      value: num(fix.value, 1),
      unit: '%',
      status: fix.status,
      statusLabel: statusWord(fix.status),
      sub: `<span class="mono">${fix.withFix}</span> of <span class="mono">${fix.merged}</span> merged tasks needed a fix round \u00b7 limit <span class="mono">${num(fix.limit, 0)}%</span>`,
      title: 'Merged tasks with fixRounds > 0, divided by merged tasks',
    }),
    kpiCard({
      label: 'Violations',
      value: int(violations.total),
      status: violations.status,
      statusLabel: violations.total === 0 ? 'none' : 'open',
      sub: violationSub,
      title: 'Sum of computable violation kinds; a row can break more than one rule',
    }),
    kpiCard({
      label: 'Credits work / gate',
      value: `${num(credits.work, 1)}<span class="dim"> / </span>${num(credits.gate, 1)}`,
      unit: 'RUB',
      status: 'neutral',
      statusLabel: 'no limit',
      sub: `${num(credits.tasksWithCredits, 0)} tasks report credits \u00b7 total <span class="mono">${num(credits.total, 2)}</span>`,
      title: 'creditsWork and creditsGate summed over non-null rows',
    }),
  ];
  $('kpis').innerHTML = cards.join('');

  const worst = [work.status, fix.status, violations.status].includes('red') ? 'red'
    : [work.status, fix.status, violations.status].includes('yellow') ? 'yellow' : 'green';
  const worstText = worst === 'red'
    ? 'degrading: at least one limit is exceeded'
    : worst === 'yellow' ? 'watch: near a limit or on a thin sample' : 'healthy: every measured limit holds';
  $('verdict-line').innerHTML = `${chip(worst, worstText)}`;

  $('health-table').innerHTML = healthTable(s);
  renderChart();
  renderViolationChart();
}

function healthTable(s) {
  const rows = [
    ['Work p90', `${num(s.workP90.value, 1)} min`, `> ${num(s.workP90.limit, 0)} min`, s.workP90.status,
      `${s.workP90.n} rows measured, ${s.workP90.missing} null. A tail over 30 min means the brief or the worker is wrong.`],
    ['Fix-round share', `${num(s.fixShare.value, 1)}%`, `> ${num(s.fixShare.limit, 0)}%`, s.fixShare.status,
      'Share of merged tasks that needed another dispatch after a gate verdict.'],
    ['Violations', int(s.violations.total), 'target 0', s.violations.status,
      'Each computable violation kind counted across the ledger; an unowned kind turns the chip red.'],
    ['Evals', s.evals.runs ? `${s.evals.runs} run(s)` : 'no runs',
      s.evals.lastRunPassRate === null ? 'no limit' : 'no limit',
      s.evals.runs ? (s.evals.lastRunPassRate === 100 ? 'green' : 'yellow') : 'unknown',
      s.evals.runs
        ? `Last run ${esc(s.evals.lastRun)}: ${num(s.evals.lastRunPassRate, 0)}% pass over ${s.evals.lastRunRows} task(s).`
        : 'No eval baseline: the lab has never recorded a run, so regressions cannot be detected yet.'],
  ];
  return `<table><thead><tr>
      <th>Metric</th><th class="num">Value</th><th class="num">Limit</th><th>Status</th><th>What it means</th>
    </tr></thead><tbody>
    ${rows.map((row) => `<tr>
      <td class="strong">${esc(row[0])}</td>
      <td class="num">${row[1]}</td>
      <td class="num muted">${esc(row[2])}</td>
      <td>${chip(row[3], statusWord(row[3]))}</td>
      <td class="muted" style="white-space:normal;max-width:520px">${row[4]}</td>
    </tr>`).join('')}
    </tbody></table>
    <p class="caption">Chip rule: red above the limit; yellow at 80% of the limit or when fewer than five samples back the number; green otherwise. Credits carry no limit.</p>`;
}

/* ------------------------------------------------------------------ */
/* SVG charts                                                          */
/* ------------------------------------------------------------------ */

function svgEl(name, attrs, text) {
  const node = document.createElementNS(SVG_NS, name);
  if (attrs) {
    Object.keys(attrs).forEach((key) => node.setAttribute(key, attrs[key]));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

function niceStep(max) {
  const raw = Math.max(1, max) / 4;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const scaled = raw / power;
  const mult = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return Math.max(1, mult * power);
}

function hostWidth(host, fallback) {
  const width = host.clientWidth || fallback;
  return Math.max(280, width);
}

/* The summary always carries the full 12-week window. The chart trims leading
   and trailing empty buckets so a young ledger does not render as one bar in a
   field of nothing; the caption states how many buckets are shown. */
function visibleBuckets(buckets) {
  const first = buckets.findIndex((bucket) => bucket.total > 0);
  if (first === -1) return { buckets, from: 0, trimmed: false };
  let last = buckets.length - 1;
  while (last > 0 && buckets[last].total === 0) last -= 1;
  const from = Math.max(0, first - 1);
  const to = Math.min(buckets.length - 1, last + 1);
  return { buckets: buckets.slice(from, to + 1), from, trimmed: from > 0 || to < buckets.length - 1 };
}

function renderChart() {
  if (!state.data) return;
  const host = $('chart-tasks');
  host.innerHTML = '';
  const summary = state.data.summary;
  const allBuckets = state.grain === 'week' ? summary.weeks : summary.days;
  const windowed = visibleBuckets(allBuckets);
  const buckets = windowed.buckets;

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
    'aria-label': `Tasks merged and tasks with a fix round per ${state.grain}`,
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

    if (bucket.merged === 0 && bucket.fix === 0) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-empty', x: center - barWidth - gap / 2, y: M.t + ih - 1.5,
        width: barWidth * 2 + gap, height: 1.5, rx: 1,
      }));
    }
    const mergedHeight = Math.max(bucket.merged > 0 ? 1.5 : 0, (bucket.merged / yMax) * ih);
    if (mergedHeight > 0) {
      const rect = svgEl('rect', {
        class: 'bar-merged', x: mergedX, y: y(bucket.merged),
        width: barWidth, height: mergedHeight, rx: 1,
      });
      rect.appendChild(svgEl('title', {}, `${bucket.key}: ${bucket.merged} merged`));
      svg.appendChild(rect);
    }
    const fixHeight = Math.max(bucket.fix > 0 ? 1.5 : 0, (bucket.fix / yMax) * ih);
    if (fixHeight > 0) {
      const rect = svgEl('rect', {
        class: 'bar-fix', x: fixX, y: y(bucket.fix),
        width: barWidth, height: fixHeight, rx: 1,
      });
      rect.appendChild(svgEl('title', {}, `${bucket.key}: ${bucket.fix} with a fix round`));
      svg.appendChild(rect);
    }
    svg.appendChild(svgEl('text', {
      x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
    }, bucket.key));
  });

  host.appendChild(svg);

  $('chart-legend').innerHTML =
    '<span><i class="swatch swatch-merged"></i>merged</span>' +
    '<span><i class="swatch swatch-fix"></i>with a fix round</span>';

  const withData = buckets.filter((bucket) => bucket.total > 0);
  const mergedSum = buckets.reduce((acc, bucket) => acc + bucket.merged, 0);
  const fixSum = buckets.reduce((acc, bucket) => acc + bucket.fix, 0);
  const span = withData.length
    ? `${withData[0].start} \u2192 ${withData[withData.length - 1].end || withData[withData.length - 1].start}`
    : 'no dated rows';
  const windowNote = windowed.trimmed
    ? `${buckets.length} of ${allBuckets.length} buckets shown, empty neighbours trimmed`
    : `${buckets.length} buckets`;
  $('chart-caption').innerHTML =
    `${state.grain === 'week' ? 'Weekly' : 'Daily'} \u00b7 ${windowNote} \u00b7 ${esc(span)} \u00b7 ` +
    `<span class="mono">${mergedSum}</span> merged, <span class="mono">${fixSum}</span> with a fix round ` +
    `(the same task can be both).`;
}

function renderViolationChart() {
  if (!state.data) return;
  const host = $('chart-violations');
  host.innerHTML = '';
  const violations = state.data.summary.violations;

  const entries = [...violations.byKind].sort((a, b) => {
    if (a.computable !== b.computable) return a.computable ? -1 : 1;
    if (a.registered !== b.registered) return a.registered ? -1 : 1;
    return b.count - a.count;
  });

  $('viol-total').textContent = `${violations.total} total`;

  const W = hostWidth(host, 460);
  const rowHeight = 27;
  const M = { l: Math.min(196, Math.max(120, W * 0.42)), r: 46, t: 4, b: 4 };
  const H = M.t + M.b + Math.max(1, entries.length) * rowHeight;
  const barSpace = Math.max(40, W - M.l - M.r);
  const max = Math.max(1, ...entries.map((entry) => entry.count));

  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, width: W, height: H,
    preserveAspectRatio: 'xMidYMid meet', role: 'img', 'aria-label': 'Violations by rule',
  });

  if (!entries.length) {
    svg.appendChild(svgEl('text', { x: W / 2, y: H / 2, 'text-anchor': 'middle' }, 'no rule registry loaded'));
    host.appendChild(svg);
    return;
  }

  entries.forEach((entry, index) => {
    const rowY = M.t + index * rowHeight;
    const barY = rowY + 7;
    const barH = 12;
    const width = entry.computable ? Math.max(entry.count > 0 ? 2 : 0, (entry.count / max) * barSpace) : 0;

    svg.appendChild(svgEl('text', {
      x: 2, y: rowY + 16, class: 'label',
    }, entry.kind.length > 30 ? entry.kind.slice(0, 29) + '\u2026' : entry.kind));

    if (!entry.computable) {
      svg.appendChild(svgEl('rect', {
        class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
        fill: 'none', stroke: '#2b3a49', 'stroke-dasharray': '3 3',
      }));
      svg.appendChild(svgEl('text', {
        x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value dim',
      }, 'n/a'));
      return;
    }

    svg.appendChild(svgEl('rect', {
      class: 'bar-track', x: M.l, y: barY, width: barSpace, height: barH, rx: 2,
    }));

    const rect = svgEl('rect', {
      x: M.l,
      y: barY,
      width,
      height: barH,
      rx: 2,
      class: 'bar-viol' + (entry.registered ? '' : ' unregistered'),
    });
    const ownership = entry.ruleIds.length ? `rule ${entry.ruleIds.join(', ')}` : 'no rule owns this kind';
    rect.appendChild(svgEl('title', {}, `${entry.kind}: ${entry.count} task(s) \u00b7 ${ownership}`));
    svg.appendChild(rect);

    svg.appendChild(svgEl('text', {
      x: W - 4, y: rowY + 16, 'text-anchor': 'end', class: 'value',
    }, String(entry.count)));
  });

  host.appendChild(svg);
}

/* ------------------------------------------------------------------ */
/* tasks                                                               */
/* ------------------------------------------------------------------ */

const TASK_COLUMNS = [
  { key: 'task', label: 'Task', type: 'text', cell: (row) => `<td class="strong">${esc(row.task)}${warnMark(row.violationKinds)}</td>` },
  { key: 'taskNum', label: '#', type: 'text', cell: (row) => `<td class="mono dim">${esc(row.taskNum || '\u2014')}</td>` },
  { key: 'repo', label: 'Repo', type: 'text', cell: (row) => `<td class="dim">${esc(row.repo)}</td>` },
  { key: 'outcome', label: 'Outcome', type: 'text', cell: (row) => `<td>${outcomeBadge(row.outcome)}</td>` },
  { key: 'mode', label: 'Mode', type: 'text', cell: (row) => `<td class="dim">${esc(row.mode || '\u2014')}</td>` },
  { key: 'runtime', label: 'Runtime', type: 'text', cell: (row) => `<td>${esc(row.runtime || '\u2014')}</td>` },
  { key: 'attempts', label: 'Att', type: 'num', cell: (row) => `<td class="num">${int(row.attempts)}</td>` },
  { key: 'continuations', label: 'Cont', type: 'num', cell: (row) => `<td class="${cellClass('num', (row.continuations || 0) > 0 ? 'viol' : '')}">${int(row.continuations)}</td>` },
  { key: 'gateRounds', label: 'Gates', type: 'num', cell: (row) => `<td class="num">${int(row.gateRounds)}</td>` },
  { key: 'fixRounds', label: 'Fix', type: 'num', cell: (row) => `<td class="num">${int(row.fixRounds)}</td>` },
  { key: 'workMinutesMax', label: 'Work max', type: 'num', cell: (row) => `<td class="${cellClass('num', (row.workMinutesMax || 0) > 30 ? 'viol' : '')}">${num(row.workMinutesMax, 1)}</td>` },
  { key: 'minutesToFirstGate', label: '\u2192Gate', type: 'num', cell: (row) => `<td class="${cellClass('num', (row.minutesToFirstGate || 0) > 90 ? 'viol' : '')}">${num(row.minutesToFirstGate, 1)}</td>` },
  { key: 'minutesTotal', label: 'Total', type: 'num', cell: (row) => `<td class="num">${num(row.minutesTotal, 1)}</td>` },
  { key: 'finalVerdict', label: 'Verdict', type: 'text', cell: (row) => `<td>${verdictText(row.finalVerdict)}</td>` },
  { key: 'createdAtParsed', label: 'Created', type: 'text', cell: (row) => `<td class="mono dim">${shortTime(row.createdAtParsed)}</td>` },
];

function outcomeBadge(outcome) {
  const status = { merged: 'green', closed: 'neutral', active: 'blue', open: 'yellow' }[outcome] || 'neutral';
  return `<span class="chip chip-${status}">${esc(outcome || 'unknown')}</span>`;
}

function verdictText(verdict) {
  if (!verdict) return '<span class="dim">\u2014</span>';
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
      <option value="">all</option>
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
  $('task-filters').innerHTML = [
    `<div class="field grow"><label for="f-q">Search</label><input id="f-q" data-filter="q" type="search" placeholder="task, key, spec, agent, run" value="${esc(state.filters.q)}"></div>`,
    selectField('repo', 'Repo', uniqueValues('repo')),
    selectField('outcome', 'Outcome', uniqueValues('outcome')),
    selectField('mode', 'Mode', uniqueValues('mode')),
    selectField('runtime', 'Runtime', uniqueValues('runtime')),
    `<div class="field"><label for="f-minMax">Work max &ge;</label><input id="f-minMax" data-filter="minMax" type="number" step="1" min="0" value="${esc(state.filters.minMax)}"></div>`,
    `<div class="field"><label for="f-maxMax">Work max &le;</label><input id="f-maxMax" data-filter="maxMax" type="number" step="1" min="0" value="${esc(state.filters.maxMax)}"></div>`,
    '<button type="button" class="btn reset" data-reset>Reset</button>',
  ].join('');
}

function renderTaskTable() {
  const wrap = $('task-table-wrap');
  const rows = sortRows(filteredRows());
  const total = state.data.ledger.length;
  const violating = rows.filter((row) => (row.violationKinds || []).length).length;
  $('task-count').innerHTML = `<span class="mono">${rows.length}</span> of ${total} rows \u00b7 <span class="mono">${violating}</span> with a violation`;

  const head = TASK_COLUMNS.map((column) => {
    const active = state.sort.key === column.key;
    const arrow = active ? `<span class="arrow">${state.sort.dir === 1 ? '\u25b2' : '\u25bc'}</span>` : '';
    return `<th class="sortable ${column.type === 'num' ? 'num' : ''}" data-sort="${column.key}" data-type="${column.type}"
      title="sort by ${esc(column.label)}">${esc(column.label)}${arrow}</th>`;
  }).join('');

  const body = rows.length
    ? rows.map((row) => {
      const cells = TASK_COLUMNS.map((column) => column.cell(row)).join('');
      const selected = state.selected === row.key ? ' selected' : '';
      return `<tr data-key="${esc(row.key)}" tabindex="0" class="${selected.trim()}">${cells}</tr>`;
    }).join('')
    : `<tr><td colspan="${TASK_COLUMNS.length}" class="empty-cell">No task matches these filters.</td></tr>`;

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
  ['Identity', ['key', 'repo', 'task', 'taskNum', 'spec', 'base', 'baseCommit', 'mergeHead', 'runId', 'parent', 'outcome', 'mode']],
  ['Rounds', ['attempts', 'continuations', 'workFailed', 'workWithExit', 'gateRounds', 'fixRounds', 'deepGates', 'finalVerdict']],
  ['Time (minutes)', ['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax', 'tzUnknown']],
  ['Cost (credits, RUB)', ['credits', 'creditsWork', 'creditsGate', 'creditCap', 'overCap']],
  ['Runtime', ['runtime', 'model', 'agent', 'effort', 'createdAt']],
];

const MINUTE_KEYS = new Set(['minutesToFirstGate', 'minutesTotal', 'workMinutesSum', 'workMinutesMax']);
const CREDIT_KEYS = new Set(['credits', 'creditsWork', 'creditsGate', 'creditCap']);

function fieldViolation(key, row) {
  if (key === 'workMinutesMax') return (row.workMinutesMax || 0) > 30;
  if (key === 'continuations') return (row.continuations || 0) > 0;
  if (key === 'minutesToFirstGate') return (row.minutesToFirstGate || 0) > 90;
  return false;
}

function fieldValue(key, row) {
  const value = row[key];
  if (value === null || value === undefined || value === '') {
    return { html: '\u2014', missing: true, title: 'missing (null) - not zero' };
  }
  if (typeof value === 'boolean') return { html: value ? 'true' : 'false' };
  if (MINUTE_KEYS.has(key)) return { html: `${num(value, 1)} min` };
  if (CREDIT_KEYS.has(key)) return { html: `${num(value, 3)} cr` };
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
    ...kinds.map((kind) => chip('red', kind)),
    row.tzUnknown ? chip('yellow', 'timezone unknown') : '',
    row.overCap ? chip('red', 'over credit cap') : '',
  ].filter(Boolean).join('');

  const groups = PANEL_GROUPS.map(([title, keys]) => {
    const rows = keys.map((fieldKey) => {
      const value = fieldValue(fieldKey, row);
      const violating = fieldViolation(fieldKey, row);
      const cls = ['v', value.missing ? 'missing' : '', violating ? 'viol' : ''].filter(Boolean).join(' ');
      return `<div class="k">${esc(fieldKey)}</div>
        <div class="${cls}"${value.title ? ` title="${esc(value.title)}"` : ''}>${value.html}</div>`;
    }).join('');
    return `<h3 class="group">${esc(title)}</h3><div class="kv">${rows}</div>`;
  }).join('');

  const violationNote = kinds.length
    ? `<p class="revert-note">Breaks: ${kinds.map((kind) => `<span class="mono">${esc(kind)}</span>`).join(', ')}</p>`
    : '<p class="caption">No rule violation recorded for this task.</p>';

  panel.innerHTML = `
    <div class="panel-head">
      <h2>${esc(row.task)} <span class="mono dim">${esc(row.repo)}</span></h2>
      <button type="button" class="btn" id="panel-close">Close</button>
    </div>
    <div class="chips">${chips}</div>
    ${violationNote}
    <p class="caption">Values are exactly what the ledger stores; a null stays missing. Work &gt; 30 min, continuations &gt; 0 and time-to-gate &gt; 90 min are marked in red.</p>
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
  $('rules-count').textContent = `${rules.length} rules \u00b7 ` +
    Object.keys(byStatus).sort().map((key) => `${byStatus[key]} ${key}`).join(' \u00b7 ') +
    (latest ? ` \u00b7 decisions from ${latest.date}` : ' \u00b7 no review yet');

  if (!rules.length) {
    $('rules-body').innerHTML = '<p class="empty-cell">The rule registry is empty.</p>';
    return;
  }

  const body = rules.map((rule) => {
    const decision = decisionFor(rule.id);
    const verdict = ruleVerdict(rule, decision);
    const reverted = verdict === 'revert';
    const before = decision && decision.before !== null && decision.before !== undefined ? String(decision.before) : '\u2014';
    const after = decision && decision.after !== null && decision.after !== undefined ? String(decision.after) : '\u2014';
    const ledgerCount = byRule.get(rule.id);
    const measured = ledgerCount
      ? (ledgerCount.computable ? `${ledgerCount.count} in ledger` : 'n/a from ledger')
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
      <td class="mono" style="font-size:10.5px">${esc(rule.metric || '\u2014')}${measured ? `<div class="dim">${esc(measured)}</div>` : ''}</td>
      <td class="num">${esc(before)} <span class="dim">\u2192</span> ${esc(after)}${decision && decision.tasks_after !== undefined ? `<div class="dim" style="font-size:10px">n=${esc(decision.tasks_after)}</div>` : ''}</td>
      <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}
        ${decision && decision.reason ? `<div class="dim" style="font-size:10.5px;white-space:normal;max-width:260px;margin-top:3px">${esc(decision.reason)}</div>` : ''}</td>
      <td class="num">${rule.costPerTaskMin === null ? '\u2014' : num(rule.costPerTaskMin, 1)}</td>
      <td class="dim mono" style="font-size:10px;white-space:normal;max-width:220px">${esc(rule.where || '\u2014')}${thresholdText ? `<div>${esc(thresholdText)}</div>` : ''}</td>
      <td>${reverted ? codeBlock(`harness-review.ps1 -Revoke ${rule.id} -Apply`) : ''}</td>
    </tr>`;
  }).join('');

  $('rules-body').innerHTML = `<table><thead><tr>
      <th>Rule</th><th>Status</th><th>Metric</th><th class="num">Before &rarr; after</th>
      <th>Verdict</th><th class="num">Cost/task</th><th>Where &amp; thresholds</th><th>Revert</th>
    </tr></thead><tbody>${body}</tbody></table>
    <p class="caption">A revert is a deletion of the marked block in AGENTS.md, not a debate: run the command shown on a red row and the block disappears.</p>`;
}

/* ------------------------------------------------------------------ */
/* evals                                                               */
/* ------------------------------------------------------------------ */

function evalCommand() {
  return 'powershell -File E:\\my-projects\\harness-lab\\run_eval.ps1 -Live -Record';
}

function renderEvals() {
  if (!state.data) return;
  const evals = state.data.evals;
  const meta = $('evals-meta');
  const body = $('evals-body');
  const sources = state.data.sources || {};

  if (!evals.length) {
    meta.textContent = 'no runs';
    body.innerHTML = `<div class="empty-state">
      <h3>No eval runs recorded</h3>
      <p>The loop needs a baseline before it can show a regression. Until <span class="mono">${esc(sources.evals || 'evals.jsonl')}</span>
      has at least two runs of the same task, the matrix is empty by design - this is an empty state, not a failure.</p>
      <p>Record one run from the lab, in one task, with the result written back:</p>
      ${codeBlock(evalCommand())}
      <p class="caption">Then run <span class="mono">-Control</span> to prove the check still separates a reference solution from the untouched fixture.</p>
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
  const tasks = [...new Set(evals.map((row) => row.task))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));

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

  meta.innerHTML = `${runs.length} run(s) \u00b7 ${evals.length} rows \u00b7 ${tasks.length} task(s) \u00b7 ` +
    `${regressions.length ? `<span class="regression">${regressions.length} regression(s)</span>` : 'no regressions'}`;

  const head = `<th>Task</th>` + runs.map((run) => {
    const rate = run.total ? Math.round((100 * run.pass) / run.total) : 0;
    return `<th class="run">${esc(run.id)}<span class="run-date">${esc(shortTime(run.at))} \u00b7 ${rate}% pass</span></th>`;
  }).join('');

  const rows = tasks.map((task) => {
    const cellsHtml = runs.map((run) => {
      const cell = cells.get(cellKey(run.id, task));
      if (!cell) return '<td class="dim">\u2014</td>';
      const key = cellKey(run.id, task);
      const isRegression = regressionCells.has(key);
      const cls = isRegression ? 'cell-regression' : cell.result === 'pass' ? 'cell-pass' : 'cell-fail';
      const title = `${task} @ ${run.id}: ${cell.result}` +
        (cell.minutes !== null ? `, ${num(cell.minutes, 1)} min` : ', minutes missing') +
        (cell.credits !== null ? `, ${num(cell.credits, 2)} cr` : '') +
        (isRegression ? ' - regression (pass then fail)' : '');
      return `<td class="${cls}" title="${esc(title)}"><span class="eval-pill">${isRegression ? '\u25bc ' : ''}${esc(cell.result || '?')}<span class="mins">${num(cell.minutes, 1)}m</span></span></td>`;
    }).join('');
    return `<tr><td class="task-name mono">${esc(task)}</td>${cellsHtml}</tr>`;
  }).join('');

  body.innerHTML = `<div class="table-wrap"><table class="matrix"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>
    <div class="legend" style="margin-top:8px">
      <span><i class="swatch" style="background:#3fbf8f"></i>pass</span>
      <span><i class="swatch" style="background:#e35b5f"></i>fail</span>
      <span><i class="swatch" style="background:#6b333b"></i>regression (pass \u2192 fail on the same task)</span>
    </div>
    ${regressions.length ? `<h3 style="margin-top:14px">Regressions</h3><table><thead><tr><th>Task</th><th>Run</th><th class="num">Minutes</th><th class="num">Credits</th></tr></thead><tbody>
      ${regressions.map((item) => `<tr><td class="mono">${esc(item.task)}</td><td class="mono">${esc(item.run)}</td>
        <td class="num">${num(item.minutes, 1)}</td><td class="num">${num(item.credits, 2)}</td></tr>`).join('')}
      </tbody></table>` : ''}`;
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
  if (legacy) actions.push(`${legacy} legacy rule(s) are in force without a probe: set watch_from and evidence.violations_before, or demote them to memory.`);
  if (proposed) actions.push(`${proposed} proposed rule(s) await a lab probe and an adoption date.`);
  if (!active) actions.push('No rule is active yet. One rule per cycle: fix its thresholds in the registry before the probe.');
  if (summary.evals.runs === 0) actions.push('No eval baseline. Record one lab run with -Live -Record, then prove the check with -Control.');
  if (summary.workP90.status === 'red') actions.push(`Work p90 is ${num(summary.workP90.value, 1)} min against a 30 min limit: split the next task before dispatch instead of extending the box.`);
  if (summary.fixShare.status === 'red') actions.push(`Fix-round share is ${num(summary.fixShare.value, 1)}% against a 10% limit: the brief or the contract is incomplete, not the worker.`);
  return actions;
}

function renderReview() {
  if (!state.data) return;
  const host = $('review-body');
  const reviews = state.data.reviews;

  if (!reviews.length) {
    host.innerHTML = `<div class="panel empty-state">
      <h3>No review file yet</h3>
      <p>A review compares the rule registry with the ledger and writes keep / revert decisions with numbers behind them.
      The dashboard only renders that output; it never writes one.</p>
      ${codeBlock(reviewCommand())}
      <p class="caption">The file lands in <span class="mono">${esc(state.data.sources.reviews)}</span> as JSON plus markdown.</p>
    </div>`;
    return;
  }

  const review = reviews[reviews.length - 1];
  const history = review.history || {};
  const parsed = review.parsed || null;
  const live = state.data.summary;
  const evals = review.evals || {};

  const stats = [
    ['Merged', int(history.merged)],
    ['Work p90', `${num(history.workP90, 0)} min`],
    ['Fix-round share', `${num(history.fixShare, 0)}%`],
    ['Violations', int(history.violations)],
  ].map(([label, value]) => `<div class="stat"><div class="k">${esc(label)}</div><div class="v">${value}</div></div>`).join('');

  const propose = (review.propose || []).length
    ? `<ul>${review.propose.map((item) => `<li><span class="mono">${esc(item.rule || item.id || JSON.stringify(item))}</span>
        ${item.count !== undefined ? `<span class="dim">\u00b7 ${esc(item.count)} occurrence(s)</span>` : ''}</li>`).join('')}</ul>`
    : '<p class="nothing">Nothing uncovered - every recurring violation has a rule, or there are no violations.</p>';

  const decide = (review.decide || []).length
    ? `<div class="table-wrap"><table><thead><tr><th>Rule</th><th>Status</th><th class="num">Before &rarr; after</th><th>Verdict</th><th class="num">n after</th><th>Reason</th></tr></thead><tbody>
        ${review.decide.map((entry) => {
          const verdict = entry.verdict || 'unknown';
          return `<tr>
            <td class="mono strong">${esc(entry.id)}</td>
            <td class="dim">${esc(entry.status || '\u2014')}</td>
            <td class="num">${entry.before === null || entry.before === undefined ? '\u2014' : esc(entry.before)} <span class="dim">\u2192</span> ${entry.after === null || entry.after === undefined ? '\u2014' : esc(entry.after)}</td>
            <td>${chip(VERDICT_CLASS[verdict] || 'neutral', verdict)}</td>
            <td class="num">${entry.tasks_after === undefined ? '\u2014' : esc(entry.tasks_after)}</td>
            <td class="muted" style="white-space:normal;max-width:420px">${esc(entry.reason || '')}</td>
          </tr>`;
        }).join('')}
      </tbody></table></div>`
    : '<p class="nothing">No decisions in this review.</p>';

  const revert = (review.revert || []).length
    ? `<ul>${review.revert.map((item) => {
      const id = item.id || item.rule || String(item);
      return `<li><span class="mono">${esc(id)}</span>${item.reason ? ` \u2014 ${esc(item.reason)}` : ''}
        ${codeBlock(`harness-review.ps1 -Revoke ${id} -Apply`)}</li>`;
    }).join('')}</ul>`
    : '<p class="nothing">Nothing to revert.</p>';

  const regressions = (review.regressions || []).length
    ? `<div class="table-wrap"><table><thead><tr><th>Task</th><th>Run</th><th class="num">Minutes</th><th class="num">Credits</th></tr></thead><tbody>
        ${review.regressions.map((item) => `<tr><td class="mono">${esc(item.task || '\u2014')}</td><td class="mono">${esc(item.run || '\u2014')}</td>
          <td class="num">${num(item.minutes, 1)}</td><td class="num">${num(item.credits, 2)}</td></tr>`).join('')}
      </tbody></table></div>`
    : '<p class="nothing">No eval regressions recorded.</p>';

  const actions = (parsed && parsed.nextActions && parsed.nextActions.length) ? parsed.nextActions : derivedActions();
  const actionsSource = (parsed && parsed.nextActions && parsed.nextActions.length)
    ? 'from the review markdown' : 'derived from the registry and the ledger';

  host.innerHTML = `
    <div class="panel">
      <div class="panel-head">
        <h2>Latest review \u2014 ${esc(review.date || 'undated')}</h2>
        <span class="muted mono">${esc(review.file)}${review.markdown ? ` + ${esc(review.markdown.file)}` : ''}</span>
      </div>
      <div class="review-grid">${stats}</div>
      <p class="caption">${parsed && parsed.historyLine ? `Review history: ${esc(parsed.historyLine)}` : 'History numbers as written by the review.'}
        The Overview recomputes the same metrics from the ledger, so a difference between the two is expected after new rows land.</p>
      <p class="caption">Evals at review time: <span class="mono">${esc(evals.runs ?? 0)}</span> run(s), <span class="mono">${esc(evals.rows ?? 0)}</span> row(s).
        Live now: <span class="mono">${live.evals.runs}</span> run(s), <span class="mono">${live.evals.rows}</span> row(s).</p>
    </div>

    <div class="panel bucket">
      <h3>Propose <span class="chip chip-neutral">${(review.propose || []).length}</span></h3>
      ${propose}
    </div>

    <div class="panel bucket">
      <h3>Decide <span class="chip chip-neutral">${(review.decide || []).length}</span></h3>
      ${decide}
    </div>

    <div class="panel bucket">
      <h3>Revert <span class="chip ${(review.revert || []).length ? 'chip-red' : 'chip-neutral'}">${(review.revert || []).length}</span></h3>
      ${revert}
    </div>

    <div class="panel bucket">
      <h3>Regressions <span class="chip ${(review.regressions || []).length ? 'chip-red' : 'chip-neutral'}">${(review.regressions || []).length}</span></h3>
      ${regressions}
    </div>

    <div class="panel bucket">
      <h3>Next actions <span class="chip chip-neutral">${esc(actionsSource)}</span></h3>
      <ol>${actions.map((action) => `<li>${esc(action)}</li>`).join('')}</ol>
      ${reviews.length > 1 ? `<p class="caption">${reviews.length} review file(s) present; this is the newest by date (${esc(review.date)}).</p>` : ''}
    </div>`;
}

/* ------------------------------------------------------------------ */

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
