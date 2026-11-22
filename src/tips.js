'use strict';

import { state, $ } from './state.js';
import { DASH, esc, num, int, money, moneyCell, compactNum } from './format.js';
import { t } from './i18n.js';
import { svgEl } from './charts/svg.js';
import { versionBadge } from './dom.js';

/* The index version a number was scored by. A day carries its own version
   (`summary.efficiency.trend` labels every point v1 or v2); a point without one
   falls back to the block's version, and a payload that carries neither still
   gets a badge, so a number is never printed bare. */
function effVersion(bucket) {
  if (bucket && bucket.version) return bucket.version;
  const block = state.data && state.data.summary && state.data.summary.efficiency;
  return (block && block.version) || '?';
}

/* Tip close is deferred so the pointer can travel from a chart band into the
   tip itself (it carries the copy button). */
let tipHideTimer = null;

export const FACTOR_LABEL = {
  rework: 'eff.factorRework',
  time: 'eff.factorTime',
  cont: 'eff.factorCont',
  viol: 'eff.factorViol',
  gate: 'eff.factorGate',
};

export function factorValue(key, raw) {
  if (key === 'time') return t('eff.factorTimeValue', { n: num(raw, 0) });
  return `${Math.round(raw * 100)}%`;
}

export function medianOf(values) {
  const filtered = values.filter((v) => v !== null && v !== undefined && !isNaN(v));
  if (!filtered.length) return null;
  const sorted = [...filtered].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/* Hover tip: the day's facts in one card, plus the sentence for an agent brief. */
export function dayTipHtml(bucket, median) {
  const delta = median === null ? null : bucket.eff - median;
  const share = (part, whole) => (whole ? `${Math.round((100 * part) / whole)}%` : DASH);
  const factors = Object.entries(bucket.effFactors || {})
    .sort((a, b) => b[1].penalty - a[1].penalty);
  const facts = [
    [t('eff.detailMerged'), `${int(bucket.merged)} / ${int(bucket.total)}`],
    [t('eff.detailRework'), `${int(bucket.fix)} \u00b7 ${share(bucket.fix, bucket.total)}`],
    [t('eff.detailUnder30'), bucket.workCount >= 5 ? t('eff.factorTimeValue', { n: num(bucket.workSum / bucket.workCount, 0) }) : DASH],
    [t('eff.detailCont'), `${int(bucket.contTasks)} \u00b7 ${share(bucket.contTasks, bucket.total)}`],
    [t('eff.detailViol'), `${int(bucket.violationRows)} \u00b7 ${share(bucket.violationRows, bucket.total)}`],
    [t('eff.detailCost'), bucket.pricedMerged > 0 ? money(bucket.cost) : DASH],
    [t('eff.detailTokens'), bucket.tokensMerged > 0 ? compactNum(bucket.tokens) : DASH],
  ];
  const brief = t('eff.brief', {
    date: bucket.start,
    value: num(bucket.eff, 1),
    version: effVersion(bucket),
    median: median === null ? DASH : num(median, 0),
    merged: int(bucket.merged),
    total: int(bucket.total),
    fix: int(bucket.fix),
    over30: int(bucket.workCount >= 5 ? Math.round(bucket.workSum / bucket.workCount) : 0),
    cont: int(bucket.contTasks),
    viol: int(bucket.violationRows),
    cost: bucket.pricedMerged > 0 ? money(bucket.cost) : DASH,
    tokens: bucket.tokensMerged > 0 ? compactNum(bucket.tokens) : DASH,
  });

  const bars = factors.map(([key, factor]) => `
    <div class="tip-factor">
      <span class="tf-label">${esc(t(FACTOR_LABEL[key] || key))}</span>
      <span class="tf-val mono">${esc(factorValue(key, factor.raw))}</span>
      <span class="tf-bar"><i style="width:${Math.round(factor.penalty * 100)}%"></i></span>
    </div>`).join('');

  return `<div class="tip-head">
      <span class="tip-date mono">${esc(bucket.start)}</span>
      <span class="tip-score mono">${num(bucket.eff, 1)}<small>%</small>${versionBadge(effVersion(bucket))}</span>
    </div>
    ${delta === null ? '' : `<div class="tip-delta ${delta >= 0 ? 'up' : 'down'}">${delta >= 0 ? '\u25b2' : '\u25bc'} ${num(Math.abs(delta), 1)} ${esc(t('eff.points'))} ${esc(t('eff.vsMedian'))}</div>`}
    <div class="tip-factors-head">${esc(t('eff.factorsHead'))}</div>
    <div class="tip-factors">${bars}</div>
    <dl class="tip-facts">
      ${facts.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd class="mono">${value}</dd></div>`).join('')}
    </dl>
    <button type="button" class="copy-btn" data-copy="${esc(brief)}">${esc(t('app.copy'))}</button>`;
}

/* One tip shape for every chart: a head line, an optional value, and rows. */
export function tipCard(title, value, sub, rows) {
  return `<div class="tip-head">
      <span class="tip-date mono">${esc(title)}</span>
      ${value ? `<span class="tip-score mono">${value}</span>` : ''}
    </div>
    ${sub ? `<div class="tip-delta">${esc(sub)}</div>` : ''}
    ${rows && rows.length ? `<dl class="tip-facts">
      ${rows.map(([label, text]) => `<div><dt>${esc(label)}</dt><dd class="mono">${text}</dd></div>`).join('')}
    </dl>` : ''}`;
}

/* Price cell tooltip: breaks down the combined ≈ total into OpenCode exact and
   Kiro estimate with rate ref, or shows the reason when one or both are missing. */
export function priceTipCard(row) {
  const costRub = row.costRub || 0;
  const creditsRub = (row.creditsEstimate && row.creditsEstimate.rub) || 0;
  const total = costRub + creditsRub;
  const hasEstimate = row.creditsEstimate && row.creditsEstimate.rub !== null;
  const hasCost = row.isPriced;
  const hasReason = row.creditsEstimate && row.creditsEstimate.reason;
  const reasonText = (code) => t('money.reason.' + code);
  const rub = (value) => `${moneyCell(value)} ${t('unit.rub')}`;

  const rows = [];
  if (hasCost && hasEstimate) {
    rows.push(['', `\u2248 ${rub(total)}`]);
    rows.push([t('money.tipExact'), rub(costRub)]);
    rows.push([t('money.tipEstimate'), rub(creditsRub)]);
    rows.push(['', `${num(row.credits || 0, 2)} ${t('unit.credits')}, ${row.creditsEstimate.rateRef || ''}`]);
  } else if (hasCost) {
    rows.push([t('money.tipExact'), rub(costRub)]);
    rows.push([t('money.tipEstimate'), hasReason ? reasonText(row.creditsEstimate.reason) : t('money.tipNoEstimate')]);
  } else if (hasEstimate) {
    rows.push([t('money.tipExact'), t('money.tipUnknownExact')]);
    rows.push([t('money.tipEstimate'), rub(creditsRub)]);
    rows.push(['', `${num(row.credits || 0, 2)} ${t('unit.credits')}, ${row.creditsEstimate.rateRef || ''}`]);
  } else {
    rows.push(['', hasReason ? reasonText(row.creditsEstimate.reason) : t('value.notPriced')]);
  }

  // The native title used to carry the role split; the card carries it now.
  if (hasCost) {
    rows.push([t('money.tipWork'), rub(row.costWorkRub)]);
    rows.push([t('money.tipGates'), rub(row.costGateRub)]);
  }

  return tipCard(t('money.tipPriceTitle'), null, null, rows);
}


/* A column that carries a tip: the whole slice is the target, not the bar. The
   tip is pinned next to the pointer once, so it never chases the hand. */
export function chartBand(svg, box, html) {
  const band = svgEl('rect', {
    class: 'col-hover',
    x: box.x, y: box.y, width: Math.max(8, box.width), height: Math.max(8, box.height),
  });
  const open = (event) => openChartTip(html, event.clientX, event.clientY);
  band.addEventListener('mouseenter', open);
  band.addEventListener('click', open);
  band.addEventListener('mouseleave', scheduleChartTipClose);
  svg.appendChild(band);
  return band;
}

/* The tip is pinned next to the pointer, not to the column: a card anchored to
   a wide band sits a whole column away from the hand, and the close delay runs
   out before the pointer arrives. 16px away is always one short move. */
export function openChartTip(html, x, y) {
  if (tipHideTimer) {
    clearTimeout(tipHideTimer);
    tipHideTimer = null;
  }
  const tip = $('chart-tip');
  tip.innerHTML = html;
  tip.hidden = false;
  placeChartTip(x, y);
}

export function placeChartTip(x, y) {
  const tip = $('chart-tip');
  if (tip.hidden) return;
  const box = tip.getBoundingClientRect();
  const gap = 16;
  let left = x + gap;
  let top = y + gap;
  if (left + box.width > window.innerWidth - 8) left = x - box.width - gap;
  if (top + box.height > window.innerHeight - 8) top = y - box.height - gap;
  tip.style.left = `${Math.round(Math.max(8, left))}px`;
  tip.style.top = `${Math.round(Math.max(8, top))}px`;
}

export function closeChartTip() {
  if (tipHideTimer) {
    clearTimeout(tipHideTimer);
    tipHideTimer = null;
  }
  const tip = $('chart-tip');
  if (tip) tip.hidden = true;
}

/* Cancel the scheduled close - called when pointer enters the tip. */
export function cancelChartTipClose() {
  if (tipHideTimer) {
    clearTimeout(tipHideTimer);
    tipHideTimer = null;
  }
}

/* The tip holds a copy button, so it must survive the trip from the band to the
   card: leaving a band schedules a close, entering the tip cancels it. */
export function scheduleChartTipClose() {
  if (tipHideTimer) clearTimeout(tipHideTimer);
  tipHideTimer = setTimeout(closeChartTip, 260);
}
