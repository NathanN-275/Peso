const assert = require('node:assert/strict');
const { test } = require('node:test');
const minifier = require('metro-minify-terser');

const source = 'const value = 42;\n// synthetic original comment';
async function generateMap(includeSources) {
  const result = await minifier({
    code: 'const value = 42;',
    map: { version: 3, names: [], sources: ['fixture.js'],
      sourcesContent: [source], mappings: 'AAAA' },
    filename: 'fixture.js',
    reserved: [],
    config: { compress: false, mangle: false, sourceMap: { includeSources } },
  });
  assert.ok(result.code);
  assert.deepEqual(result.map.sources, ['fixture.js']);
  assert.ok(result.map.mappings);
  return result.map;
}

test('Metro source maps omit original source contents when disabled', async () => {
  const map = await generateMap(false);
  assert.equal(Object.hasOwn(map, 'sourcesContent'), false);
});

test('Metro source maps retain original source contents when explicitly enabled', async () => {
  const map = await generateMap(true);
  assert.deepEqual(map.sourcesContent, [source]);
});
