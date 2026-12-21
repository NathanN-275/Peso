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

const CLIP = new File(['fixture-video-bytes'], 'fixture.mp4', { type: 'video/mp4' });
const CONTENT = '/upload-reservations/fixture/content';

async function upload({ platform = 'web', browserOrigin = PAGE, backend = API,
  auth = 'bearer', transferPath = CONTENT } = {}) {
  const { calls, env } = transport({ platform, browserOrigin, backend });
  const resolveBackendApiConfig = () => ({ url: backend, source: 'fixture' });
  const uploadEnv = { ...env, console: { log() {}, warn() {}, error() {} },
    fetch: async (url, init) => {
      if (url === 'blob:fixture') return new Response(CLIP);
      calls.push([url, init]);
      if (url === backend + '/upload-reservations') {
        return Response.json({ reservation_id: 'fixture', upload_url: transferPath, upload_method: 'PUT',
          upload_authentication: auth, upload_headers: { 'Content-Type': 'video/mp4' } });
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
    './backendAuth': { getFreshBackendAccessToken: async () => TOKEN },
    './pinTrackingCapabilityPolicy': { shouldCheckPinTrackingCapability: () => false },
    './qualityPreflightPolicy': { requiresQualityPreflight: () => false },
    './submissionTiming': { measureSubmissionPhase: (_phase, run) => run() },
    './supabase': { supabase: { auth: { getUser: async () => ({ data: { user: { id: 'fixture' } } }) } } },
  }, uploadEnv);
  const result = await video.uploadVideoForAnalysis({
    asset: { uri: 'blob:fixture', file: CLIP, fileSize: CLIP.size, fileName: CLIP.name, mimeType: CLIP.type },
    exercise: 'Squat', angle: 'Side',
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
