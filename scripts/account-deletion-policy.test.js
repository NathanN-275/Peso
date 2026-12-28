const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.resolve(__dirname, '..');
const backendApi = fs.readFileSync(path.join(root, 'lib/backendApi.ts'), 'utf8');
const webApp = fs.readFileSync(path.join(root, 'src/web/web-app.tsx'), 'utf8');

test('deleteAccount API helper exposes Option B reconciliation status fields', () => {
  assert.match(backendApi, /export type AccountDeleteResult = \{/);
  assert.match(backendApi, /status\?: 'completed' \| 'pending_orphan_reconciliation'/);
  assert.match(backendApi, /pending_buckets\?: string\[\]/);
  assert.match(backendApi, /auth_deleted\?: boolean/);
  assert.match(backendApi, /requestJson<AccountDeleteResult>\('\/account', accessToken, \{\s*method: 'DELETE'/);
});

test('Web Settings includes typed-DELETE account deletion with locked-state and retry copy', () => {
  assert.match(webApp, /const deleteConfirmed = deleteConfirmationText\.trim\(\) === 'DELETE'/);
  assert.match(webApp, /result\.status === 'pending_orphan_reconciliation' \|\| !result\.deleted/);
  assert.match(webApp, /accessibilityLabel="Type DELETE to confirm account deletion"/);
  assert.match(webApp, /editable=\{!deletingAccount\}/);
  assert.match(webApp, /disabled=\{!deleteConfirmed \|\| deletingAccount \|\| !session\?\.access_token\}/);
  assert.match(webApp, /Your account is locked. Cleanup is still pending/);
  assert.match(webApp, /Unable to finish deleting your account right now/);
  for (const source of [webApp, fs.readFileSync(path.join(root, 'src/screens/SettingsScreen.tsx'), 'utf8')]) {
    assert.match(source, /await deleteAccount\(session.access_token\);[^}]+lockDeletedAccount\(\);[^}]+await signOut\(\)/);
    assert.match(source, /recheckAccountAccess\(\)/);
  }
});

test('Web Settings does not leave delete button enabled during sign-out or active deletion', () => {
  assert.match(webApp, /disabled=\{signingOut \|\| deletingAccount\}/);
  assert.match(webApp, /disabled=\{deletingAccount \|\| signingOut\}/);
  assert.match(webApp, /label="Cancel" variant="secondary" disabled=\{deletingAccount\}/);
});
