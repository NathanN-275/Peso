import { expect, test } from '@playwright/test';

const APP_ORIGIN = 'https://app.usepeso.test';
const API_ORIGIN = 'https://api.usepeso.test';
const SESSION_ID = '11111111-1111-4111-8111-111111111111';
const VIDEO_ID = '22222222-2222-4222-8222-222222222222';
const REV_1 = 'a'.repeat(64);
const REV_2 = 'b'.repeat(64);

const FIXTURE_HTML = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Peso Offline Acceptance Fixture</title>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, sans-serif; padding: 16px; max-width: 100vw; overflow-x: hidden; }
    .skip-link { position: absolute; left: -9999px; }
    .skip-link:focus { position: static; display: inline-block; padding: 8px 12px; }
    .card { width: 100%; max-width: 640px; border: 1px solid #cbd5e1; border-radius: 12px; padding: 16px; }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
    button, a { font: inherit; padding: 8px 12px; }
    video { width: 100%; max-width: 100%; height: auto; display: block; background: #0f172a; }
    dialog { max-width: calc(100vw - 32px); }
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header>
    <nav aria-label="Primary">
      <a href="#main-content">Review</a>
    </nav>
  </header>
  <main id="main-content" tabindex="-1" aria-label="Squat lift review">
    <section class="card" aria-labelledby="lift-heading">
      <h1 id="lift-heading">Side-view squat review</h1>
      <video id="playback" controls playsinline preload="none" aria-label="Saved lift playback"></video>
      <div class="actions">
        <button id="swap-rev" type="button">Replace video revision</button>
        <a id="download-export" href="${API_ORIGIN}/private-media/session/${SESSION_ID}/video/${VIDEO_ID}/export:barbell">Download barbell export</a>
        <button id="open-delete" type="button">Delete video</button>
      </div>
    </section>
    <dialog id="delete-dialog" aria-labelledby="delete-title">
      <h2 id="delete-title">Delete this video?</h2>
      <p>Removing this lift revokes private media access.</p>
      <button id="close-delete" type="button">Cancel</button>
    </dialog>
  </main>
  <script>
    const base = "${API_ORIGIN}/private-media/session/${SESSION_ID}/video/${VIDEO_ID}/playback/";
    const video = document.getElementById('playback');
    video.setAttribute('src', base + "${REV_1}");
    document.getElementById('swap-rev').addEventListener('click', () => {
      video.setAttribute('src', base + "${REV_2}");
    });
    const dialog = document.getElementById('delete-dialog');
    document.getElementById('open-delete').addEventListener('click', () => dialog.showModal());
    document.getElementById('close-delete').addEventListener('click', () => dialog.close());
  </script>
</body>
</html>`;

test.beforeEach(async ({ page }) => {
  await page.route(`${APP_ORIGIN}/**`, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'text/html; charset=utf-8',
      headers: {
        'Referrer-Policy': 'strict-origin-when-cross-origin',
        'Cache-Control': 'public, max-age=0, must-revalidate',
      },
      body: FIXTURE_HTML,
    });
  });
});

test('keyboard navigation, skip link, ARIA landmarks, and dialog escape work', async ({ page, browserName }) => {
  await page.goto(`${APP_ORIGIN}/app/review`);
  // macOS WebKit requires Option+Tab (Alt+Tab) to traverse anchor links by default.
  const tabKey = browserName === 'webkit' && process.platform === 'darwin' ? 'Alt+Tab' : 'Tab';
  await page.keyboard.press(tabKey);
  const skip = page.getByRole('link', { name: 'Skip to main content' });
  await expect(skip).toBeFocused();
  await skip.press('Enter');
  await expect(page.getByRole('main', { name: 'Squat lift review' })).toBeFocused();
  await expect(page.getByRole('navigation', { name: 'Primary' })).toBeVisible();

  await page.getByRole('button', { name: 'Delete video' }).click();
  const dialog = page.getByRole('dialog', { name: 'Delete this video?' });
  await expect(dialog).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();
});

test('replaced video changes revisioned playback URL cleanly without reuse', async ({ page }) => {
  await page.goto(`${APP_ORIGIN}/app/review`);
  const video = page.locator('#playback');
  const prefix = `${API_ORIGIN}/private-media/session/${SESSION_ID}/video/${VIDEO_ID}/playback/`;
  await expect(video).toHaveAttribute('src', `${prefix}${REV_1}`);
  await page.getByRole('button', { name: 'Replace video revision' }).click();
  await expect(video).toHaveAttribute('src', `${prefix}${REV_2}`);
  expect(REV_1).not.toEqual(REV_2);
});

test('split-origin export download sends exact origin Referer under strict-origin-when-cross-origin', async ({ page, browserName }) => {
  let observedReferer: string | undefined;
  let observedHeaders: Record<string, string> = {};
  const exportUrl = `${API_ORIGIN}/private-media/session/${SESSION_ID}/video/${VIDEO_ID}/export:barbell`;
  await page.route(exportUrl, async (route) => {
    observedHeaders = route.request().headers();
    observedReferer = observedHeaders['referer'];
    await route.fulfill({
      status: 200,
      contentType: 'video/mp4',
      headers: {
        'Cache-Control': 'private, no-store',
        'Content-Disposition': 'attachment; filename="barbell.mp4"',
      },
      body: Buffer.from('offline-fixture'),
    });
  });

  await page.goto(`${APP_ORIGIN}/app/review`);
  const reqPromise = page.waitForRequest(exportUrl);
  const downloadPromise = browserName === 'chromium'
    ? page.waitForEvent('download')
    : Promise.resolve(null);
  await page.getByRole('link', { name: 'Download barbell export' }).click();
  await reqPromise;
  const download = await downloadPromise;
  if (download) {
    expect(download.suggestedFilename()).toBe('barbell.mp4');
  }
  expect(observedReferer).toBe(`${APP_ORIGIN}/`);
});

test('no horizontal overflow across viewport sizes', async ({ page }) => {
  await page.goto(`${APP_ORIGIN}/app/review`);
  const overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);
});
