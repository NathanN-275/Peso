const assert = require('node:assert/strict');
const { mkdtempSync, mkdirSync, writeFileSync, rmSync } = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');
const { verifyMarketingBuild } = require('./verify-marketing-build');

function fixture(t) {
  const root = mkdtempSync(path.join(os.tmpdir(), 'peso-marketing-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const page of ['index.html', 'beta/index.html', 'privacy/index.html', 'terms/index.html']) {
    mkdirSync(path.dirname(path.join(root, page)), { recursive: true });
    writeFileSync(path.join(root, page), '<h1>Beta coming soon</h1>');
  }
  writeFileSync(path.join(root, '_redirects'), '/app /beta 302!\n/app/* /beta 302!\n/auth /beta 302!\n/auth/* /beta 302!\n');
  return root;
}

test('marketing gate accepts only intended pages and rejects retained app/auth exports', (t) => {
  const root = fixture(t);
  verifyMarketingBuild(root);
  for (const name of ['app', 'auth', '_expo']) {
    mkdirSync(path.join(root, name));
    assert.throws(() => verifyMarketingBuild(root), /Unexpected marketing output/);
    rmSync(path.join(root, name), { recursive: true });
  }
});

test('marketing gate blocks backend calls, collection forms, and app entry points', (t) => {
  const root = fixture(t);
  for (const content of ['fetch("https://api.example.com")', '<form action="/">', '<a href="/app/signup">Join</a>', '<script src="/auth/turnstile.js"></script>']) {
    writeFileSync(path.join(root, 'index.html'), content);
    assert.throws(() => verifyMarketingBuild(root));
  }
});

test('marketing gate rejects missing forced redirects and extra HTML pages', (t) => {
  const root = fixture(t);
  writeFileSync(path.join(root, 'beta/login.html'), '<h1>Sign in</h1>');
  assert.throws(() => verifyMarketingBuild(root));
  rmSync(path.join(root, 'beta/login.html'));
  writeFileSync(path.join(root, '_redirects'), '/app/* /app/index.html 200\n');
  assert.throws(() => verifyMarketingBuild(root));
});

test('marketing gate rejects inline scripts blocked by the hosted CSP', (t) => {
  const root = fixture(t);
  writeFileSync(path.join(root, 'index.html'), '<script type="module">document.querySelector("video")</script>');
  assert.throws(() => verifyMarketingBuild(root), /Inline script blocked/);
});

const providerMain = '<main id="main-content" class="legal-page">';
const providerHeading = '<h2>Service providers (subprocessors)</h2>';
const providerParagraph = '<p>The beta relies on <strong>Supabase</strong> (database), and <strong>Cloudflare Turnstile</strong> (bot protection).</p>';
const disclosure = `${providerMain}${providerHeading}${providerParagraph}</main>`;

test('marketing gate permits only the two bare provider disclosure text nodes on the privacy page', (t) => {
  const root = fixture(t);
  writeFileSync(path.join(root, 'privacy/index.html'), disclosure);
  verifyMarketingBuild(root);
});

test('marketing gate rejects the same provider terms outside the exact public disclosure location', (t) => {
  const root = fixture(t);
  const privacy = path.join(root, 'privacy/index.html');
  for (const content of [
    '<h1>Supabase</h1>',
    disclosure.replace('Service providers (subprocessors)', 'Other providers'),
    disclosure.replace('<strong>Supabase</strong>', '<strong class="label">Supabase</strong>'),
    disclosure.replace('<strong>Supabase</strong>', '<a href="/info"><strong>Supabase</strong></a>'),
    disclosure.replace('</p>', ' <strong>Supabase</strong></p>'),
    disclosure + disclosure,
    disclosure + '<p>Cloudflare Turnstile</p>',
  ]) {
    writeFileSync(privacy, content);
    assert.throws(() => verifyMarketingBuild(root), /App\/backend code/);
  }
  writeFileSync(privacy, '<h1>Beta coming soon</h1>');
  for (const page of ['index.html', 'beta/index.html', 'terms/index.html']) {
    const target = path.join(root, page);
    writeFileSync(target, disclosure);
    assert.throws(() => verifyMarketingBuild(root), /App\/backend code/);
    writeFileSync(target, '<h1>Beta coming soon</h1>');
  }
});

test('marketing gate does not mask provider terms in quoted attributes, URLs, comments or raw text', (t) => {
  const root = fixture(t);
  const privacy = path.join(root, 'privacy/index.html');
  for (const content of [
    `<div data-value='${disclosure}'></div>`,
    `<div data-value="unterminated>${disclosure}</div>`,
    `<!-- ${disclosure} -->`,
    `<script src="/marketing-assets/demo.js">${disclosure}</script>`,
    `<style>${disclosure}</style>`,
    `<title>${disclosure}</title>`,
    `<textarea>${disclosure}</textarea>`,
    `<svg>${disclosure}</svg>`,
    `<div>${disclosure}</p>`,
    disclosure.replace('</p>', '<a href="https://supabase.example/">backend</a></p>'),
    disclosure.replace('</p>', '<a href="/info" data-config="turnstile">hidden</a></p>'),
    disclosure.replace('</p>', '<span data-config="turnstile">hidden</span></p>'),
    disclosure + '<div data-label="<strong>Supabase</strong>">hidden</div>',
    ...['onrender.com', 'EXPO_PUBLIC_BACKEND', '_expo', 'XMLHttpRequest', 'WebSocket', 'sendBeacon', 'fetch("https://api.example.com")']
      .map(value => disclosure + `<p>${value}</p>`),
    disclosure + '<a href="/app/signup">Join</a>',
    disclosure + '<form action="/"><input name="email"></form>',
    disclosure + '<script src="/auth/turnstile.js"></script>',
  ]) {
    writeFileSync(privacy, content);
    assert.throws(() => verifyMarketingBuild(root));
  }
});

test('marketing gate still scans JS, CSS and JSON assets despite an approved privacy page', (t) => {
  const root = fixture(t);
  writeFileSync(path.join(root, 'privacy/index.html'), disclosure);
  const assets = path.join(root, 'marketing-assets');
  mkdirSync(assets);
  for (const [name, content] of [
    ['bundle.js', `const data = ${JSON.stringify(disclosure)};`],
    ['site.css', 'a { background: url(https://supabase.example/); }'],
    ['data.json', JSON.stringify({ provider: 'turnstile' })],
  ]) {
    const target = path.join(assets, name);
    writeFileSync(target, content);
    assert.throws(() => verifyMarketingBuild(root), /App\/backend code/);
    rmSync(target);
  }
});
