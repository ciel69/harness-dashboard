// The provider caption under the spend chart: one line per provider, then the
// total. Run with `node tests/spend-providers.test.mjs`; it prints the rendered
// text of every fixture in both locales and exits 1 on the first mismatch.
//
// The module under test is the client bundle's entry, which touches `document`
// on import. A two-property stub keeps `init()` from running: it is registered
// for DOMContentLoaded and never fired here.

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
const { providerBlockView, providerLineView } = await import('../src/main.js');

const TODAY = '2026-11-20T09:00:00Z';

function render(fixture, lang) {
  state.lang = lang;
  return providerBlockView(fixture, TODAY).lines;
}

/* The data as the backend task ls-25 delivers it. */
const twoProviders = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: 189.9468, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: 0.70, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: 189.9468,
};

/* A server older than the list: one PlusVibe account line, nothing else. */
const oldSingle = {
  provider: {
    at: '2026-11-20T08:40:00Z', spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: 'RUB', source: 'provider',
  },
  measuredTodayRub: 404.5862,
  unattributedTodayRub: 189.9468,
};

/* A server older than the list, with the same figure on the single line and a
   day it could not attribute at all. */
const oldSingleHoles = {
  provider: {
    at: '2026-11-20T08:40:00Z', spendTodayRub: 594.533, spendMonthRub: 1271.02,
    requestsToday: 2520, balanceRub: 864.07, currency: 'RUB', source: 'provider',
  },
  measuredTodayRub: null,
  unattributedTodayRub: null,
};

/* No gap for the priced provider, no balance at all for DeepSeek, and the
   totals the server did not send. */
const holes = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 594.533, measuredTodayRub: 404.5862,
      gapRub: null, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 17.3748,
      gapRub: null, balanceRub: null, balanceUsd: null, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 594.533,
  totalMeasuredTodayRub: 422.0,
  totalGapRub: null,
};

/* One provider publishes a daily figure and one does not: the total names the
   providers it could not include, so "attributed" may legitimately exceed the
   provider figure without the line reading as a mistake. */
const oneWithOneWithout = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 699.92, measuredTodayRub: 429.09,
      gapRub: 270.83, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 287.23,
      gapRub: 0.55, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 699.92,
  totalMeasuredTodayRub: 716.32,
  totalGapRub: 270.83,
};

/* Every provider published its figure: nothing is missing from the sum, so the
   total keeps the plain three-part sentence. */
const allWithFigures = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 500, measuredTodayRub: 400,
      gapRub: 100, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: 20, measuredTodayRub: 19,
      gapRub: 1, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 520,
  totalMeasuredTodayRub: 419,
  totalGapRub: 101,
};

/* Two providers without a figure out of three: the suffix carries a count, not
   a yes/no, so it cannot be satisfied by a flag. */
const twoWithoutFigures = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 300, measuredTodayRub: 300,
      gapRub: 0, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: null,
      gapRub: null, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
    {
      id: 'routerai', currency: 'RUB', providerTodayRub: null, measuredTodayRub: 10,
      gapRub: null, balanceRub: 50, balanceUsd: null, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 300,
  totalMeasuredTodayRub: 310,
  totalGapRub: 0,
};

/* Nothing the server could measure today: the list is there, every figure is
   not, and the total prints its own words instead of a zero. The suffix still
   counts the providers the sum could not include - the rule keys on the entries,
   not on whether a total survived, and it is the same sentence either way. */
const nothingMeasured = {
  providers: [
    { id: 'plusvibe', currency: 'RUB', providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
    { id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: null, gapRub: null, balanceRub: null, balanceUsd: null },
  ],
  totalProviderTodayRub: null,
  totalMeasuredTodayRub: null,
  totalGapRub: null,
};

const expected = {
  'two-providers': {
    ru: [
      'PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd',
      'DeepSeek: распределено 17.37 \u20bd \u00b7 баланс 0.70 $ \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер 594.53 \u20bd + 1 без дневной цифры \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено 189.95 \u20bd',
    ],
    en: [
      'PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd',
      'DeepSeek: attributed 17.37 \u20bd \u00b7 balance 0.70 $ \u00b7 the provider does not publish a daily figure',
      'total: provider 594.53 \u20bd + 1 without a daily figure \u00b7 attributed 422.00 \u20bd \u00b7 unattributed 189.95 \u20bd',
    ],
  },
  'one-with-one-without': {
    ru: [
      'PlusVibe: провайдер 699.92 \u20bd \u00b7 распределено 429.09 \u20bd \u00b7 не отнесено 270.83 \u20bd',
      'DeepSeek: распределено 287.23 \u20bd \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер 699.92 \u20bd + 1 без дневной цифры \u00b7 распределено 716.32 \u20bd \u00b7 не отнесено 270.83 \u20bd',
    ],
    en: [
      'PlusVibe: provider 699.92 \u20bd \u00b7 attributed 429.09 \u20bd \u00b7 unattributed 270.83 \u20bd',
      'DeepSeek: attributed 287.23 \u20bd \u00b7 balance 0.55 $ \u00b7 the provider does not publish a daily figure',
      'total: provider 699.92 \u20bd + 1 without a daily figure \u00b7 attributed 716.32 \u20bd \u00b7 unattributed 270.83 \u20bd',
    ],
  },
  'all-with-figures': {
    ru: [
      'PlusVibe: провайдер 500.00 \u20bd \u00b7 распределено 400.00 \u20bd \u00b7 не отнесено 100.00 \u20bd',
      'DeepSeek: провайдер 20.00 \u20bd \u00b7 распределено 19.00 \u20bd \u00b7 не отнесено 1.00 \u20bd',
      'итого: провайдер 520.00 \u20bd \u00b7 распределено 419.00 \u20bd \u00b7 не отнесено 101.00 \u20bd',
    ],
    en: [
      'PlusVibe: provider 500.00 \u20bd \u00b7 attributed 400.00 \u20bd \u00b7 unattributed 100.00 \u20bd',
      'DeepSeek: provider 20.00 \u20bd \u00b7 attributed 19.00 \u20bd \u00b7 unattributed 1.00 \u20bd',
      'total: provider 520.00 \u20bd \u00b7 attributed 419.00 \u20bd \u00b7 unattributed 101.00 \u20bd',
    ],
  },
  'two-without-figures': {
    ru: [
      'PlusVibe: провайдер 300.00 \u20bd \u00b7 распределено 300.00 \u20bd \u00b7 не отнесено 0.00 \u20bd',
      'DeepSeek: распределено не измерено \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт',
      'routerai: провайдер не измерено \u00b7 распределено 10.00 \u20bd \u00b7 не отнесено не измерено',
      'итого: провайдер 300.00 \u20bd + 2 без дневной цифры \u00b7 распределено 310.00 \u20bd \u00b7 не отнесено 0.00 \u20bd',
    ],
    en: [
      'PlusVibe: provider 300.00 \u20bd \u00b7 attributed 300.00 \u20bd \u00b7 unattributed 0.00 \u20bd',
      'DeepSeek: attributed not measured \u00b7 balance 0.55 $ \u00b7 the provider does not publish a daily figure',
      'routerai: provider not measured \u00b7 attributed 10.00 \u20bd \u00b7 unattributed not measured',
      'total: provider 300.00 \u20bd + 2 without a daily figure \u00b7 attributed 310.00 \u20bd \u00b7 unattributed 0.00 \u20bd',
    ],
  },
  'old-single': {
    ru: ['провайдер: 594.53 \u20bd сегодня \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено 189.95 \u20bd'],
    en: ['provider: 594.53 \u20bd today \u00b7 attributed 404.59 \u20bd \u00b7 unattributed 189.95 \u20bd'],
  },
  'old-single-holes': {
    ru: ['провайдер: 594.53 \u20bd сегодня \u00b7 распределено не измерено \u00b7 не отнесено не измерено'],
    en: ['provider: 594.53 \u20bd today \u00b7 attributed not measured \u00b7 unattributed not measured'],
  },
  holes: {
    ru: [
      'PlusVibe: провайдер 594.53 \u20bd \u00b7 распределено 404.59 \u20bd \u00b7 не отнесено не измерено',
      'DeepSeek: распределено 17.37 \u20bd \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер 594.53 \u20bd + 1 без дневной цифры \u00b7 распределено 422.00 \u20bd \u00b7 не отнесено не измерено',
    ],
    en: [
      'PlusVibe: provider 594.53 \u20bd \u00b7 attributed 404.59 \u20bd \u00b7 unattributed not measured',
      'DeepSeek: attributed 17.37 \u20bd \u00b7 balance not measured \u00b7 the provider does not publish a daily figure',
      'total: provider 594.53 \u20bd + 1 without a daily figure \u00b7 attributed 422.00 \u20bd \u00b7 unattributed not measured',
    ],
  },
  'nothing-measured': {
    ru: [
      'PlusVibe: провайдер не измерено \u00b7 распределено не измерено \u00b7 не отнесено не измерено',
      'DeepSeek: распределено не измерено \u00b7 баланс не измерено \u00b7 провайдер дневную сумму не отдаёт',
      'итого: провайдер не измерено + 2 без дневной цифры \u00b7 распределено не измерено \u00b7 не отнесено не измерено',
    ],
    en: [
      'PlusVibe: provider not measured \u00b7 attributed not measured \u00b7 unattributed not measured',
      'DeepSeek: attributed not measured \u00b7 balance not measured \u00b7 the provider does not publish a daily figure',
      'total: provider not measured + 2 without a daily figure \u00b7 attributed not measured \u00b7 unattributed not measured',
    ],
  },
};

const fixtures = {
  'two-providers': twoProviders,
  'one-with-one-without': oneWithOneWithout,
  'all-with-figures': allWithFigures,
  'two-without-figures': twoWithoutFigures,
  'old-single': oldSingle,
  'old-single-holes': oldSingleHoles,
  holes,
  'nothing-measured': nothingMeasured,
};

let failures = 0;
for (const [name, fixture] of Object.entries(fixtures)) {
  for (const lang of ['ru', 'en']) {
    let lines;
    try {
      lines = render(fixture, lang);
      assert.deepEqual(lines, expected[name][lang]);
      console.log(`${name} [${lang}]`);
      lines.forEach((line) => console.log(`  ${line}`));
    } catch (error) {
      failures += 1;
      console.error(`${name} [${lang}] FAILED: ${error.message}`);
      console.error(`  got: ${JSON.stringify(lines)}`);
    }
  }
}

/* A negative gap keeps its sign; a stale single line falls back to the honest
   empty state instead of printing yesterday's number. */
try {
  state.lang = 'ru';
  const [positive, negative] = providerBlockView({
    providers: [
      { id: 'plusvibe', providerTodayRub: 594.533, measuredTodayRub: 404.5862, gapRub: 189.9468 },
      { id: 'plusvibe', providerTodayRub: 10, measuredTodayRub: 12.5, gapRub: -2.5 },
    ],
  }, TODAY).lines;
  assert.ok(positive.endsWith('не отнесено 189.95 \u20bd'), positive);
  assert.ok(negative.endsWith('не отнесено -2.50 \u20bd'), negative);
  console.log('sign');
  console.log(`  ${negative}`);
} catch (error) {
  failures += 1;
  console.error(`sign FAILED: ${error.message}`);
}

try {
  state.lang = 'en';
  const view = providerLineView({
    provider: { at: '2026-11-19T08:40:00Z', spendTodayRub: 594.533 },
    measuredTodayRub: 404.5862,
    unattributedTodayRub: 189.9468,
  }, TODAY);
  assert.equal(view.text, 'provider: not measured');
  console.log('stale');
  console.log(`  ${view.text}`);
} catch (error) {
  failures += 1;
  console.error(`stale FAILED: ${error.message}`);
}

/* The estimate block: the sessions the provider invoice covers only in bulk,
   priced by the rate blended from the priced dispatches. It keeps its own line
   under the total - never mixed into a measured figure - and its breakdown lives
   in the caption's tooltip, one line per model, closing with the sentence that
   says the estimate never enters a measured total.

   The live figure is ≈271 ₽ over 16 sessions, almost all of it
   `plusvibe/claude-sonnet-5.5`; the fixture uses the same two models so the
   rendered text is the one the board prints today. */
const estimateBlock = {
  providers: [
    {
      id: 'plusvibe', currency: 'RUB', providerTodayRub: 699.92, measuredTodayRub: 429.09,
      gapRub: 270.83, balanceRub: 864.07, balanceUsd: null, requestsToday: 2520,
    },
    {
      id: 'deepseek', currency: 'USD', providerTodayRub: null, measuredTodayRub: 287.23,
      gapRub: 0.55, balanceRub: null, balanceUsd: 0.55, requestsToday: null,
    },
  ],
  totalProviderTodayRub: 699.92,
  totalMeasuredTodayRub: 716.32,
  totalGapRub: 270.83,
  estimatedRub: 271.29,
  estimatedSessions: 16,
  estimatedConfidence: 'blended',
  estimatedReason: 'rate-from-priced-dispatches',
  estimatedByModel: [
    {
      model: 'plusvibe/claude-sonnet-5.5', rate: 4.02e-06, rows: 6, tokens: 71987997,
      rub: 269.83, sessions: 8, confidence: 'blended',
    },
    {
      model: 'plusvibe/deepseek-v4.1-flash-1017', rate: 2.35e-07, rows: 31, tokens: 358951356,
      rub: 1.46, sessions: 8, confidence: 'blended',
    },
  ],
};

try {
  state.lang = 'ru';
  const view = providerBlockView(estimateBlock, TODAY);
  assert.deepEqual(view.lines, [
    'PlusVibe: провайдер 699.92 \u20bd \u00b7 распределено 429.09 \u20bd \u00b7 не отнесено 270.83 \u20bd',
    'DeepSeek: распределено 287.23 \u20bd \u00b7 баланс 0.55 $ \u00b7 провайдер дневную сумму не отдаёт',
    'итого: провайдер 699.92 \u20bd + 1 без дневной цифры \u00b7 распределено 716.32 \u20bd \u00b7 не отнесено 270.83 \u20bd',
    '\u2248 271.29 \u20bd в 16 сессиях не распределено: ставка выведена из оплаченных диспатчей',
  ]);
  const tip = view.title.split('\n');
  assert.deepEqual(tip.slice(-3), [
    'plusvibe/claude-sonnet-5.5: 269.83 \u20bd за 71\u2009987\u2009997 токенов (8 сессий, смешанная ставка)',
    'plusvibe/deepseek-v4.1-flash-1017: 1.46 \u20bd за 358\u2009951\u2009356 токенов (8 сессий, смешанная ставка)',
    'оценка приблизительна и никогда не входит в измеренный итог',
  ]);
  assert.ok(tip[0], 'the provider explanation stays above the breakdown');
  console.log('estimate [ru]');
  console.log(`  ${view.lines.at(-1)}`);
  tip.slice(-3).forEach((line) => console.log(`  ${line}`));

  state.lang = 'en';
  const en = providerBlockView(estimateBlock, TODAY);
  assert.equal(
    en.lines.at(-1),
    '\u2248 271.29 \u20bd across 16 sessions unattributed: rate derived from priced dispatches',
  );
  assert.deepEqual(en.title.split('\n').slice(-3), [
    'plusvibe/claude-sonnet-5.5: 269.83 \u20bd over 71\u2009987\u2009997 tokens (8 sessions, blended rate)',
    'plusvibe/deepseek-v4.1-flash-1017: 1.46 \u20bd over 358\u2009951\u2009356 tokens (8 sessions, blended rate)',
    'the estimate is an approximation and never enters a measured total',
  ]);
  console.log('estimate [en]');
  console.log(`  ${en.lines.at(-1)}`);
  en.title.split('\n').slice(-3).forEach((line) => console.log(`  ${line}`));
} catch (error) {
  failures += 1;
  console.error(`estimate FAILED: ${error.message}`);
}

/* An estimate of nothing is noise, and `0 ₽` would be the one lie this block
   cannot tell: the inferred work would read as worthless. So a zero, a null and
   an absent block all render no line - the provider caption keeps exactly the
   lines it had before the block existed. */
try {
  state.lang = 'en';
  const baseline = providerBlockView(estimateBlock, TODAY).lines.slice(0, -1);
  const zero = { ...estimateBlock, estimatedRub: 0 };
  const nulled = { ...estimateBlock, estimatedRub: null };
  const absent = { ...estimateBlock };
  delete absent.estimatedRub;
  for (const [name, fixture] of [['zero', zero], ['null', nulled], ['absent', absent]]) {
    const view = providerBlockView(fixture, TODAY);
    assert.deepEqual(view.lines, baseline, `${name} must render no estimate line`);
    assert.ok(!view.title.includes('never enters a measured total'), `${name} must not carry the breakdown`);
  }
  /* A negation is not an estimate either: the block only ever sums known
     figures, so a negative one is a broken payload, not money. */
  assert.deepEqual(providerBlockView({ ...estimateBlock, estimatedRub: -5 }, TODAY).lines, baseline);
  console.log('estimate-absent');
} catch (error) {
  failures += 1;
  console.error(`estimate-absent FAILED: ${error.message}`);
}

/* A payload with no spend block says nothing, one with a spend block but no
   provider list keeps the old single line, and an empty list is the honest
   empty state rather than a blank caption. A malformed entry is skipped, and a
   nameless one still prints the words instead of throwing. */
try {
  state.lang = 'en';
  assert.deepEqual(providerBlockView(null, TODAY).lines, []);
  assert.deepEqual(providerBlockView({}, TODAY).lines, ['provider: not measured']);
  assert.deepEqual(providerBlockView({ providers: [] }, TODAY).lines, ['provider: not measured']);
  assert.deepEqual(
    providerBlockView({ providers: [null, 'plusvibe'], totalGapRub: 3 }, TODAY).lines,
    ['provider: not measured'],
  );
  console.log('empty');
} catch (error) {
  failures += 1;
  console.error(`empty FAILED: ${error.message}`);
}

/* The count keys on the figure itself, read through the same coercion as the
   rest of the caption: a numeric string is a figure, a real zero is a figure,
   and a missing one is not - so the suffix cannot be produced or suppressed by
   the shape of the payload rather than by its content. */
try {
  state.lang = 'en';
  const suffix = (providers) => providerBlockView({ providers, totalProviderTodayRub: 500 }, TODAY).lines.at(-1);
  assert.equal(
    suffix([{ id: 'plusvibe', providerTodayRub: '594.533' }, { id: 'deepseek', providerTodayRub: '0' }]),
    'total: provider 500.00 \u20bd \u00b7 attributed not measured \u00b7 unattributed not measured',
  );
  assert.equal(
    suffix([{ id: 'plusvibe', providerTodayRub: 0 }, { id: 'deepseek' }]),
    'total: provider 500.00 \u20bd + 1 without a daily figure \u00b7 attributed not measured \u00b7 unattributed not measured',
  );
  state.lang = 'ru';
  assert.equal(
    suffix([{ id: 'plusvibe', providerTodayRub: '' }, { id: 'deepseek', providerTodayRub: null }]),
    'итого: провайдер 500.00 \u20bd + 2 без дневной цифры \u00b7 распределено не измерено \u00b7 не отнесено не измерено',
  );
  console.log('figure-shape');
} catch (error) {
  failures += 1;
  console.error(`figure-shape FAILED: ${error.message}`);
}

if (failures) {
  console.error(`\n${failures} check(s) failed`);
  process.exit(1);
}
console.log('\nall checks passed');
