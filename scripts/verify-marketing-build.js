const { readdirSync, readFileSync } = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

// The disclosure is human-readable copy, not a backend integration. Recognize
// only the generated privacy page's uncomplicated markup; unknown syntax,
// raw-text elements, comments, invalid nesting, or ambiguous contexts leave the
// ORIGINAL bytes subject to every forbidden-token check below.
function maskProviderDisclosure(content) {
  const headings = [...content.matchAll(/<h2>Service providers \(subprocessors\)<\/h2>\s*<p>/g)];
  if (headings.length !== 1) return content;
  const heading = headings[0];
  const paragraphStart = heading.index + heading[0].length - '<p>'.length;
  const tags = new Set(['html', 'head', 'title', 'body', 'div', 'header', 'nav', 'main', 'footer',
    'h1', 'h2', 'p', 'strong', 'code', 'a', 'meta', 'link', 'img']);
  const voidTags = new Set(['meta', 'link', 'img']);
  const mainTag = '<main id="main-content" class="legal-page">';
  const tokenPattern = /<!doctype html>|<\/[a-z][a-z0-9]*>|<[a-z][a-z0-9]*(?: [a-z][a-z0-9:_-]*="[^"<>\r\n]*")* ?\/?>|[^<]+/gy;
  const stack = [];
  const labels = [];
  let disclosureMain;
  let paragraph;
  let offset = 0;
  while (offset < content.length) {
    const token = tokenPattern.exec(content)?.[0];
    if (!token) return content;
    const end = tokenPattern.lastIndex;
    const parent = stack.at(-1);
    if (token === '<!doctype html>') {
      if (offset !== 0) return content;
    } else if (token.startsWith('<')) {
      const name = /^<\/?([a-z][a-z0-9]*)\b/.exec(token)?.[1];
      if (!tags.has(name) || (parent?.name === 'title' && token !== '</title>')) return content;
      if (token.startsWith('</')) {
        if (parent?.name !== name || voidTags.has(name)) return content;
        stack.pop();
      } else {
        if (offset === heading.index) {
          if (parent?.token !== mainTag || token !== '<h2>') return content;
          disclosureMain = parent;
        }
        const entry = { name, token };
        if (offset === paragraphStart) {
          if (!disclosureMain || parent !== disclosureMain || token !== '<p>') return content;
          paragraph = entry;
        }
        if (stack.includes(paragraph) && !['strong', 'a'].includes(name)) return content;
        const selfClosing = token.endsWith('/>');
        if (selfClosing !== voidTags.has(name)) return content;
        if (!selfClosing) stack.push(entry);
      }
    } else if (paragraph && stack.at(-2) === paragraph && parent?.token === '<strong>' &&
        (token === 'Supabase' || token === 'Cloudflare Turnstile') && content.startsWith('</strong>', end)) {
      labels.push({ start: offset, end, token });
    }
    offset = end;
  }
  if (stack.length || labels.length !== 2 || new Set(labels.map(label => label.token)).size !== 2) return content;
  // Mask only the two exact text-node ranges, never markup or attributes.
  for (const label of labels.reverse()) {
    content = content.slice(0, label.start) + ' '.repeat(label.end - label.start) + content.slice(label.end);
  }
  return content;
}

function verifyMarketingBuild(dist) {
  const pages = [];
  const allowed = new Set(['index.html', 'beta', 'privacy', 'terms', 'marketing-assets',
    'demo', 'peso-logo.png', 'og.png', 'favicon.png', 'robots.txt', '_redirects']);
  for (const name of readdirSync(dist)) assert.ok(allowed.has(name), `Unexpected marketing output: ${name}`);
  function walk(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      assert.ok(!entry.isSymbolicLink(), `Unexpected symlink: ${file}`);
      if (entry.isDirectory()) { walk(file); continue; }
      if (file.endsWith('.html')) pages.push(path.relative(dist, file));
      if (!/\.(html|js|css|json)$/.test(file)) continue;
      const content = readFileSync(file, 'utf8');
      if (file.endsWith('.html')) {
        assert.doesNotMatch(content, /<script\b(?![^>]*\bsrc=)[^>]*>\s*\S/i,
          `Inline script blocked by marketing CSP in ${file}`);
      }
      const scannedContent = path.relative(dist, file) === path.join('privacy', 'index.html')
        ? maskProviderDisclosure(content) : content;
      assert.doesNotMatch(scannedContent, /supabase|onrender\.com|turnstile|EXPO_PUBLIC_|_expo|XMLHttpRequest|WebSocket|sendBeacon|\bfetch\s*\(/i, `App/backend code in ${file}`);
      assert.doesNotMatch(content, /(?:href|src|action)=["']\/(?:app|auth)(?:[\/"'?#])|<form\b|<input\b/i, `App entry or collection form in ${file}`);
    }
  }
  walk(dist);
  assert.deepEqual(pages.sort(), ['beta/index.html', 'index.html', 'privacy/index.html', 'terms/index.html']);
  assert.equal(readFileSync(path.join(dist, '_redirects'), 'utf8'),
    '/app /beta 302!\n/app/* /beta 302!\n/auth /beta 302!\n/auth/* /beta 302!\n');
  console.log('Marketing output verified: four pages, no app/auth assets or backend calls.');
}
module.exports = { verifyMarketingBuild };
if (require.main === module) verifyMarketingBuild(path.resolve(__dirname, '..', 'dist'));
