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
  for (const field of ['access_locked', 'profile_deleted', 'auth_deleted', 'cleanup_verified']) {
    assert.ok(backendApi.includes(`${field}?: boolean;`));
  }
  assert.match(backendApi, /requestJson<AccountDeleteResult>\('\/account', accessToken, \{\s*method: 'DELETE'/);
});

test('Web/native Settings distinguish a known locked account from unconfirmed deletion', () => {
  assert.match(webApp, /const deleteConfirmed = deleteConfirmationText\.trim\(\) === 'DELETE'/);
  assert.match(webApp, /accessibilityLabel="Type DELETE to confirm account deletion"/);
  assert.match(webApp, /editable=\{!deletingAccount\}/);
  assert.match(webApp, /disabled=\{!deleteConfirmed \|\| deletingAccount \|\| !session\?\.access_token\}/);
  assert.match(webApp, /accountDeletionNoticeText\(signedOutDeletionNotice\)/);
  assert.doesNotMatch(webApp, /deletionPending: true/);
  assert.match(webApp, /File or sign-in removal may remain pending/);
  for (const source of [webApp, fs.readFileSync(path.join(root, 'src/screens/SettingsScreen.tsx'), 'utf8')]) {
    assert.match(source, /await deleteAccount\(session.access_token\);[^}]+getAccountDeletionNotice\(result\);[^}]+if \(!notice\) throw new Error\(ACCOUNT_DELETION_UNCONFIRMED\);[^}]+lockDeletedAccount\(notice\);[^}]+await signOut\(\)/);
    assert.match(source, /recheckAccountAccess\('deletion_unconfirmed'\)/);
    assert.doesNotMatch(source, /!result\.deleted|onAccountDeleted/);
  }
});

test('Web Settings does not leave delete button enabled during sign-out or active deletion', () => {
  assert.match(webApp, /disabled=\{signingOut \|\| deletingAccount\}/);
  assert.match(webApp, /disabled=\{deletingAccount \|\| signingOut\}/);
  assert.match(webApp, /label="Cancel" variant="secondary" disabled=\{deletingAccount\}/);
});

function loadNotice() {
  const vm = require('node:vm');
  const ts = require('typescript');
  const filename = path.join(root, 'lib/accountDeletionStatus.ts');
  const module = { exports: {} };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, { module, exports: module.exports }, { filename });
  return module.exports;
}

const fenced = { fenced_at: '2026-12-24T01:00:00+00:00', deleted: false,
  status: 'pending_orphan_reconciliation', access_locked: true, cleanup_verified: false };

test('account deletion status distinguishes reported identity removal from unverified storage', () => {
  const { getAccountDeletionNotice, accountDeletionNoticeText } = loadNotice();
  for (const [profile, auth, expected] of [
    [false, false, /Removal of account data is pending or unverified/],
    [true, false, /Profile removal was reported; sign-in removal is unverified/],
    [false, true, /Sign-in removal was reported; profile removal is unverified/],
    [true, true, /Profile and sign-in removal were reported/],
  ]) {
    const text = accountDeletionNoticeText(getAccountDeletionNotice({ ...fenced, profile_deleted: profile, auth_deleted: auth }));
    assert.match(text, /Account access is locked/);
    assert.match(text, expected);
    assert.match(text, /Storage cleanup has not yet been verified/);
  }
});

test('legacy completed response cannot certify erasure or final identity evidence', () => {
  const { getAccountDeletionNotice, accountDeletionNoticeText } = loadNotice();
  const legacy = { fenced_at: fenced.fenced_at, deleted: true, status: 'completed', auth_deleted: true };
  assert.equal(getAccountDeletionNotice(legacy), 'locked_pending');
  assert.match(accountDeletionNoticeText(getAccountDeletionNotice(legacy)), /Storage cleanup has not yet been verified/);
  assert.equal(getAccountDeletionNotice({ ...fenced, deleted: true, cleanup_verified: true,
    auth_deleted: true, profile_deleted: true }), 'locked_pending');
});

test('malformed or unknown 2xx results never claim a verified lock', () => {
  const { getAccountDeletionNotice, ACCOUNT_DELETION_UNCONFIRMED } = loadNotice();
  for (const result of [null, {}, { deleted: true }, { ...fenced, fenced_at: null },
    { ...fenced, access_locked: false }, { ...fenced, status: 'unknown' }]) {
    assert.equal(getAccountDeletionNotice(result), null);
  }
  assert.match(ACCOUNT_DELETION_UNCONFIRMED, /couldn't confirm the deletion outcome/);
  assert.match(ACCOUNT_DELETION_UNCONFIRMED, /may already be locked/);
});

test('signed-out web help is a neutral static link with no account or status payload', () => {
  const login = webApp.slice(webApp.indexOf('function LoginScreen()'), webApp.indexOf('function SignupScreen()'));
  assert.match(login, /<WebPressable accessibilityRole="link" href="mailto:support@usepeso\.com">\s*<Text style=\{styles\.inlineLink\}>Need help with an account deletion request\?<\/Text>\s*<\/WebPressable>\s*<\/AuthLayout>/);
  assert.equal([...login.matchAll(/mailto:/g)].length, 1);
});
