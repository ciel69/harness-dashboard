'use strict';

import { SVG_NS } from '../state.js';
import { DASH, esc, num, int, moneyCell } from '../format.js';
import { t } from '../i18n.js';
import { svgEl } from '../charts/svg.js';
import { tipCard, openChartTip, scheduleChartTipClose } from '../tips.js';
import { setCursorDay } from '../charts/cursor.js';
import { readStored, writeStored } from '../state.js';

const HEAT_KEY = 'harness.heat';

let keyboardAttached = false;

/**
 * Quantile boundaries for non-zero values.
 * @param {number[]} values - non-zero values
 * @returns {number[]} - five boundaries [20%, 40%, 60%, 80%, 100%]
 */
function heatSteps(values) {
  if (!values || !values.length) return [0, 0, 0, 0, 0];
  const sorted = [...values].sort((a, b) => a - b);
  const q = (pct) => {
    const idx = Math.ceil((pct / 100) * sorted.length) - 1;
    return sorted[Math.max(0, idx)];
  };
  return [q(20), q(40), q(60), q(80), sorted[sorted.length - 1]];
}

/**
 * Tooltip HTML for an activity day.
 * @param {object} day - activity day object (from year.days[] with spend fields merged)
 * @returns {string}
 */
function activityTipHtml(day) {
  const rows = [];
  const date = day.date;
  
  const rub = day.spendRub !== null && day.spendRub !== undefined ? day.spendRub : day.totalRub;
  
  // Spend summary with parts breakdown
  if (day.measured && rub !== null) {
    const approx = day.estimated ? '\u2248 ' : '';
    rows.push([t('spend.totalRub'), `${approx}${moneyCell(rub)} ${t('unit.rub')}`]);
    
    // Parts breakdown (each with ≈ when estimated, only if > 0)
    if (day.rub !== null && day.rub > 0) {
      rows.push([t('spend.rub'), `${approx}${moneyCell(day.rub)} ${t('unit.rub')}`]);
    }
    if (day.usdRub !== null && day.usdRub > 0) {
      rows.push([t('spend.usdRub'), `${approx}${moneyCell(day.usdRub)} ${t('unit.rub')}`]);
    }
    if (day.creditsRub !== null && day.creditsRub > 0) {
      rows.push([t('spend.creditsRub'), `${approx}${moneyCell(day.creditsRub)} ${t('unit.rub')}`]);
    }
    if (day.subscriptionsRub !== null && day.subscriptionsRub > 0) {
      rows.push([t('spend.subscriptionsRub'), `${approx}${moneyCell(day.subscriptionsRub)} ${t('unit.rub')}`]);
    }
  } else {
    rows.push([t('spend.totalRub'), t('spend.notMeasured')]);
  }
  
  // Activity metrics
  rows.push(['', '']); // separator
  rows.push([t('heat.dispatches'), day.dispatches ?? DASH]);
  rows.push([t('heat.merged'), day.merged ?? DASH]);
  rows.push([t('heat.sessions'), day.sessions ?? DASH]);
  rows.push([t('heat.requests'), day.requests !== null ? int(day.requests) : DASH]);
  rows.push([t('heat.gates'), day.gates ?? DASH]);
  rows.push([t('heat.credits'), day.credits !== null ? num(day.credits, 1) : DASH]);
  
  // Top repos
  if (day.topRepos && day.topRepos.length > 0) {
    rows.push(['', '']); // separator
    const escapedRepos = day.topRepos.slice(0, 3).map((repo) => esc(repo)).join(', ');
    rows.push([t('heat.topRepos'), escapedRepos]);
  }
  
  const value = day.measured && rub !== null
    ? `${day.estimated ? '\u2248 ' : ''}${moneyCell(rub)} ${t('unit.rub')}`
    : null;
  
  return tipCard(date, value, null, rows);
}

/**
 * Render the activity heatmap.
 * @param {object} summary - summary object with activity and spend data
 */
export function renderHeatmap(summary) {
  const host = document.getElementById('heatmap-grid');
  const legendHost = document.getElementById('heatmap-legend');
  const titleHost = document.getElementById('heatmap-title');
  
  if (!host) return;
  
  host.innerHTML = '';
  
  const activity = summary.activity;
  
  // Use year data if available, fallback to days for old server
  const yearData = activity && activity.year;
  const daysData = activity && activity.days;
  
  if (!yearData && !daysData) {
    host.innerHTML = `<p class="chart-empty">${esc(t('heat.noData'))}</p>`;
    return;
  }
  
  // Extract data: prefer year, fallback to days
  const days = yearData ? yearData.days : daysData;
  const from = yearData ? yearData.from : (activity.range ? activity.range.from : null);
  const to = yearData ? yearData.to : (activity.range ? activity.range.to : null);
  const activeDays = yearData ? yearData.activeDays : days.filter(d => (d.actions || 0) > 0).length;
  const totalActions = yearData ? yearData.totalActions : days.reduce((sum, d) => sum + (d.actions || 0), 0);
  
  if (!days || !days.length || !from) {
    host.innerHTML = `<p class="chart-empty">${esc(t('heat.noData'))}</p>`;
    return;
  }
  
  // Load metric preference
  let metric = readStored(HEAT_KEY, ['spend', 'actions']) || 'spend';
  if (metric !== 'spend' && metric !== 'actions') metric = 'spend';
  
  // Sync toggle buttons
  const metricToggle = document.getElementById('heatmap-metric');
  if (metricToggle) {
    metricToggle.querySelectorAll('button').forEach((btn) => {
      btn.classList.toggle('on', btn.dataset.metric === metric);
      btn.setAttribute('aria-pressed', String(btn.dataset.metric === metric));
    });
  }
  
  // Build date → day map
  const dayByDate = new Map();
  days.forEach((d) => dayByDate.set(d.date, d));
  
  // Build spend map for tooltip (merge spend fields into day objects)
  const spendDays = (summary.spend && summary.spend.days) || [];
  const spendByDate = new Map();
  spendDays.forEach((sd) => spendByDate.set(sd.date, sd));
  
  // Merge spend data into days for tooltip
  days.forEach((day) => {
    const spendDay = spendByDate.get(day.date);
    if (spendDay) {
      day.totalRub = spendDay.totalRub;
      day.rub = spendDay.rub;
      day.usdRub = spendDay.usdRub;
      day.creditsRub = spendDay.creditsRub;
      day.subscriptionsRub = spendDay.subscriptionsRub;
      day.estimated = spendDay.estimated;
      if (!day.measured) day.measured = spendDay.measured;
    }
  });
  
  // Collect values for quantile calculation (only non-zero measured days)
  const values = [];
  days.forEach((day) => {
    let value = 0;
    if (metric === 'spend') {
      const rub = day.spendRub !== null && day.spendRub !== undefined ? day.spendRub : day.totalRub;
      if (day.measured && rub !== null && rub > 0) {
        value = rub;
      }
    } else {
      // actions metric
      value = day.actions || 0;
    }
    if (value > 0) values.push(value);
  });
  
  const steps = heatSteps(values);
  
  // Determine color for a value
  const colorForValue = (value) => {
    if (!Number.isFinite(value) || value <= 0) return 'heat-empty';
    if (value <= steps[0]) return 'heat-1';
    if (value <= steps[1]) return 'heat-2';
    if (value <= steps[2]) return 'heat-3';
    if (value <= steps[3]) return 'heat-4';
    return 'heat-5';
  };
  
  // Grid dimensions: 53 weeks × 7 days (or less for fallback)
  const cellSize = 12;
  const gap = 3;
  const weekdayGutterWidth = 30;
  const monthBandHeight = 18;
  
  // Calculate weeks from data
  const firstMonday = new Date(from + 'T00:00:00Z');
  const lastDate = new Date(to + 'T00:00:00Z');
  const totalDays = Math.floor((lastDate - firstMonday) / (24 * 60 * 60 * 1000)) + 1;
  const weeks = Math.ceil(totalDays / 7);
  
  const gridWidth = weeks * (cellSize + gap) - gap;
  const W = weekdayGutterWidth + gridWidth + gap;
  const H = monthBandHeight + 7 * (cellSize + gap) - gap;
  
  const svg = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`,
    class: 'heatmap-svg', role: 'img',
    'aria-label': t('heat.aria'),
  });
  
  // Month labels using Intl.DateTimeFormat (no hardcoded language)
  const monthFormatter = new Intl.DateTimeFormat(document.documentElement.lang || 'en', { month: 'short' });
  
  const monthLabels = [];
  for (let week = 0; week < weeks; week++) {
    const weekStart = new Date(firstMonday);
    weekStart.setUTCDate(firstMonday.getUTCDate() + week * 7);
    const monthIndex = weekStart.getUTCMonth();
    const x = weekdayGutterWidth + week * (cellSize + gap);
    
    if (week === 0 || (monthLabels.length > 0 && monthLabels[monthLabels.length - 1].monthIndex !== monthIndex)) {
      const monthName = monthFormatter.format(new Date(weekStart.getUTCFullYear(), weekStart.getUTCMonth(), 1));
      monthLabels.push({ week, monthIndex, monthName, x });
    }
  }
  
  monthLabels.forEach((ml) => {
    svg.appendChild(svgEl('text', {
      x: ml.x + cellSize / 2, y: 12, 'text-anchor': 'middle', class: 'label heat-month',
    }, ml.monthName));
  });
  
  // Weekday labels (Mon, Wed, Fri on rows 0, 2, 4)
  const weekdayLabels = [
    { day: 0, label: t('heat.mon') },
    { day: 2, label: t('heat.wed') },
    { day: 4, label: t('heat.fri') },
  ];
  weekdayLabels.forEach((wd) => {
    const y = monthBandHeight + wd.day * (cellSize + gap) + cellSize / 2;
    svg.appendChild(svgEl('text', {
      x: weekdayGutterWidth - 6, y: y + 4, 'text-anchor': 'end', class: 'label heat-weekday',
    }, wd.label));
  });
  
  // Get charts window for cursor check (summary.spend.days range)
  const chartsWindow = spendDays.length > 0
    ? { from: spendDays[0].date, to: spendDays[spendDays.length - 1].date }
    : null;
  
  // Render cells
  let selectedCell = null;
  let cellsInChartsWindow = 0;
  
  for (let week = 0; week < weeks; week++) {
    for (let weekday = 0; weekday < 7; weekday++) {
      const cellDate = new Date(firstMonday);
      cellDate.setUTCDate(firstMonday.getUTCDate() + week * 7 + weekday);
      const dateStr = cellDate.toISOString().slice(0, 10);
      
      const x = weekdayGutterWidth + week * (cellSize + gap);
      const y = monthBandHeight + weekday * (cellSize + gap);
      
      const day = dayByDate.get(dateStr);
      
      let value = 0;
      let cls = 'heat-empty';
      
      if (day) {
        if (metric === 'spend') {
          const rub = day.spendRub !== null && day.spendRub !== undefined ? day.spendRub : day.totalRub;
          if (day.measured && rub !== null) {
            value = rub;
          }
        } else {
          value = day.actions || 0;
        }
        cls = colorForValue(value);
      }
      
      // Check if in charts window
      const inChartsWindow = chartsWindow && dateStr >= chartsWindow.from && dateStr <= chartsWindow.to;
      if (inChartsWindow) cellsInChartsWindow++;
      
      const cell = svgEl('rect', {
        class: `heat-cell ${cls}`,
        x, y, width: cellSize, height: cellSize, rx: 2,
        'data-date': dateStr,
        'data-in-window': inChartsWindow ? '1' : '0',
      });
      
      svg.appendChild(cell);
      
      if (day) {
        cell.style.cursor = 'pointer';
        
        cell.addEventListener('mouseenter', (event) => {
          const tipHtml = activityTipHtml(day);
          openChartTip(tipHtml, event.clientX, event.clientY);
        });
        
        cell.addEventListener('mouseleave', () => {
          scheduleChartTipClose();
        });
        
        cell.addEventListener('click', () => {
          if (selectedCell) {
            selectedCell.classList.remove('heat-selected');
          }
          cell.classList.add('heat-selected');
          selectedCell = cell;
          
          // Only setCursorDay if date is in charts window
          if (inChartsWindow) {
            setCursorDay(dateStr);
          }
        });
      }
    }
  }
  
  host.appendChild(svg);
  
  // Legend
  if (legendHost) {
    const metricLabel = metric === 'spend' ? t('heat.metricSpend') : t('heat.metricActions');
    legendHost.innerHTML = `
      <span class="heat-legend-label">${esc(t('heat.legendLess'))}</span>
      <span class="heat-legend-cells">
        <i class="heat-cell heat-empty"></i>
        <i class="heat-cell heat-1"></i>
        <i class="heat-cell heat-2"></i>
        <i class="heat-cell heat-3"></i>
        <i class="heat-cell heat-4"></i>
        <i class="heat-cell heat-5"></i>
      </span>
      <span class="heat-legend-label">${esc(t('heat.legendMore'))}</span>
      <span class="heat-legend-metric">\u00b7 ${esc(metricLabel)}</span>
    `;
  }
  
  // Title with stats using i18n template
  if (titleHost) {
    titleHost.textContent = t('heat.yearTitle', { days: activeDays, actions: totalActions });
  }
  
  // Metric toggle handler (attach once)
  if (metricToggle && !metricToggle.dataset.handlerAttached) {
    metricToggle.dataset.handlerAttached = 'true';
    metricToggle.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-metric]');
      if (!button) return;
      const newMetric = button.dataset.metric;
      // Read current metric from storage at click time (do not capture in closure)
      const current = readStored(HEAT_KEY, ['spend', 'actions']) || 'spend';
      if (newMetric === current) return;
      writeStored(HEAT_KEY, newMetric);
      renderHeatmap(summary);
    });
  }
  
  // Keyboard navigation (attach once globally)
  if (!keyboardAttached) {
    keyboardAttached = true;
    host.setAttribute('tabindex', '0');
    host.addEventListener('keydown', (event) => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Enter'].includes(event.key)) return;
      event.preventDefault();
      
      const currentSvg = host.querySelector('.heatmap-svg');
      if (!currentSvg) return;
      
      const selectedCell = currentSvg.querySelector('.heat-cell.heat-selected');
      
      if (!selectedCell) {
        // Select first filled cell
        const firstCell = Array.from(currentSvg.querySelectorAll('.heat-cell')).find(
          (cell) => !cell.classList.contains('heat-empty')
        );
        if (firstCell) {
          firstCell.classList.add('heat-selected');
          const date = firstCell.getAttribute('data-date');
          const inWindow = firstCell.getAttribute('data-in-window') === '1';
          if (inWindow) setCursorDay(date);
        }
        return;
      }
      
      if (event.key === 'Enter') {
        const date = selectedCell.getAttribute('data-date');
        const inWindow = selectedCell.getAttribute('data-in-window') === '1';
        if (inWindow) setCursorDay(date);
        return;
      }
      
      // Navigate
      const currentDate = new Date(selectedCell.getAttribute('data-date') + 'T00:00:00Z');
      let targetDate = new Date(currentDate);
      
      if (event.key === 'ArrowLeft') {
        targetDate.setUTCDate(currentDate.getUTCDate() - 7);
      } else if (event.key === 'ArrowRight') {
        targetDate.setUTCDate(currentDate.getUTCDate() + 7);
      } else if (event.key === 'ArrowUp') {
        targetDate.setUTCDate(currentDate.getUTCDate() - 1);
      } else if (event.key === 'ArrowDown') {
        targetDate.setUTCDate(currentDate.getUTCDate() + 1);
      }
      
      const targetDateStr = targetDate.toISOString().slice(0, 10);
      const targetCell = currentSvg.querySelector(`.heat-cell[data-date="${targetDateStr}"]`);
      
      if (targetCell) {
        selectedCell.classList.remove('heat-selected');
        targetCell.classList.add('heat-selected');
        
        const inWindow = targetCell.getAttribute('data-in-window') === '1';
        if (inWindow) setCursorDay(targetDateStr);
        
        const day = dayByDate.get(targetDateStr);
        if (day) {
          const rect = host.getBoundingClientRect();
          const tipHtml = activityTipHtml(day);
          openChartTip(tipHtml, rect.left + rect.width / 2, rect.top + 20);
        }
      }
    });
  }
  
  // Store data for keyboard handler
  host._yearData = { dayByDate, cellsInChartsWindow };
}
