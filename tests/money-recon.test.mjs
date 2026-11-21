// The reconciliation line under the hero and the "finite or dash" rule it rests on.
// Run with `node tests/money-recon.test.mjs`; it exits 1 on the first mismatch.

import assert from 'node:assert/strict';

const noop = () => {};
globalThis.document = {
  readyState: 'loading',
  addEventListener: noop,
  getElementById: () => null,
  querySelectorAll: () => [],
  querySelector: () => null,
};

const { state } = await import('../src/state.js');
const { reconciliationLine, finiteRub } = await import('../src/main.js');

const cases = [];
const check = (name, fn) => cases.push([name, fn]);

check('finiteRub keeps numbers and turns everything else into null', () => {
  assert.equal(finiteRub(31555.52), 31555.52);
  assert.equal(finiteRub(0), 0);
  for (const bad of [null, undefined, NaN, Infinity, '12', {}]) {
    assert.equal(finiteRub(bad), null);
  }
});

check('no estimate says "no data" and never prints a zero', () => {
  for (const [lang, word] of [['en', 'no data'], ['ru', 'нет данных']]) {
    state.lang = lang;
    const line = reconciliationLine({ confirmedRub: 100, estimatedRub: null });
    assert.ok(line.includes(word), line);
    assert.ok(!/(^|\s)0([.,]0+)?\s/.test(line.replace('100', '')), line);
  }
});

check('a finite estimate is prefixed with the approximation sign', () => {
  state.lang = 'en';
  const line = reconciliationLine({ confirmedRub: 100, estimatedRub: 25 });
  assert.ok(line.includes('\u2248 25.00'), line);
});

check('no-counter warning names the provider and falls back to the id', () => {
  state.lang = 'en';
  const named = reconciliationLine({ confirmedRub: 1, warnings: ['no-counter:deepseek'] });
  assert.ok(named.includes('no counter: DeepSeek'), named);
  const unknown = reconciliationLine({ confirmedRub: 1, warnings: ['no-counter:acme', 'other:x'] });
  assert.ok(unknown.includes('no counter: acme'), unknown);
  assert.ok(!unknown.includes('other'), unknown);
});

check('a missing block or a non-finite confirmedRub prints the dash', () => {
  state.lang = 'en';
  for (const block of [null, undefined, {}, { confirmedRub: null }, { confirmedRub: NaN }, { confirmedRub: '5' }]) {
    assert.equal(reconciliationLine(block), 'confirmed by counters \u2014');
  }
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
