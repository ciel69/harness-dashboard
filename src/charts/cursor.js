'use strict';

/* Shared cursor for multiple charts: both efficiency and spend follow the same day. */

const cursors = new Map();
let currentDay = null;

export function registerCursor(name, fn) {
  cursors.set(name, fn);
}

export function setCursorDay(date) {
  if (currentDay === date) return;
  currentDay = date;
  cursors.forEach((fn) => fn(date));
}

export function getCursorDay() {
  return currentDay;
}
