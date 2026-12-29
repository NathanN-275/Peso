const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createRequire } = require('node:module');
const parser = require('postcss-selector-parser');
const postcss = require('postcss');
const nested = require('postcss-nested');
const prefix = require('tailwindcss/lib/util/prefixSelector').default;

const withinLimit = ':not(:is(.squat))';
const beyondLimit = ':not(:is(:where(.squat)))';

test('selector parser rejects nesting above the supplied limit while accepting its boundary', () => {
  assert.equal(parser().processSync(withinLimit, { maxNestingDepth: 2 }), withinLimit);
  assert.throws(() => parser().astSync(beyondLimit, { maxNestingDepth: 2 }), /nesting depth exceeds the maximum/i);
});

test('selector AST serialization rejects nesting above the supplied limit', () => {
  assert.equal(parser().astSync(withinLimit).toString({ maxNestingDepth: 2 }), withinLimit);
  assert.throws(() => parser().astSync(beyondLimit).toString({ maxNestingDepth: 2 }), /nesting depth exceeds the maximum/i);
});

test('selector parser preserves ordinary escaped identifiers and namespace selectors', () => {
  for (const selector of [String.raw`svg|path.foo\:bar[data-label="squat"]`, String.raw`\31 23|path`]) {
    assert.equal(parser().processSync(selector), selector);
  }
});

test('PostCSS nesting and Tailwind prefixing use the shared parser and preserve generated selectors', () => {
  for (const consumer of ['postcss-nested', 'tailwindcss/lib/util/prefixSelector']) {
    assert.equal(createRequire(require.resolve(consumer)).resolve('postcss-selector-parser'), require.resolve('postcss-selector-parser'));
  }
  const result = postcss([nested]).process('.squat { & > .bar:is(.strong,.steady) { color: red; } }', { from: undefined });
  assert.equal(result.css, '.squat > .bar:is(.strong,.steady) { color: red; }');
  assert.equal(prefix('tw-', '.squat:is(.strong,.steady)'), '.tw-squat:is(.tw-strong,.tw-steady)');
});
