'use strict';

import { SVG_NS } from '../state.js';
import { DASH, esc, num, moneyCell, money } from '../format.js';
import { t } from '../i18n.js';
import { svgEl, niceStep } from './svg.js';
import { tipCard, openChartTip, scheduleChartTipClose } from '../tips.js';
import { registerCursor, setCursorDay, getCursorDay } from './cursor.js';

export function renderSpendChart(summary) {
  const host = document.getElementById('chart-spend');
  if (!host) return;
  /* A hidden host measures zero width; drawing here would bake a fallback width
     into the viewBox and CSS would then stretch the narrow chart into the card.
     The overview draws this chart again as soon as it is shown. */
  if (!host.clientWidth && host.closest('[hidden]')) return;

  host.innerHTML = '';
  host.classList.remove('ready');

  const days = (summary.spend && summary.spend.days) || [];
  if (!days.length) {
    host.innerHTML = `<p class="chart-empty">${esc(t('spend.noDays'))}</p>`;
    return;
  }

  const W = Math.max(320, host.clientWidth || 640);
  const H = 200;
  const M = { l: 52, r: 16, t: 14, b: 24 };
  const iw = W - M.l - M.r;
  const ih = H - M.t - M.b;

  /* Y-axis: max of totalRub (measured or not, as long as it's not null) */
  const allValues = days
    .filter((day) => day.totalRub !== null)
    .map((day) => day.totalRub);
  const maxSpend = allValues.length ? Math.max(...allValues) : 100;
  const step = niceStep(maxSpend, 0.01);
  const yMax = Math.ceil(maxSpend / step) * step;
  const y = (value) => M.t + ih - (value / yMax) * ih;

  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`,
    class: 'svg', role: 'img',
    'aria-label': t('spend.chartAria'),
  });

  /* Grid and Y-axis labels */
  for (let value = 0; value <= yMax + 0.01; value += step) {
    const yy = y(value);
    svg.appendChild(svgEl('line', {
      class: value === 0 ? 'axis-line' : 'grid-line',
      x1: M.l, x2: W - M.r, y1: yy, y2: yy,
    }));
    /* Thousands separator for ruble axis */
    const label = value >= 1000 
      ? String(Math.round(value / 1000)) + '\u202f' + String(Math.round(value % 1000)).padStart(3, '0')
      : String(Math.round(value));
    svg.appendChild(svgEl('text', {
      x: M.l - 6, y: yy + 3.5, 'text-anchor': 'end', class: 'label',
    }, label));
  }

  const barWidth = Math.max(3, Math.min(18, iw / days.length * 0.6));
  const baseY = M.t + ih;
  const spacing = iw / days.length;

  /* Cursor elements */
  const cursor = svgEl('g', { class: 'cursor' });
  const curLine = svgEl('line', { class: 'cur-line', y1: M.t, y2: M.t + ih, x1: 0, x2: 0 });
  cursor.appendChild(curLine);
  svg.appendChild(cursor);

  function showCursor(x) {
    curLine.setAttribute('x1', x);
    curLine.setAttribute('x2', x);
    cursor.classList.add('show');
  }

  function hideCursor() {
    cursor.classList.remove('show');
  }

  /* Register this chart's cursor handler (drop stale registration first) */
  registerCursor('spend', null);
  registerCursor('spend', (date) => {
    if (!date) {
      hideCursor();
      return;
    }
    const index = days.findIndex((d) => d.date === date);
    if (index === -1) {
      hideCursor();
      return;
    }
    const x = M.l + index * spacing + spacing / 2;
    showCursor(x);
  });

  days.forEach((day, index) => {
    const center = M.l + index * spacing + spacing / 2;
    const bandX = M.l + index * spacing;

    if (!day.measured) {
      /* Unmeasured day with known totalRub: hollow outline at true height */
      if (day.totalRub !== null && day.totalRub > 0) {
        const height = Math.max(1, (day.totalRub / yMax) * ih);
        svg.appendChild(svgEl('rect', {
          class: 'bar-unmeasured',
          x: center - barWidth / 2,
          y: baseY - height,
          width: barWidth,
          height,
          rx: 1,
        }));
        svg.appendChild(svgEl('text', {
          class: 'label-unmeasured',
          x: center,
          y: baseY - height - 4,
          'text-anchor': 'middle',
        }, t('spend.notMeasured')));
      } else {
        /* Unmeasured day with null totalRub: hollow marker with no height */
        const outlineHeight = 16;
        const outlineY = baseY - outlineHeight;
        svg.appendChild(svgEl('rect', {
          class: 'bar-unmeasured',
          x: center - barWidth / 2,
          y: outlineY,
          width: barWidth,
          height: outlineHeight,
          rx: 1,
        }));
        svg.appendChild(svgEl('text', {
          class: 'label-unmeasured',
          x: center,
          y: outlineY - 4,
          'text-anchor': 'middle',
        }, t('spend.notMeasured')));
      }
    } else if (day.totalRub !== null && day.totalRub > 0) {
      /* Stacked bars: rub (solid), usdRub (mid), creditsRub (light), subscriptionsRub (hatched) */
      const parts = [
        { value: day.rub || 0, cls: 'bar-spend-rub' },
        { value: day.usdRub || 0, cls: 'bar-spend-usd' },
        { value: day.creditsRub || 0, cls: 'bar-spend-credits' },
        { value: day.subscriptionsRub || 0, cls: 'bar-spend-subs' },
      ];

      let stackY = 0;
      parts.forEach((part) => {
        if (part.value > 0) {
          const height = Math.max(1, (part.value / yMax) * ih);
          svg.appendChild(svgEl('rect', {
            class: part.cls,
            x: center - barWidth / 2,
            y: baseY - stackY - height,
            width: barWidth,
            height,
            rx: 1,
          }));
          stackY += height;
        }
      });
    }

    /* Tooltip content */
    const approx = day.estimated ? '\u2248 ' : '';
    const rows = [];
    if (day.measured) {
      rows.push([t('spend.totalRub'), `${approx}${moneyCell(day.totalRub)} ${t('unit.rub')}`]);
      if (day.rub !== null && day.rub > 0) {
        rows.push([t('spend.rub'), `${moneyCell(day.rub)} ${t('unit.rub')}`]);
      }
      if (day.usdRub !== null && day.usdRub > 0) {
        rows.push([t('spend.usdRub'), `${moneyCell(day.usdRub)} ${t('unit.rub')}`]);
      }
      if (day.creditsRub !== null && day.creditsRub > 0) {
        rows.push([t('spend.creditsRub'), `${moneyCell(day.creditsRub)} ${t('unit.rub')}`]);
      }
      if (day.subscriptionsRub !== null && day.subscriptionsRub > 0) {
        rows.push([t('spend.subscriptionsRub'), `${moneyCell(day.subscriptionsRub)} ${t('unit.rub')}`]);
      }
      if (day.unpricedRows > 0) {
        rows.push([t('spend.unpriced'), `${day.unpricedRows}`]);
      }
    } else {
      /* Unmeasured: show value if known, else DASH */
      const valueText = day.totalRub !== null
        ? `${approx}${moneyCell(day.totalRub)} ${t('unit.rub')}`
        : DASH;
      rows.push([t('spend.totalRub'), valueText]);
      rows.push(['', t('spend.notMeasured')]);
    }

    const tipHtml = tipCard(day.date,
      day.totalRub !== null ? `${approx}${moneyCell(day.totalRub)} ${t('unit.rub')}` : null,
      day.basis === 'provider' ? t('spend.basisProvider') : null,
      rows);

    /* Interactive band */
    const band = svgEl('rect', {
      class: 'col-hover',
      x: bandX,
      y: M.t,
      width: spacing,
      height: ih,
      'data-date': day.date,
    });

    band.addEventListener('mouseenter', (event) => {
      setCursorDay(day.date);
      openChartTip(tipHtml, event.clientX, event.clientY);
    });
    band.addEventListener('mouseleave', () => {
      setCursorDay(null);
      scheduleChartTipClose();
    });
    band.addEventListener('click', (event) => {
      setCursorDay(day.date);
      openChartTip(tipHtml, event.clientX, event.clientY);
    });

    svg.appendChild(band);
  });

  /* X-axis labels (date keys) */
  const labelEvery = Math.ceil(days.length / 10);
  days.forEach((day, index) => {
    if (index % labelEvery === 0 || index === days.length - 1) {
      const center = M.l + index * spacing + spacing / 2;
      svg.appendChild(svgEl('text', {
        x: center, y: H - 8, 'text-anchor': 'middle', class: 'label',
      }, day.date.slice(5))); // MM-DD
    }
  });

  host.appendChild(svg);
  requestAnimationFrame(() => host.classList.add('ready'));

  /* Legend */
  const legend = document.getElementById('spend-legend');
  if (legend) {
    legend.innerHTML =
      `<span><i class="swatch swatch-spend-rub"></i>${esc(t('spend.legendRub'))}</span>` +
      `<span><i class="swatch swatch-spend-usd"></i>${esc(t('spend.legendUsd'))}</span>` +
      `<span><i class="swatch swatch-spend-credits"></i>${esc(t('spend.legendCredits'))}</span>` +
      `<span><i class="swatch swatch-spend-subs"></i>${esc(t('spend.legendSubs'))}</span>`;
  }

  /* Caption */
  const caption = document.getElementById('spend-caption');
  if (caption && summary.spend && summary.spend.range) {
    const range = summary.spend.range;
    const captionText = t('spend.caption', {
      days: range.days || 0,
      measured: range.measuredDays || 0,
      estimated: range.estimatedDays || 0,
    });
    const estNote = range.estimatedDays > 0 ? ` \u00b7 ${t('spend.captionEstimated')}` : '';
    caption.textContent = captionText + estNote;
  }

  /* Range summary */
  const rangeEl = document.getElementById('spend-range');
  if (rangeEl && summary.spend && summary.spend.range) {
    const range = summary.spend.range;
    rangeEl.textContent = t('spend.range', {
      from: range.from.slice(5), // MM-DD
      to: range.to.slice(5),     // MM-DD
      days: range.days,
    });
  }

  /* Keyboard navigation */
  host.setAttribute('tabindex', '0');
  host.addEventListener('keydown', (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const current = getCursorDay();
    const currentIndex = current ? days.findIndex((d) => d.date === current) : -1;
    let nextIndex = currentIndex;
    if (event.key === 'ArrowLeft' && nextIndex > 0) nextIndex -= 1;
    if (event.key === 'ArrowRight' && nextIndex < days.length - 1) nextIndex += 1;
    if (nextIndex !== currentIndex && nextIndex >= 0) {
      const nextDay = days[nextIndex];
      setCursorDay(nextDay.date);
      const center = M.l + nextIndex * spacing + spacing / 2;
      const box = host.getBoundingClientRect();
      
      /* Build the same HTML as hover */
      const approx = nextDay.estimated ? '\u2248 ' : '';
      const rows = [];
      if (nextDay.measured) {
        rows.push([t('spend.totalRub'), `${approx}${moneyCell(nextDay.totalRub)} ${t('unit.rub')}`]);
        if (nextDay.rub !== null && nextDay.rub > 0) {
          rows.push([t('spend.rub'), `${moneyCell(nextDay.rub)} ${t('unit.rub')}`]);
        }
        if (nextDay.usdRub !== null && nextDay.usdRub > 0) {
          rows.push([t('spend.usdRub'), `${moneyCell(nextDay.usdRub)} ${t('unit.rub')}`]);
        }
        if (nextDay.creditsRub !== null && nextDay.creditsRub > 0) {
          rows.push([t('spend.creditsRub'), `${moneyCell(nextDay.creditsRub)} ${t('unit.rub')}`]);
        }
        if (nextDay.subscriptionsRub !== null && nextDay.subscriptionsRub > 0) {
          rows.push([t('spend.subscriptionsRub'), `${moneyCell(nextDay.subscriptionsRub)} ${t('unit.rub')}`]);
        }
        if (nextDay.unpricedRows > 0) {
          rows.push([t('spend.unpriced'), `${nextDay.unpricedRows}`]);
        }
      } else {
        const valueText = nextDay.totalRub !== null
          ? `${approx}${moneyCell(nextDay.totalRub)} ${t('unit.rub')}`
          : DASH;
        rows.push([t('spend.totalRub'), valueText]);
        rows.push(['', t('spend.notMeasured')]);
      }
      
      const tipHtml = tipCard(nextDay.date,
        nextDay.totalRub !== null ? `${approx}${moneyCell(nextDay.totalRub)} ${t('unit.rub')}` : null,
        nextDay.basis === 'provider' ? t('spend.basisProvider') : null,
        rows);
      
      openChartTip(tipHtml, box.left + center, box.top + 20);
    }
  });
}
