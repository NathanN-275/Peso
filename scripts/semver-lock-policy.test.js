const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const test = require('node:test');
const semver = require('semver');

const root = path.join(__dirname, '..');
const lock = require('../package-lock.json').packages;
const vulnerable = '>=6.0.0 <6.3.2 || >=7.0.0 <7.8.6';

test('all locked semver copies exclude GHSA-rfgr-cjwv-66j6', () => {
  const copies = Object.entries(lock).filter(([name]) => name.endsWith('/semver'));
  assert.ok(copies.length > 0, 'Expected transitive semver dependencies');
  for (const [name, {version}] of copies) {
    assert.ok(semver.valid(version), name);
    assert.equal(semver.satisfies(version, vulnerable), false, name);
  }
});

test('installed semver copies match the lock and retain ordinary range behavior', () => {
  for (const [name, entry] of Object.entries(lock)) {
    if (!name.endsWith('/semver')) continue;
    const installed = path.join(root, name);
    if (entry.optional && !fs.existsSync(installed)) continue;
    const metadata = require(path.join(installed, 'package.json'));
    assert.equal(metadata.version, entry.version, name);
    assert.equal(metadata.name, 'semver', name);
    const implementation = require(installed);
    assert.equal(implementation.satisfies('1.2.3', '^1.0.0'), true, name);
    assert.equal(implementation.satisfies('2.0.0', '^1.0.0'), false, name);
  }
});

test('installed consumers resolve to compatible, locked semver copies', () => {
  for (const [name, entry] of Object.entries(lock)) {
    const consumer = path.join(root, name);
    if (entry.optional && !fs.existsSync(consumer)) continue;
    for (const field of ['dependencies', 'optionalDependencies', 'peerDependencies']) {
      const range = entry[field]?.semver;
      if (!range) continue;
      const resolveFromConsumer = createRequire(path.join(consumer, 'package.json'));
      const resolved = resolveFromConsumer.resolve('semver/package.json');
      const installed = require(resolved);
      const locked = lock[path.relative(root, path.dirname(resolved)).split(path.sep).join('/')];
      assert.ok(locked, name);
      assert.equal(installed.version, locked.version, name);
      assert.equal(semver.satisfies(installed.version, range), true, name);
    }
  }
});
