const assert = require('node:assert/strict');
const { access, readFile, stat } = require('node:fs/promises');
const path = require('node:path');
const test = require('node:test');

const projectRoot = path.resolve(__dirname, '..');
const homePagePath = path.join(projectRoot, 'web/src/pages/index.html');
const globalStylesPath = path.join(projectRoot, 'web/src/styles/global.css');
const netlifyConfigPath = path.join(projectRoot, 'netlify.toml');
const demoVideoPath = path.join(projectRoot, 'assets/demo/peso-pose-overlay.mp4');
const projectLogPath = path.join(projectRoot, 'docs/architecture/index.html');
const coachingPositioningPath = path.join(projectRoot, 'docs/marketing/coaching-positioning.md');

test('marketing home defers the optimized demo video and preserves accessible controls', async () => {
  const homePage = await readFile(homePagePath, 'utf8');
  const globalStyles = await readFile(globalStylesPath, 'utf8');
  const demoVideoStats = await stat(demoVideoPath);
  const demoScript = await readFile(path.join(projectRoot, 'web/src/scripts/demo-video.js'), 'utf8');
  const renderer = await readFile(path.join(projectRoot, 'web/build.mjs'), 'utf8');
  assert.match(homePage, /src="\{\{DEMO_SCRIPT_URL\}\}"/);
  assert.match(renderer, /const demoScript = asset\('demo-video\.js', readInput\('web\/src\/scripts\/demo-video\.js'\)\)/);
  assert.match(renderer, /DEMO_SCRIPT_URL: escapeHtml\(demoScript\)/);

  assert.match(homePage, /data-hero-src="{{DEMO_VIDEO_URL}}"/);
  assert.match(renderer, /const video = asset\('peso-pose-overlay\.mp4', readInput\('assets\/demo\/peso-pose-overlay\.mp4'\)\)/);
  assert.match(renderer, /DEMO_VIDEO_URL: escapeHtml\(video\)/);
  assert.match(homePage, /data-src="\{\{DEMO_VIDEO_URL\}\}"/);
  assert.match(homePage, /poster="\/demo\/peso-pose-overlay\.jpg"/);
  assert.match(homePage, /\bcontrols\b/);
  assert.match(homePage, /\bloop\b/);
  assert.match(homePage, /\bmuted\b/);
  assert.match(homePage, /\bplaysinline\b/);
  assert.match(homePage, /preload="none"/);
  assert.match(homePage, /kind="descriptions"/);
  assert.match(demoScript, /IntersectionObserver/);
  assert.match(demoScript, /intersectionRatio >= 0\.25/);
  assert.match(demoScript, /prefers-reduced-motion: reduce/);
  assert.doesNotMatch(homePage, /peso-demo-video\.gif/);
  assert.match(homePage, /class="hero-motion-toggle"/);
  assert.match(homePage, /class="demo-outline"/);
  assert.match(globalStyles, /\.hero-footage\s*\{[^}]*object-fit: cover/s);
  assert.match(globalStyles, /\.demo-outline\s*\{[^}]*border:/s);
  assert.ok(
    demoVideoStats.size <= 600 * 1024,
    `expected demo video to be at most 600 KiB, received ${demoVideoStats.size} bytes`,
  );

  await access(path.join(projectRoot, 'web/public/demo/peso-demo-thumbnail.jpg'));
  await assert.rejects(
    access(path.join(projectRoot, 'web/public/demo/peso-demo-video.gif')),
    { code: 'ENOENT' },
  );
});

test('Netlify redirects the retired GIF and caches marketing media', async () => {
  const netlifyConfig = await readFile(netlifyConfigPath, 'utf8');

  assert.match(
    netlifyConfig,
    /from = "\/demo\/peso-demo-video\.gif"\s+to = "\/demo\/peso-pose-overlay\.jpg"\s+status = 301\s+force = true/s,
  );
  assert.match(
    netlifyConfig,
    /for = "\/marketing-assets\/\*"\s+\[headers\.values\]\s+Cache-Control = "public, max-age=31536000, immutable"/s,
  );
  assert.match(
    netlifyConfig,
    /for = "\/demo\/\*"\s+\[headers\.values\]\s+Cache-Control = "public, max-age=604800"/s,
  );
});

test('both homepages offer a playable walkthrough with visual descriptions', async () => {
  const home = await readFile(homePagePath, 'utf8');
  const log = await readFile(projectLogPath, 'utf8');
  for (const page of [home, log]) {
    const player = page.match(/<video[^>]*poster="(?:assets\/peso-walkthrough-poster.jpg|{{WALKTHROUGH_POSTER_URL}})"[^>]*>[\s\S]*?<\/video>/)?.[0];
    assert.ok(player);
    for (const attribute of ['controls', 'preload="none"', 'playsinline', 'kind="descriptions"', 'peso-walkthrough.vtt']) {
      assert.ok(player.includes(attribute), attribute);
    }
    assert.doesNotMatch(player, /autoplay/);
  }
  for (const ext of ['mp4', 'vtt']) {
    const file = 'peso-walkthrough.' + ext;
    const source = await readFile(path.join(projectRoot, 'docs/architecture/assets', file));
    const copy = await readFile(path.join(projectRoot, 'web/public', ext === 'mp4' ? 'walkthrough' : 'demo', file));
    assert.ok(source.length > 0 && source.equals(copy));
  }
});

test('marketing home leads with evidence-backed coaching without overstating the product', async () => {
  const homePage = await readFile(homePagePath, 'utf8');
  assert.match(homePage, /Film a side-view squat/);
  for (const title of ['Observation', 'Evidence', 'Next cue']) {
    assert.ok(homePage.includes(`<summary>${title}</summary>`));
  }
  assert.match(homePage, /Depth varied across the set/);
  assert.match(homePage, /Match your deepest reps/);
  assert.match(homePage, /When footage is unclear/);
  assert.match(homePage, /compare detected rep counts/);
  assert.doesNotMatch(homePage, /replace(?:s|d)? (?:a|your) coach/i);
  assert.doesNotMatch(homePage, /prevent(?:s|ing)? injur/i);
  assert.doesNotMatch(homePage, /guarantee(?:s|d)? (?:strength|results|progress)/i);
});

test('project log documents implemented coaching separately from planned personalization', async () => {
  const projectLog = await readFile(projectLogPath, 'utf8');
  const positioning = await readFile(coachingPositioningPath, 'utf8');

  assert.match(projectLog, /<h1[^>]*>Building Peso/);
  assert.match(projectLog, /applies explicit rules/);
  assert.match(projectLog, /rep-count context/);
  assert.match(projectLog, /Broader personalization is still planned/);
  assert.doesNotMatch(projectLog, /motion-showcase/);
  assert.match(projectLog, /0001-rules-plus-history-before-ml\.md/);
  assert.match(positioning, /Tracking is evidence for the coaching result/);
  assert.match(positioning, /Do not claim that Peso/);
});
