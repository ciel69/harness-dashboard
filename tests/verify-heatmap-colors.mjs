#!/usr/bin/env node
'use strict';

/**
 * Verification script for heatmap color distribution logic.
 * Tests that the colorForValue function correctly handles edge cases.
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

function colorForValue(value, steps) {
  if (!Number.isFinite(value) || value <= 0) return 'heat-empty';
  if (value <= steps[0]) return 'heat-1';
  if (value <= steps[1]) return 'heat-2';
  if (value <= steps[2]) return 'heat-3';
  if (value <= steps[3]) return 'heat-4';
  return 'heat-5';
}

// Test cases
const tests = [
  {
    name: 'undefined value returns heat-empty',
    value: undefined,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-empty',
  },
  {
    name: 'null value returns heat-empty',
    value: null,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-empty',
  },
  {
    name: 'NaN value returns heat-empty',
    value: NaN,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-empty',
  },
  {
    name: 'zero value returns heat-empty',
    value: 0,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-empty',
  },
  {
    name: 'negative value returns heat-empty',
    value: -10,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-empty',
  },
  {
    name: 'value at step[0] returns heat-1',
    value: 100,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-1',
  },
  {
    name: 'value between step[0] and step[1] returns heat-2',
    value: 150,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-2',
  },
  {
    name: 'value at step[4] returns heat-5',
    value: 500,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-5',
  },
  {
    name: 'value above step[4] returns heat-5',
    value: 600,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-5',
  },
  {
    name: 'small positive value returns heat-1',
    value: 1,
    steps: [100, 200, 300, 400, 500],
    expected: 'heat-1',
  },
];

// Simulate real spend data distribution
const realWorldTest = {
  name: 'Real-world spend distribution',
  values: [50, 100, 120, 200, 220, 250, 300, 350, 400, 450, 500, 550, 600, 700],
};

console.log('Running heatmap color distribution tests...\n');

let passed = 0;
let failed = 0;

// Run edge case tests
for (const test of tests) {
  const result = colorForValue(test.value, test.steps);
  if (result === test.expected) {
    console.log(`✓ ${test.name}`);
    passed++;
  } else {
    console.log(`✗ ${test.name}`);
    console.log(`  Expected: ${test.expected}, Got: ${result}`);
    failed++;
  }
}

// Test real-world distribution
console.log(`\n${realWorldTest.name}:`);
const steps = heatSteps(realWorldTest.values);
console.log(`  Steps: [${steps.join(', ')}]`);

const distribution = { 'heat-empty': 0, 'heat-1': 0, 'heat-2': 0, 'heat-3': 0, 'heat-4': 0, 'heat-5': 0 };
for (const value of realWorldTest.values) {
  const color = colorForValue(value, steps);
  distribution[color]++;
}

console.log('  Distribution:');
for (const [color, count] of Object.entries(distribution)) {
  if (count > 0) {
    console.log(`    ${color}: ${count}`);
  }
}

const allAtMax = realWorldTest.values.every(v => colorForValue(v, steps) === 'heat-5');
if (allAtMax) {
  console.log('  ✗ All values mapped to heat-5 (BUG!)');
  failed++;
} else {
  console.log('  ✓ Values distributed across multiple heat levels');
  passed++;
}

// Test that undefined/null never reaches heat-5
const undefinedColor = colorForValue(undefined, steps);
const nullColor = colorForValue(null, steps);
if (undefinedColor === 'heat-empty' && nullColor === 'heat-empty') {
  console.log('  ✓ undefined and null correctly return heat-empty');
  passed++;
} else {
  console.log('  ✗ undefined or null incorrectly mapped to non-empty color');
  failed++;
}

console.log(`\nResults: ${passed} passed, ${failed} failed`);

if (failed > 0) {
  process.exit(1);
}
