const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');

const PAGE = 'https://staging.usepeso.com';
const API = 'https://api-staging.usepeso.com';
const TOKEN = 'peso-fixture-token';

function loadClient(filename, mocks, env) {
  const file = path.join(__dirname, '../lib', filename);
  const { outputText } = ts.transpileModule(readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  });
  const mod = { exports: {} };
  const register = name => Object.hasOwn(mocks, name) ? mocks[name] : require(path.resolve(path.dirname(file), name));
  return new Function('require', 'module', 'exports', ...Object.keys(env),
    outputText + '\nreturn module.exports;')(register, mod, mod.exports, ...Object.values(env));
}

function transport({ platform = 'web', browserOrigin = PAGE, backend = API } = {}) {
  const calls = [];
  const env = { __DEV__: false, window: browserOrigin ? { location: { origin: browserOrigin } } : undefined,
    fetch: async (url, init) => {
      calls.push([url, init]);
      return Response.json({ reservation_id: 'fixture' });
    },
  };
  const api = loadClient('backendApi.ts', {
    'react-native': { Platform: { OS: platform } },
    './backendConfig': { resolveBackendApiConfig: () => ({ url: backend, source: 'fixture' }) },
  }, env);
  return { calls, env, api };
}

test('the staging Web App reserves an upload with Access cookies and the Peso bearer', async () => {
  const { api, calls } = transport();
  await api.createUploadReservation({ file_name: 'fixture.mp4' }, TOKEN);
  assert.equal(calls.length, 1);
  const [url, request] = calls[0];
  assert.equal(url, API + '/upload-reservations');
  assert.equal(request.method, 'POST');
  assert.equal(request.credentials, 'include');
  assert.equal(request.redirect, 'error');
  assert.equal(request.headers.Authorization, 'Bearer ' + TOKEN);
});

test('staging avatar uploads send the profile revision even for the first photo', async () => {
  const { api, calls } = transport();
  const photo = new Blob(['fixture'], { type: 'image/png' });
  for (const revision of [null, 'fixture-revision']) {
    await api.uploadOwnProfileAvatar(TOKEN, revision, photo, photo.type);
    const [url, request] = calls.at(-1);
    assert.equal(url, API + '/profile/avatar');
    assert.equal(request.method, 'POST');
    assert.equal(request.credentials, 'include');
    assert.equal(request.redirect, 'error');
    assert.equal(request.headers.Authorization, 'Bearer ' + TOKEN);
    assert.equal(request.headers['Content-Type'], photo.type);
    assert.equal(request.headers['X-Peso-Profile-Revision'], revision ?? 'absent');
  }
  assert.equal(calls.length, 2);
});

const CLIP = new File(['fixture-video-bytes'], 'fixture.mp4', { type: 'video/mp4' });
const CONTENT = '/upload-reservations/fixture/content';

async function upload({ platform = 'web', browserOrigin = PAGE, backend = API,
  auth = 'bearer', transferPath = CONTENT, calls: history, afterTransfer, refreshed = null,
  limit, reportedSize = CLIP.size, useFile = true,
  afterCapabilities, afterReservation, signal, duringTransfer, transferStatus = 200, initialOwner = 'fixture' } = {}) {
  const { calls, env } = transport({ platform, browserOrigin, backend });
  const session = { access_token: TOKEN, user: { id: initialOwner }, expires_at: 4000000000 };
  const authClient = {
    getUser: async () => ({ data: { user: { id: 'fixture' } } }),
    getSession: async () => ({ data: { session } }),
    refreshSession: async () => ({ data: { session: refreshed } }),
  };
  const authModule = { supabase: { auth: authClient }, waitForAcceptedAuthSession: async value => value };
  const resolveBackendApiConfig = () => ({ url: backend, source: 'fixture' });
  const uploadEnv = { ...env, process: { env: { EXPO_PUBLIC_MAX_VIDEO_UPLOAD_BYTES: limit?.toString() } }, console: { log() {}, warn() {}, error() {} },
    fetch: async (url, init) => {
      if (url === 'blob:fixture') return new Response(CLIP);
      calls.push([url, init]);
      history?.push([init.method ?? 'GET', init.headers.Authorization]);
      if (init.method === 'PUT') {
        duringTransfer?.(init.signal);
        afterTransfer?.(session);
        return new Response(null, { status: transferStatus });
      }
      if (url === backend + '/videos/capabilities') {
        afterCapabilities(session);
        return Response.json({ side_squat_quality_preflight: true, quality_preflight_versions: ['side-squat-preflight-v1'] });
      }
      if (url === backend + '/upload-reservations') {
        afterReservation?.(session);
        return Response.json({ reservation_id: 'fixture', upload_url: transferPath, upload_method: 'PUT',
          upload_authentication: auth, upload_headers: { 'Content-Type': 'video/mp4', 'If-None-Match': '*' } });
      }
      if (url === backend + '/upload-reservations/fixture/complete') {
        return Response.json({ video_id: 'fixture-video', uploaded_size_bytes: CLIP.size });
      }
      return new Response(null, { status: 200 });
    },
  };
  const api = loadClient('backendApi.ts', {
    'react-native': { Platform: { OS: platform } },
    './backendConfig': { resolveBackendApiConfig },
  }, uploadEnv);
  const video = loadClient('videoUpload.ts', {
    'expo-constants': { default: {}, AppOwnership: { Expo: 'expo' }, __esModule: true },
    'react-native': { Platform: { OS: platform } },
    './backendApi': { ...api, getBackendApiUrl: () => backend },
    './backendAuth': loadClient('backendAuth.ts', { './supabase': authModule }, uploadEnv),
    './pinTrackingCapabilityPolicy': { shouldCheckPinTrackingCapability: () => false },
    './qualityPreflightPolicy': afterCapabilities ? require('../lib/qualityPreflightPolicy') : { requiresQualityPreflight: () => false },
    './submissionTiming': { measureSubmissionPhase: (_phase, run) => run() },
    './supabase': authModule,
  }, uploadEnv);
  const result = await video.uploadVideoForAnalysis({
    asset: { uri: 'blob:fixture', file: useFile ? CLIP : undefined, fileSize: reportedSize, fileName: CLIP.name, mimeType: CLIP.type },
    exercise: 'Squat', angle: 'Side', signal,
  });
  assert.equal(result.videoId, 'fixture-video');
  return calls;
}

test('the staging Web App reserves, transfers and completes a video with Access cookies', async () => {
  const calls = await upload();
  assert.deepEqual(calls.map(([url, init]) => [url, init.method, init.credentials, init.redirect]), [
    [API + '/upload-reservations', 'POST', 'include', 'error'],
    [API + CONTENT, 'PUT', 'include', 'error'],
    [API + '/upload-reservations/fixture/complete', 'POST', 'include', 'error'],
  ]);
  assert.equal(calls[1][1].body, CLIP);
  assert.deepEqual(calls.map(([, init]) => init.headers['If-None-Match']), [undefined, '*', undefined]);
  for (const [, request] of calls) assert.equal(request.headers.Authorization, 'Bearer ' + TOKEN);
});

test('signed storage transfers never opt into API cookies, even when returned on the staging API origin', async () => {
  for (const transferPath of ['https://storage.example.test/reserved', API + CONTENT]) {
    const calls = await upload({ auth: 'none', transferPath });
    const [[url, request]] = calls.filter(([, init]) => init.method === 'PUT');
    assert.equal(url, transferPath);
    assert.equal(request.credentials, 'omit');
    assert.equal(request.redirect, 'error');
    assert.equal(request.headers.Authorization, undefined);
  }
});

test('native, production, previews and noncanonical backends retain existing request credentials', async () => {
  for (const settings of [
    { platform: 'ios', browserOrigin: undefined },
    { browserOrigin: 'https://usepeso.com', backend: 'https://api.usepeso.com' },
    { browserOrigin: 'https://peso-staging-web.netlify.app' },
    { backend: 'https://api.usepeso.com' },
    { backend: 'http://api-staging.usepeso.com' },
    { backend: 'https://api-staging.usepeso.com:8443' },
  ]) {
    const calls = await upload(settings);
    assert.deepEqual(calls.map(([, request]) => [request.method, request.credentials, request.redirect]), [
      ['POST', undefined, undefined], ['PUT', 'omit', 'error'], ['POST', undefined, undefined],
    ]);
    for (const [, request] of calls) assert.equal(request.headers.Authorization, 'Bearer ' + TOKEN);
  }
});

test('a long upload refreshes for verification without repeating the transfer', async () => {
  const calls = await upload({
    afterTransfer(session) { session.expires_at = 1; },
    refreshed: { access_token: 'renewed', user: { id: 'fixture' } },
  });
  assert.deepEqual(calls.map(([, init]) => [init.method, init.headers.Authorization]), [
    ['POST', 'Bearer ' + TOKEN], ['PUT', 'Bearer ' + TOKEN], ['POST', 'Bearer renewed'],
  ]);
});

test('an interrupted transfer cancels once with the renewed owner token', async () => {
  const calls = [];
  await assert.rejects(upload({
    calls, transferStatus: 503, afterTransfer(session) { session.expires_at = 1; },
    refreshed: { access_token: 'renewed', user: { id: 'fixture' } },
  }), /upload failed/);
  assert.deepEqual(calls, [
    ['POST', 'Bearer ' + TOKEN], ['PUT', 'Bearer ' + TOKEN], ['DELETE', 'Bearer renewed'],
  ]);
});

test('a changed account cannot reserve, verify or cancel another owner’s upload', async () => {
  const calls = [];
  await assert.rejects(upload({ calls, initialOwner: 'other' }), /sign-in session/);
  assert.deepEqual(calls, []);
  for (const refreshed of [null, { access_token: 'other', user: { id: 'other' } }]) {
    const history = [];
    await assert.rejects(upload({
      calls: history, refreshed, afterTransfer(session) { session.expires_at = 1; },
    }), /sign-in session|logged in/);
    assert.deepEqual(history.map(([method]) => method), ['POST', 'PUT']);
  }
});

test('side squat preparation rechecks the owner before reserving capacity', async () => {
  const calls = [];
  await assert.rejects(upload({
    calls, afterCapabilities(session) { session.user.id = 'other'; },
  }), /sign-in session/);
  assert.deepEqual(calls, [['GET', 'Bearer ' + TOKEN]]);
});

test('changing accounts while reserving stops both signed and bearer transfers', async () => {
  for (const auth of ['bearer', 'none']) {
    const calls = [];
    await assert.rejects(upload({
      calls, auth, afterReservation(session) { session.user.id = 'other'; },
    }), /sign-in session/);
    assert.deepEqual(calls, [['POST', 'Bearer ' + TOKEN]]);
  }
});

test('leaving before reservation sends no video or reservation request', async () => {
  const controller = new AbortController();
  const calls = [];
  controller.abort();
  await assert.rejects(upload({ calls, signal: controller.signal }), /cancelled/);
  assert.deepEqual(calls, []);
});

test('leaving during reservation releases capacity without starting a PUT', async () => {
  const controller = new AbortController();
  const calls = [];
  await assert.rejects(upload({
    calls, signal: controller.signal, afterReservation() { controller.abort(); },
  }), /cancelled/);
  assert.deepEqual(calls.map(([method]) => method), ['POST', 'DELETE']);
});

test('leaving during a PUT aborts the transfer and skips verification even if fetch resolves', async () => {
  const controller = new AbortController();
  const calls = [];
  let transferSignal;
  await assert.rejects(upload({
    calls, signal: controller.signal,
    duringTransfer(signal) { transferSignal = signal; controller.abort(); },
  }), /cancelled/);
  assert.equal(transferSignal.aborted, true);
  assert.deepEqual(calls.map(([method]) => method), ['POST', 'PUT', 'DELETE']);
});

test('web checks actual file and URI blob bytes before reserving despite stale picker metadata', async () => {
  for (const useFile of [true, false]) {
    const calls = [];
    await assert.rejects(upload({ calls, useFile, limit: CLIP.size - 1, reportedSize: 1 }), /limit/);
    assert.deepEqual(calls, []);
    const accepted = await upload({ useFile, limit: CLIP.size });
    assert.equal(JSON.parse(accepted[0][1].body).size_bytes, CLIP.size);
  }
});
