// The efficiency matrix on the Agents screen (telemetry-plane task 12).
// Run with `node tests/efficiency-matrix.test.mjs`; it prints one line per check
// and exits 1 on the first failure. The block below is the shape
// `views/efficiency_matrix.py` writes (`tests/test_efficiency_matrix.py` pins
// those keys), so the client is checked against the contract, not against itself.

import assert from 'node:assert/strict';

const noop = () => {};
const fake = () => ({ innerHTML: '', hidden: false, textContent: '', contains: () => false, addEventListener: noop });
const nodes = {};
globalThis.document = {
  readyState: 'loading',
  addEventListener: noop,
  getElementById: (id) => (nodes[id] = nodes[id] || fake()),
  querySelectorAll: () => [],
  querySelector: () => null,
  activeElement: null,
};

const { state } = await import('../src/state.js');
const { I18N } = await import('../src/i18n.js');
const { effBodyHtml, sessionsHtml, initEffMatrix, renderEffMatrix } = await import('../src/views/effmatrix.js');
const { dayTipHtml } = await import('../src/tips.js');

const cases = [];
const check = (name, fn) => cases.push([name, fn]);

const sample = (n) => ({ tasks: n, needed: 5 });
const cell = (extra) => ({
  tasks: 6, merged: 6, effScore: 91.5, effSample: sample(6), spendRub: 60, rubKind: 'measured',
  rubPerMerge: 10, rubPerMergeKind: 'measured', residual: 0, ...extra,
});
const session = (title, extra) => ({
  id: title, kind: 'session', title, at: '2026-11-10T10:00:00Z', origin: 'dispatch',
  outcome: 'merged', rub: 10, rubKind: 'measured', ...extra,
});

/* backend works in alpha (6 tasks) and beta (3 tasks); reviewer only in beta. */
const block = () => ({
  version: 'v1',
  samples: { tasks: 10, minSample: 5, version: 'v1' },
  agents: [
    { agent: 'backend', tasks: 9, merged: 9, effScore: 88, effSample: sample(9), spendRub: 90, rubKind: 'measured',
      rubPerMerge: 10, rubPerMergeKind: 'measured', mergeShare: 0.9, spendShare: 0.9, efficiencyRatio: 1 },
    { agent: 'reviewer', tasks: 1, merged: 1, effScore: null, effSample: sample(1), spendRub: 5, rubKind: 'estimate',
      rubPerMerge: 5, rubPerMergeKind: 'estimate', mergeShare: 0.1, spendShare: 0.05, efficiencyRatio: 2 },
  ],
  other: { agent: 'owner', tasks: 2, merged: 0, effScore: null, spendRub: 4, rubKind: 'measured',
    mergeShare: 0, spendShare: 0.04, efficiencyRatio: null },
  total: { spendRub: 99, rubKind: 'estimate', tasks: 12, merged: 10 },
  residual: 0,
  matrix: {
    version: 'v1',
    agents: ['backend', 'reviewer'],
    projects: ['alpha', 'beta'],
    cells: {
      backend: {
        alpha: cell({ sessions: [session('alpha-one'), session('alpha-two')], sessionsTotal: 40 }),
        beta: cell({ tasks: 3, merged: 3, effScore: null, effSample: sample(3), spendRub: 30,
          rubPerMerge: 10, sessions: [session('beta-only')], sessionsTotal: 1 }),
      },
      reviewer: { beta: cell({ tasks: 1, merged: 1, effScore: null, effSample: sample(1), spendRub: 5,
        rubKind: 'estimate', rubPerMerge: 5, rubPerMergeKind: 'estimate', sessions: [], sessionsTotal: 1 }) },
    },
    totalRow: { alpha: cell(), beta: cell({ tasks: 4, merged: 4, spendRub: 35, residual: 0.0001 }) },
    totalCol: { backend: cell({ tasks: 9, merged: 9, spendRub: 90 }), reviewer: cell({ tasks: 1, merged: 1, spendRub: 5 }) },
    grand: cell({ tasks: 10, merged: 10, spendRub: 95 }),
    owner: { cells: { alpha: { tasks: 2, merged: 0, spendRub: 4, rubKind: 'measured', sessions: [session('owner-one')], sessionsTotal: 2 } },
      total: { tasks: 2, merged: 0, spendRub: 4, rubKind: 'measured' } },
    residual: 0,
  },
});

const tds = (html) => html.match(/<td[\s\S]*?<\/td>/g) || [];

check('every effm key exists in both locales with the same placeholders', () => {
  const holders = (text) => [...String(text).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');
  const keys = Object.keys(I18N.en).filter((key) => key.startsWith('effm.') || key === 'eff.brief');
  assert.ok(keys.length > 30, 'the effm dictionary is missing');
  for (const key of keys) {
    assert.ok(I18N.ru[key] !== undefined, `ru lacks ${key}`);
    assert.equal(holders(I18N.ru[key]), holders(I18N.en[key]), `placeholders differ in ${key}`);
  }
  for (const key of Object.keys(I18N.ru).filter((k) => k.startsWith('effm.'))) {
    assert.ok(I18N.en[key] !== undefined, `en lacks ${key}`);
  }
});

check('the toggle switches between the pooled table and the matrix', () => {
  state.lang = 'en';
  state.effPair = null;
  const pooled = effBodyHtml(block(), 'total');
  const matrix = effBodyHtml(block(), 'projects');
  assert.ok(!pooled.includes('eff-matrix') && pooled.includes('backend') && pooled.includes('Merge share'));
  assert.ok(matrix.includes('eff-matrix') && matrix.includes('<th>alpha</th>') && matrix.includes('<th>beta</th>'));
  assert.ok(matrix.includes('<th>Total</th>') && matrix.includes('eff-totals'));
});

check('a pair the agent never worked in is a dash, never a zero', () => {
  for (const lang of ['en', 'ru']) {
    state.lang = lang;
    const row = effBodyHtml(block(), 'projects').match(/<tr><td class="agent-name"><div class="mono strong">reviewer[\s\S]*?<\/tr>/)[0];
    const alpha = tds(row)[1];
    assert.ok(alpha.includes('eff-empty') && alpha.includes('\u2014'), alpha);
    assert.ok(!/\b0(\.0)?\s?%/.test(alpha), `a zero was printed: ${alpha}`);
  }
});

check('a group under the floor says too little data with its count, in both locales', () => {
  state.lang = 'en';
  assert.ok(effBodyHtml(block(), 'projects').includes('too little data \u00b7 3 of 5'));
  state.lang = 'ru';
  assert.ok(effBodyHtml(block(), 'projects').includes('мало данных \u00b7 3 из 5'));
});

check('every printed score and price carries the version badge', () => {
  state.lang = 'en';
  const html = effBodyHtml(block(), 'projects');
  const scores = html.match(/eff-score mono">[^<]*%<\/span>/g) || [];
  assert.ok(scores.length >= 3);
  assert.equal((html.match(/eff-score mono">[^<]*%<\/span><span class="ver"[^>]*>v1<\/span>/g) || []).length, scores.length);
  const prices = html.match(/per merge<\/span>/g) || [];
  assert.equal((html.match(/per merge<\/span><span class="ver"[^>]*>v1<\/span>/g) || []).length, prices.length);
});

check('a block with no version prints no number at all', () => {
  const bare = block();
  delete bare.version;
  const html = effBodyHtml(bare, 'projects');
  assert.ok(!/\d/.test(html.replace(/<[^>]*>/g, '')), html);
});

check('the Total row prints its residual when the sum does not close, and only then', () => {
  state.lang = 'en';
  const html = effBodyHtml(block(), 'projects');
  assert.equal((html.match(/residual 0\.0001/g) || []).length, 1, 'the open total must name its penny once');
  assert.ok(!html.includes('residual 0.0000'), 'a closed total printed a residual');
  assert.ok(html.includes('Agents 95.0000') && html.includes('= harness 99.0000'));
});

check('a click on a cell lists exactly that pair, not the agent everywhere', () => {
  state.lang = 'en';
  state.effPair = { agent: 'backend', project: 'alpha', owner: false };
  const opened = sessionsHtml(block());
  assert.ok(opened.includes('alpha-one') && opened.includes('alpha-two'));
  assert.ok(!opened.includes('beta-only'), 'a session of another project leaked in');
  assert.ok(opened.includes('shown 2 of 40'), 'a capped list must say it is capped');
  state.effPair = { agent: 'backend', project: 'beta', owner: false };
  assert.ok(sessionsHtml(block()).includes('beta-only') && !sessionsHtml(block()).includes('alpha-one'));
  state.effPair = { agent: 'reviewer', project: 'alpha', owner: false };
  assert.equal(sessionsHtml(block()), '', 'a pair with no cell opened a list');
});

check('the owner is a separate row, never scored, and its cell opens its own sessions', () => {
  state.lang = 'en';
  const html = effBodyHtml(block(), 'projects');
  const owner = html.match(/<tbody class="eff-owner">[\s\S]*?<\/tbody>/)[0];
  assert.ok(!owner.includes('eff-score') && owner.includes('not scored'));
  state.effPair = { agent: '', project: 'alpha', owner: true };
  assert.ok(sessionsHtml(block()).includes('owner-one'));
});

check('the toggle and a cell click change state through the panel handler', () => {
  let handler = null;
  nodes['eff-panel'] = { addEventListener: (_type, fn) => { handler = fn; } };
  state.data = { summary: { efficiency: block() } };
  state.effMode = 'total';
  state.effPair = null;
  initEffMatrix();
  const click = (hit) => handler({ target: { closest: (selector) => hit[selector] || null } });
  click({ '#eff-mode button[data-mode]': { dataset: { mode: 'projects' } } });
  assert.equal(state.effMode, 'projects');
  const cellHit = { 'button[data-eff-project]': { dataset: { effAgent: 'backend', effProject: 'alpha', effOwner: '' } } };
  click(cellHit);
  assert.deepEqual(state.effPair, { agent: 'backend', project: 'alpha', owner: false });
  assert.equal(nodes['eff-sessions'].hidden, false);
  click(cellHit);
  assert.equal(state.effPair, null, 'a second click on the same cell closes it');
  click({ '#eff-mode button[data-mode]': { dataset: { mode: 'total' } } });
  assert.equal(state.effMode, 'total');
  renderEffMatrix();
  assert.equal(nodes['eff-sessions'].hidden, true);
});

check('the trend tooltip carries the same version badge', () => {
  state.lang = 'en';
  state.data = { summary: { efficiency: block() } };
  const bucket = { start: '2026-11-10', eff: 80, effFactors: {}, merged: 1, total: 2, fix: 0, workCount: 0, workSum: 0,
    contTasks: 0, violationRows: 0, pricedMerged: 0, tokensMerged: 0 };
  assert.ok(/tip-score[^>]*>80\.0<small>%<\/small><span class="ver"[^>]*>v1<\/span>/.test(dayTipHtml(bucket, 70)));
});

let failures = 0;
for (const [name, fn] of cases) {
  try {
    fn();
    console.log(`ok   ${name}`);
  } catch (error) {
    failures += 1;
    console.error(`FAIL ${name}: ${error.message}`);
  }
}
if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
console.log('\nall checks passed');
