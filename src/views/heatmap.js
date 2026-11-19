'use strict';

import { SVG_NS } from '../state.js';
import { DASH, esc, num, int, moneyCell } from '../format.js';
import { t } from '../i18n.js';
import { svgEl } from '../charts/svg.js';
import { tipCard, openChartTip, scheduleChartTipClose } from '../tips.js';
import { setCursorDay } from '../charts/cursor.js';
import { readStored, writeStored } from '../state.js';

const HEAT_KEY = 'harness.heat';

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
 * @param {object} day - activity day object
 * @param {object} spendDay - corresponding spend day or null
 * @returns {string}
 */
function activityTipHtml(day, spendDay) {
  const rows = [];
  
  // Spend summary
  if (spendDay && spendDay.measured && spendDay.totalRub !== null) {
    const approx = spendDay.estimated ? '\u2248 ' : '';
    rows.push([t('spend.totalRub'), `${approx}${moneyCell(spendDay.totalRub)} ${t('unit.rub')}`]);
    
    // Parts breakdown
    if (spendDay.rub !== null && spendDay.rub > 0) {
      rows.push([t('spend.rub'), `${moneyCell(spendDay.rub)} ${t('unit.rub')}`]);
    }
    if (spendDay.usdRub !== null && spendDay.usdRub > 0) {
      rows.push([t('spend.usdRub'), `${moneyCell(spendDay.usdRub)} ${t('unit.rub')}`]);
    }
    if (spendDay.creditsRub !== null && spendDay.creditsRub > 0) {
      rows.push([t('spend.creditsRub'), `${moneyCell(spendDay.creditsRub)} ${t('unit.rub')}`]);
    }
    if (spendDay.subscriptionsRub !== null && spendDay.subscriptionsRub > 0) {
      rows.push([t('spend.subscriptionsRub'), `${moneyCell(spendDay.subscriptionsRub)} ${t('unit.rub')}`]);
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
  
  const value = spendDay && spendDay.measured && spendDay.totalRub !== null
    ? `${spendDay.estimated ? '\u2248 ' : ''}${moneyCell(spendDay.totalRub)} ${t('unit.rub')}`
    : null;
  
  return tipCard(day.date, value, null, rows);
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
  const spend = summary.spend;
  
  if (!activity || !activity.days || !activity.days.length) {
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
  
  const days = activity.days;
  const spendDays = (spend && spend.days) || [];
  const range = activity.range;
  
  // Map spend days by date for quick lookup
  const spendByDate = new Map();
  spendDays.forEach((d) => spendByDate.set(d.date, d));
  
  // Compute grid dimensions
  const firstDate = new Date(range.from + 'T00:00:00Z');
  const lastDate = new Date(range.to + 'T00:00:00Z');
  
  // Find Monday of the week containing firstDate
  const firstMonday = new Date(firstDate);
  const firstDay = firstDate.getUTCDay();
  const daysToMonday = firstDay === 0 ? 6 : firstDay - 1;
  firstMonday.setUTCDate(firstDate.getUTCDate() - daysToMonday);
  
  // Find Sunday of the week containing lastDate
  const lastSunday = new Date(lastDate);
  const lastDay = lastDate.getUTCDay();
  const daysToSunday = lastDay === 0 ? 0 : 7 - lastDay;
  lastSunday.setUTCDate(lastDate.getUTCDate() + daysToSunday);
  
  // Total weeks
  const totalDays = Math.floor((lastSunday - firstMonday) / (24 * 60 * 60 * 1000)) + 1;
  const weeks = Math.max(8, Math.ceil(totalDays / 7));
  
  // Build date → day map
  const dayByDate = new Map();
  days.forEach((d) => dayByDate.set(d.date, d));
  
  // Collect values for quantile calculation
  const values = [];
  days.forEach((day) => {
    let value = 0;
    if (metric === 'spend') {
      const sd = spendByDate.get(day.date);
      if (sd && sd.measured && sd.totalRub !== null && sd.totalRub > 0) {
        value = sd.totalRub;
      }
    } else {
      // actions metric
      value = (day.dispatches || 0) + (day.sessions || 0) + (day.merged || 0);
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
  
  // Grid dimensions
  const cellSize = 11;
  const gap = 2;
  const labelWidth = 24;
  const labelHeight = 14;
  const W = labelWidth + weeks * (cellSize + gap);
  const H = labelHeight + 7 * (cellSize + gap);
  
  const svg = svgEl('svg', {
    width: W, height: H, viewBox: `0 0 ${W} ${H}`,
    class: 'heatmap-svg', role: 'img',
    'aria-label': t('heat.aria'),
  });
  
  // Month labels
  const monthLabels = [];
  for (let week = 0; week < weeks; week++) {
    const weekStart = new Date(firstMonday);
    weekStart.setUTCDate(firstMonday.getUTCDate() + week * 7);
    const monthStr = weekStart.toISOString().slice(5, 7); // MM
    const x = labelWidth + week * (cellSize + gap);
    if (week === 0 || monthStr !== monthLabels[monthLabels.length - 1]?.month) {
      monthLabels.push({ week, month: monthStr, x });
    }
  }
  
  monthLabels.forEach((ml) => {
    svg.appendChild(svgEl('text', {
      x: ml.x + cellSize / 2, y: 10, 'text-anchor': 'middle', class: 'label heat-month',
    }, ml.month));
  });
  
  // Weekday labels (Mon, Wed, Fri)
  const weekdayLabels = [
    { day: 0, label: t('heat.mon') },
    { day: 2, label: t('heat.wed') },
    { day: 4, label: t('heat.fri') },
  ];
  weekdayLabels.forEach((wd) => {
    const y = labelHeight + wd.day * (cellSize + gap) + cellSize / 2;
    svg.appendChild(svgEl('text', {
      x: labelWidth - 4, y: y + 3, 'text-anchor': 'end', class: 'label heat-weekday',
    }, wd.label));
  });
  
  // Render cells
  let selectedCell = null;
  
  for (let week = 0; week < weeks; week++) {
    for (let weekday = 0; weekday < 7; weekday++) {
      const cellDate = new Date(firstMonday);
      cellDate.setUTCDate(firstMonday.getUTCDate() + week * 7 + weekday);
      const dateStr = cellDate.toISOString().slice(0, 10);
      
      const x = labelWidth + week * (cellSize + gap);
      const y = labelHeight + weekday * (cellSize + gap);
      
      const day = dayByDate.get(dateStr);
      const spendDay = spendByDate.get(dateStr);
      
      // Check if date is within range
      const inRange = cellDate >= firstDate && cellDate <= lastDate;
      
      let value = 0;
      let cls = 'heat-empty';
      
      if (inRange && day) {
        if (metric === 'spend') {
          if (spendDay && spendDay.measured && spendDay.totalRub !== null) {
            value = spendDay.totalRub;
          }
        } else {
          value = (day.dispatches || 0) + (day.sessions || 0) + (day.merged || 0);
        }
        cls = colorForValue(value);
      }
      
      const cell = svgEl('rect', {
        class: `heat-cell ${cls}`,
        x, y, width: cellSize, height: cellSize, rx: 2,
        'data-date': dateStr,
        'data-in-range': inRange ? '1' : '0',
      });
      
      svg.appendChild(cell);
      
      if (inRange && day) {
        cell.style.cursor = 'pointer';
        
        cell.addEventListener('mouseenter', (event) => {
          const tipHtml = activityTipHtml(day, spendDay);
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
          setCursorDay(dateStr);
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
  
  // Title with stats
  if (titleHost) {
    const filledCells = days.length;
    titleHost.textContent = t('heat.title') + ` \u00b7 ${weeks} ${t('heat.weeks')}, ${filledCells} ${t('heat.filledDays')}`;
  }
  
  // Metric toggle handler
  if (metricToggle) {
    metricToggle.addEventListener('click', (event) => {
      const button = event.target.closest('button[data-metric]');
      if (!button) return;
      const newMetric = button.dataset.metric;
      if (newMetric === metric) return;
      writeStored(HEAT_KEY, newMetric);
      renderHeatmap(summary);
    });
  }
  
  // Keyboard navigation (attach once)
  if (!host.dataset.keyboardAttached) {
    host.dataset.keyboardAttached = 'true';
    host.setAttribute('tabindex', '0');
    host.addEventListener('keydown', (event) => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Enter'].includes(event.key)) return;
      event.preventDefault();
      
      const currentSvg = host.querySelector('.heatmap-svg');
      if (!currentSvg) return;
      
      const selectedCell = currentSvg.querySelector('.heat-cell.heat-selected');
      
      if (!selectedCell) {
        // Select first cell
        const firstCell = currentSvg.querySelector('.heat-cell[data-in-range="1"]');
        if (firstCell) {
          firstCell.classList.add('heat-selected');
          const date = firstCell.getAttribute('data-date');
          setCursorDay(date);
        }
        return;
      }
      
      if (event.key === 'Enter') {
        const date = selectedCell.getAttribute('data-date');
        setCursorDay(date);
        return;
      }
      
      // Navigate
      const allCells = Array.from(currentSvg.querySelectorAll('.heat-cell[data-in-range="1"]'));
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
      const targetCell = currentSvg.querySelector(`.heat-cell[data-date="${targetDateStr}"][data-in-range="1"]`);
      
      if (targetCell) {
        selectedCell.classList.remove('heat-selected');
        targetCell.classList.add('heat-selected');
        setCursorDay(targetDateStr);
        
        const day = dayByDate.get(targetDateStr);
        const spendDay = spendByDate.get(targetDateStr);
        if (day) {
          const rect = host.getBoundingClientRect();
          const tipHtml = activityTipHtml(day, spendDay);
          openChartTip(tipHtml, rect.left + rect.width / 2, rect.top + 20);
        }
      }
    });
  }
}
