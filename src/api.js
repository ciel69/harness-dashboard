'use strict';

/* The one place that talks to /api/state. Pure fetch: no timers, no DOM. */

const tags = new Map();

export async function fetchState(query, options) {
  const key = query || '';
  const headers = {};
  if (tags.has(key)) headers['If-None-Match'] = tags.get(key);
  const response = await fetch('/api/state' + key, Object.assign({ cache: 'no-store', headers }, options));
  const etag = response.headers.get('ETag');
  if (response.status === 304) return { status: 304, etag: etag || tags.get(key) || null, json: null };
  const json = await response.json();
  if (response.ok) {
    if (etag) tags.set(key, etag); else tags.delete(key);
  }
  return { status: response.status, etag, json };
}

export function forgetTags() {
  tags.clear();
}
