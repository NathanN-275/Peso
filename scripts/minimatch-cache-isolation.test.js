const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { minimatch } = require('minimatch');
const { Matcher } = require('@isaacs/nonrecursive-glob-match');
const { expand } = require('brace-expansion');
const { glob } = require('glob');
const { createFingerprintAsync } = require('@expo/fingerprint');

test('minimatch options cannot change an unrelated default cached match', () => {
  assert.equal(minimatch('CONTROL.TXT', 'control.txt', { nocase: true }), true);
  assert.equal(minimatch('CONTROL.TXT', 'control.txt'), false);
  const options = JSON.parse('{"__proto__":{"nocase":true}}');
  // A distinct pattern is important: the default cache must not be prewarmed.
  minimatch('FIXTURE-CACHE.TXT', 'fixture-cache.txt', options);
  assert.equal(minimatch('FIXTURE-CACHE.TXT', 'fixture-cache.txt'), false);
  assert.equal(minimatch('OTHER.TXT', 'other.txt'), false);
});

test('bounded brace expansion and extglob negation keep expected matching behavior', () => {
  assert.deepEqual([...expand('file-{1..3}.txt')], ['file-1.txt', 'file-2.txt', 'file-3.txt']);
  assert.deepEqual(minimatch.braceExpand('file-{1..3}.txt'), ['file-1.txt', 'file-2.txt', 'file-3.txt']);
  assert.equal(minimatch('folder/a.txt', 'folder/!(*.log)'), true);
  assert.equal(minimatch('folder/a.log', 'folder/!(*.log)'), false);
  const matcher = new Matcher('!(*.log)');
  assert.equal(matcher.test('a.txt'), true);
  assert.equal(matcher.test('a.log'), false);
});

test('glob and Expo fingerprint preserve ordinary inclusion and ignore semantics', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'peso-minimatch-fixture-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, 'native'));
  fs.writeFileSync(path.join(root, 'package.json'), JSON.stringify({ name: 'synthetic-fingerprint', version: '1.0.0', private: true }));
  const write = (name, value) => fs.writeFileSync(path.join(root, 'native', name), value);
  write('keep.txt', 'keep-original');
  write('skip.txt', 'skip-original');
  write('mixed.TXT', 'mixed-original');
  assert.deepEqual(await glob('native/*.txt', { cwd: root, ignore: ['native/skip.txt'], nocase: false }), ['native/keep.txt']);
  // Exercise the public fingerprint API without native autolinking or package fetches.
  const options = {
    silent: true, platforms: [], useRNCoreAutolinkingFromExpo: true,
    ignorePaths: ['native/skip.txt'],
    extraSources: [{ type: 'dir', filePath: 'native', reasons: ['synthetic fixture'] }],
    concurrentIoLimit: 1,
  };
  const before = await createFingerprintAsync(root, options);
  write('skip.txt', 'skip-changed');
  assert.equal((await createFingerprintAsync(root, options)).hash, before.hash);
  write('keep.txt', 'keep-changed');
  assert.notEqual((await createFingerprintAsync(root, options)).hash, before.hash);
});

test('the installed matching stack exposes compatible CommonJS, ESM and raw entrypoints', async () => {
  for (const [name, symbol] of [['minimatch', 'minimatch'], ['@isaacs/nonrecursive-glob-match', 'Matcher']]) {
    assert.equal(typeof require(name)[symbol], 'function');
    assert.equal(typeof (await import(name))[symbol], 'function');
    assert.equal(typeof require(`${name}/raw`)[symbol], 'function');
    assert.equal(typeof (await import(`${name}/raw`))[symbol], 'function');
    const packageFile = require.resolve(`${name}/package.json`);
    const metadata = require(packageFile);
    for (const entry of ['.', './raw']) {
      const sync = metadata.exports[entry]['module-sync'];
      assert.equal(typeof sync.default, 'string');
      if (process.features.require_module === true) {
        assert.equal(typeof require(path.resolve(path.dirname(packageFile), sync.default))[symbol], 'function');
      }
    }
  }
  assert.equal(typeof (await import('brace-expansion')).expand, 'function');
});
