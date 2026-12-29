// Runs the real local Expo Web App export, not a mock UI. Use only the fixture
// build documented below: no real accounts, credentials, calls, or email sends.
// Every browser request is intercepted. Run with OS-level networking disabled.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, firefox, webkit, expect } = require('@playwright/test');

const root = path.resolve(process.env.PESO_UI_EXPORT || 'dist/app');
const app = 'https://app.fixture.invalid';
const auth = 'https://fixture.invalid';
const api = 'https://api.fixture.invalid';
const note = /Storage cleanup has not yet been verified/;
const unsupported = /couldn't confirm the deletion outcome/;
const helpName = 'Need help with an account deletion request?';
const helpHref = 'mailto:support@usepeso.com';
assert.ok(fs.existsSync(path.join(root, 'index.html')), 'Export the synthetic Web App first');

function createAccount(id, sessionId, email) {
  const user = { id, email, aud: 'authenticated', role: 'authenticated', app_metadata: {},
    user_metadata: {}, created_at: new Date().toISOString() };
  const exp = Math.floor(Date.now() / 1000) + 3600;
  const access_token = 'e30.' + Buffer.from(JSON.stringify({
    sub: id, session_id: sessionId, iss: auth + '/auth/v1', exp,
  })).toString('base64url') + '.fixture';
  return { user, sessionId, email, access_token, refresh_token: 'fixture-refresh-' + id,
    token_type: 'bearer', expires_at: exp, expires_in: 3600 };
}

function exportFile(url, navigation) {
  if (navigation && (url.pathname === '/app' || url.pathname.startsWith('/app/')))
    return path.join(root, 'index.html');
  if (!url.pathname.startsWith('/app/')) return null;
  const file = path.resolve(root, decodeURIComponent(url.pathname.slice(5)));
  return file.startsWith(root + path.sep) && fs.existsSync(file) && fs.statSync(file).isFile() ? file : null;
}

async function run(browser, width, scenario) {
  const A = createAccount('11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222', 'owner-a@example.test');
  const B = createAccount('33333333-3333-4333-8333-333333333333', '44444444-4444-4444-8444-444444444444', 'owner-b@example.test');
  const ctx = await browser.newContext({ serviceWorkers: 'block', viewport: { width, height: 844 } });
  const unexpected = [], pageErrors = [], logins = [], logouts = [], deletes = [];
  const login = async (page, account) => {
    await page.getByRole('heading', { name: 'Sign in to Peso' }).waitFor();
    await page.getByRole('textbox', { name: 'Email' }).fill(account.email);
    await page.getByLabel('Password', { exact: true }).fill('synthetic-fixture-password');
    const button = page.getByRole('button', { name: 'Sign in', exact: true });
    await expect(button).toBeEnabled();
    await button.click();
    await expect(page.getByRole('link', { name: 'Profile', exact: true })).toBeVisible();
  };
  const settings = async page => {
    // Profile navigation is available on both desktop and narrow mobile web.
    await page.getByRole('link', { name: 'Profile', exact: true }).click();
    await page.getByRole('button', { name: 'Open Settings' }).click();
    await page.waitForURL(app + '/app/settings');
  };
  const helpLink = page => page.getByRole('link', { name: helpName, exact: true });
  const assertHelpActivation = async page => {
    const help = helpLink(page);
    // Capture only the native anchor's intent. Never launch a mail client.
    await help.evaluate(link => {
      if (!(link instanceof HTMLAnchorElement)) throw new Error('Help is not a native link');
      window.__pesoSyntheticHelpIntents = [];
      link.addEventListener('click', event => {
        event.preventDefault();
        event.stopImmediatePropagation();
        window.__pesoSyntheticHelpIntents.push({ href: link.getAttribute('href'), detail: event.detail });
      }, { capture: true });
    });
    await page.getByRole('link', { name: 'Create an account', exact: true }).focus();
    const tabKey = browser.browserType().name() === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';
    await page.keyboard.press(tabKey);
    await expect(help).toBeFocused();
    await page.keyboard.press('Enter');
    await help.click();
    assert.deepEqual(await page.evaluate(() => window.__pesoSyntheticHelpIntents),
      [{ href: helpHref, detail: 0 }, { href: helpHref, detail: 1 }]);
    await expect(page).toHaveURL(app + '/app/login');
  };
  const assertSafeLogin = async (page, noticeExpected = false) => {
    await expect(page).toHaveURL(app + '/app/login');
    await expect(page.getByRole('heading', { name: 'Sign in to Peso' })).toBeVisible();
    await expect(page.getByText(note)).toHaveCount(noticeExpected ? 1 : 0);
    await expect(page.getByText(unsupported)).toHaveCount(0);
    await expect(page.getByRole('textbox', { name: 'Email' })).toHaveValue('');
    await expect(page.getByLabel('Password', { exact: true })).toHaveValue('');
    await expect(helpLink(page)).toHaveCount(1);
    await expect(helpLink(page)).toBeVisible();
    await expect(helpLink(page)).toHaveAttribute('href', helpHref);
    // No identity or status evidence is encoded into a persistent handoff.
    const privateMarkers = [A.email, A.user.id, A.access_token, A.refresh_token,
      'Storage cleanup has not yet been verified', 'Profile and sign-in removal were reported'];
    const persisted = await page.evaluate(markers => {
      const values = [...Object.values(localStorage), ...Object.values(sessionStorage),
        location.href, JSON.stringify(history.state), document.cookie];
      return markers.some(marker => values.some(value => String(value).includes(marker)));
    }, privateMarkers);
    assert.equal(persisted, false, 'Deletion or account evidence persisted outside the current view');
    assert.ok(!(await page.locator('body').innerText()).includes(A.email));
    // Any future approved neutral help link must not carry owner/status data.
    for (const href of await page.locator('a[href]').evaluateAll(links => links.map(x => x.getAttribute('href')))) {
      assert.ok(!privateMarkers.some(marker => href.includes(marker)), 'Link carries private handoff information');
      if (href.startsWith('mailto:')) assert.ok(!href.includes('?'), 'Mail link must not prefill private data');
    }
  };

  try {
    await ctx.addInitScript(() => {
      window.turnstile = {
        render(_container, options) { queueMicrotask(() => options.callback('fixture-captcha')); return 'fixture'; },
        remove() {},
      };
    });
    await ctx.route('**/*', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname, method = req.method();
      if (url.origin === app && ['GET', 'HEAD'].includes(method)) {
        const file = exportFile(url, req.isNavigationRequest());
        return file ? route.fulfill({ path: file }) : route.abort();
      }
      const account = [A, B].find(x => req.headers().authorization === 'Bearer ' + x.access_token);
      if (url.origin === auth) {
        if (p === '/auth/v1/token' && method === 'POST' && url.searchParams.get('grant_type') === 'password') {
          const body = req.postDataJSON(), selected = [A, B].find(x => x.email === body.email);
          if (!selected || body.password !== 'synthetic-fixture-password') throw new Error('Unexpected synthetic login');
          logins.push(selected.user.id);
          const { sessionId, email, ...session } = selected;
          return route.fulfill({ json: session });
        }
        if (account && p === '/auth/v1/user' && method === 'GET') return route.fulfill({ json: account.user });
        if (account && p === '/auth/v1/logout' && method === 'POST') {
          logouts.push(account.user.id);
          if (scenario === 'switch' && account === A && logouts.length === 1)
            return route.fulfill({ status: 400, json: { message: 'synthetic logout failure' } });
          return route.fulfill({ status: 204 });
        }
      }
      if (url.origin === api && account) {
        if (p === '/account/access' && method === 'GET') return route.fulfill({ json: { user_id: account.user.id } });
        if (p === '/profile' && method === 'GET')
          return route.fulfill({ json: { profile: { id: account.user.id, username: null, display_name: 'Fixture',
            avatar_path: null, created_at: account.user.created_at, updated_at: account.user.created_at,
            profile_revision: account.sessionId }, avatar_available: false } });
        if (p === '/videos/analysis-activity' && method === 'GET')
          return route.fulfill({ json: { items: [], active_count: 0, active_limit: 3 } });
        if (p === '/videos/saved' && method === 'GET') return route.fulfill({ json: [] });
        if (p === '/account' && method === 'DELETE' && account === A) {
          deletes.push(account.user.id);
          return route.fulfill({ status: 202, json: { deleted: false, status: 'pending_orphan_reconciliation',
            access_locked: true, cleanup_verified: false, fenced_at: new Date().toISOString(),
            profile_deleted: true, auth_deleted: true, pending_buckets: ['videos', 'profile-avatars', 'saved-lift-exports'] } });
        }
      }
      unexpected.push(url.origin + p + ' ' + method);
      return route.abort();
    });

    const page = await ctx.newPage();
    page.on('pageerror', () => pageErrors.push('pageerror'));
    page.setDefaultTimeout(10000);
    await page.goto(app + '/app/login');
    await assertSafeLogin(page);
    await assertHelpActivation(page);
    assert.deepEqual([logins.length, logouts.length, deletes.length], [0, 0, 0]);
    assert.deepEqual(unexpected, []);

    await login(page, A);
    await settings(page);
    await page.getByRole('button', { name: /^Delete account/ }).click();
    const confirm = page.getByRole('button', { name: 'Confirm delete' });
    await expect(confirm).toBeDisabled();
    await page.getByLabel('Type DELETE to confirm account deletion').fill('DELETE');
    await confirm.press('Enter');
    if (scenario === 'switch') {
      await expect(page.getByText(note)).toBeVisible();
      await page.getByRole('button', { name: 'Sign out', exact: true }).click();
    }
    await assertSafeLogin(page, true);
    assert.deepEqual(deletes, [A.user.id]);

    if (scenario === 'reload') {
      // Full reload of the same browser context: no test reseeding of Auth.
      await page.reload();
      await assertSafeLogin(page);
      assert.deepEqual(logins, [A.user.id]);
      assert.deepEqual(logouts, [A.user.id]);
    } else {
      // Detect a document reload so an accidental remount cannot hide leakage.
      await page.evaluate(() => { window.__pesoSyntheticDocument = 'same-document'; });
      await login(page, B);
      assert.equal(await page.evaluate(() => window.__pesoSyntheticDocument), 'same-document');
      await expect(page.getByText(note)).toHaveCount(0);
      await settings(page);
      await page.getByRole('button', { name: /^Sign out/ }).click();
      await assertSafeLogin(page);
      assert.equal(await page.evaluate(() => window.__pesoSyntheticDocument), 'same-document');
      assert.deepEqual(logins, [A.user.id, B.user.id]);
      assert.deepEqual(logouts, [A.user.id, A.user.id, B.user.id]);
    }
    assert.deepEqual(deletes, [A.user.id]);
    assert.deepEqual(unexpected, []);
    assert.deepEqual(pageErrors, []);
    console.log('PASS', browser.browserType().name(), width, scenario);
  } finally {
    await ctx.close();
  }
}

(async () => {
  const allEngines = [chromium, firefox, webkit];
  const requested = process.env.PESO_BROWSER;
  const engines = requested ? allEngines.filter(engine => engine.name() === requested) : allEngines;
  assert.ok(engines.length, 'Unknown synthetic browser');
  for (const engine of engines) {
    const browser = await engine.launch(engine === chromium ? { executablePath: process.env.PESO_CHROMIUM } : {});
    try {
      for (const width of [1280, 390])
        for (const scenario of ['reload', 'switch']) await run(browser, width, scenario);
    } finally { await browser.close(); }
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
