'use strict';

import { SVG_NS } from '../state.js';

export function svgEl(name, attrs, text) {
  const node = document.createElementNS(SVG_NS, name);
  if (attrs) {
    Object.keys(attrs).forEach((key) => node.setAttribute(key, attrs[key]));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

export function niceStep(max, floor = 1) {
  const raw = Math.max(floor, max) / 4;
  const power = Math.pow(10, Math.floor(Math.log10(raw)));
  const scaled = raw / power;
  const mult = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return Math.max(floor, mult * power);
}

export function hostWidth(host, fallback) {
  const width = host.clientWidth || fallback;
  return Math.max(280, width);
}

/* The summary always carries the full 12-week window. The chart trims leading
   and trailing empty buckets so a young ledger does not render as one bar in a
   field of nothing; the caption states how many buckets are shown. */
export function visibleBuckets(buckets) {
  const first = buckets.findIndex((bucket) => bucket.total > 0);
  if (first === -1) return { buckets, from: 0, trimmed: false };
  let last = buckets.length - 1;
  while (last > 0 && buckets[last].total === 0) last -= 1;
  const from = Math.max(0, first - 1);
  const to = Math.min(buckets.length - 1, last + 1);
  return { buckets: buckets.slice(from, to + 1), from, trimmed: from > 0 || to < buckets.length - 1 };
}
