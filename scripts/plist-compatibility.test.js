const assert = require('node:assert/strict');
const { test } = require('node:test');
const { createRequire } = require('node:module');

// Exercise the CommonJS path Expo uses when editing an iOS project.
test('Xcode tooling preserves nested Info.plist values through XML serialization', () => {
  const fromXcode = createRequire(require.resolve('xcode'));
  const plist = fromXcode('simple-plist');
  const info = {
    CFBundleDisplayName: 'Peso & <Test>',
    CFBundleURLTypes: [{ CFBundleURLSchemes: ['peso'] }],
    UIRequiresFullScreen: false,
    CFBundleVersion: '42',
  };
  const xml = plist.stringify(info);
  assert.deepEqual(plist.parse(xml), info);
  assert.deepEqual(plist.parse(Buffer.from(xml)), info);
});
