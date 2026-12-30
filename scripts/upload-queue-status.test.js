const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const vm = require('node:vm');
const runPolicy = require('../lib/analysisRunPolicy');
const errorPolicy = require('../lib/backendErrorPolicy');

const UPLOAD = { videoId: 'fixture-video', storagePath: 'fixture-owner/fixture-video.mp4',
  status: 'uploaded', uploadedFileSizeBytes: 10 };
const QUEUE = { video_id: UPLOAD.videoId, job_id: 'fixture-job', status: 'queued' };
const AUTH_MESSAGE = 'Synthetic auth recovery message.';
const QUALITY_MESSAGE = 'Synthetic quality validation error.';

// Exercise the actual submission handlers and server-owned cleanup helper.
// Extracting these declarations keeps the test independent of browser, uploads,
// real Auth credentials, or network, while retaining all handler branches.
function declaration(file, name) {
  const fullPath = path.join(__dirname, '..', file);
  const source = ts.createSourceFile(fullPath, fs.readFileSync(fullPath, 'utf8'), ts.ScriptTarget.Latest, true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const matches = [];
  function visit(node) {
    if (ts.isFunctionDeclaration(node) && node.name?.text === name ||
        ts.isVariableStatement(node) && node.declarationList.declarations.some(item => item.name.getText(source) === name)) {
      matches.push(node.getText(source).replace(/^export /, ''));
    } else ts.forEachChild(node, visit);
  }
  visit(source);
  assert.equal(matches.length, 1, name);
  return matches[0];
}

const cleanup = declaration('lib/videoUpload.ts', 'cleanupUploadedVideoForAnalysis');
const handlers = [
  ['initial', 'src/screens/UploadVideoScreen.tsx', 'handleStartAnalysis'],
  ['quality continuation', 'src/screens/UploadVideoScreen.tsx', 'handleContinueAfterQualityWarning'],
  ['legacy hook', 'src/hooks/useUploadVideoSession.ts', 'handleStartAnalysis'],
];

async function runHandler([label, file, name], { queueFailure = 'network', cleanupFailure = true, qualityFailure = false, uploadFailure = false } = {}) {
  const requests = [], errors = [], statuses = [], handoffs = [], warnings = [];
  const ref = current => ({ current });
  const error = new Error('Synthetic queue request failed');
  const context = {
    ...runPolicy, ...errorPolicy,
    AbortController, Error, __DEV__: false, console: { log() {}, warn() {} },
    user: { id: 'fixture-owner' }, supabase: {}, uploading: false, analysisRunning: false,
    analysisStatus: null, analysisResult: null, analysisVideoId: null,
    selectedVideo: { uri: 'fixture-video', fileName: 'fixture.mp4' },
    videoSetup: { exercise: 'Squat', angle: 'Side' }, setupSupported: true,
    sourceMode: 'library', trackingSetup: null, resolvedVideoDurationMs: 1000,
    mobileUploadFlow: false,
    analysisStartInFlightRef: ref(false), analysisQueuedForVideoRef: ref(null),
    analysisRunGenerationRef: ref(0), activeAnalysisRunRef: ref(null), activeUploadedVideoRef: ref(null),
    pendingQualityUploadRef: ref(label === 'quality continuation' ? UPLOAD : null),
    isAnalysisInProgress: status => status === 'queued' || status === 'processing',
    analysisRunIsCurrent: run => runPolicy.isAnalysisRunCurrent(context.analysisRunGenerationRef.current, run),
    setErrorMessage: value => errors.push(value), setStatusMessage: value => statuses.push(value),
    setAnalysisStatus: value => { context.analysisStatus = value; },
    setAnalysisVideoId: value => { context.analysisVideoId = value; },
    setAnalysisRunning: value => { context.analysisRunning = value; },
    setUploading: value => { context.uploading = value; },
    rememberPendingQualityUpload: value => { context.pendingQualityUploadRef.current = value; },
    ...Object.fromEntries(['setQuotaWarningMessage', 'setDisplayedVideoSizeBytes', 'setQualityPreflight',
      'setQualityAdvisoryAcknowledged'].map(key => [key, () => {}])),
    testBackendConnection: async () => {},
    async uploadVideoForAnalysis() {
      requests.push('upload');
      if (uploadFailure) throw new Error('Synthetic upload failed');
      return UPLOAD;
    },
    getFreshBackendAccessToken: async () => 'fixture-token',
    requiresQualityPreflight: () => true,
    async runVideoQualityPreflight() {
      requests.push('quality');
      if (qualityFailure) throw new Error(QUALITY_MESSAGE);
      return {};
    },
    getQualityPreflightQueueDecision: () => ({ mustReplaceVideo: false, needsConfirmation: false }),
    measureSubmissionPhase: async (_, action) => action(),
    async triggerVideoAnalysis(id) {
      assert.equal(id, UPLOAD.videoId);
      requests.push('queue');
      if (queueFailure) throw error;
      return QUEUE;
    },
    async markVideoUploadFailed(id) {
      assert.equal(id, UPLOAD.videoId);
      requests.push('cleanup');
      if (cleanupFailure) throw new Error('Synthetic cleanup failed');
      // Even this acknowledgement says only "failed", not that files were erased.
      return { video_id: id, status: 'failed' };
    },
    logVideoUploadWarning: (...args) => warnings.push(args),
    isBackendAuthError: value => value === error && queueFailure === 'auth',
    backendAuthRecoveryMessage: () => AUTH_MESSAGE,
    handoffToQueuedAnalysis: value => { handoffs.push(value); },
  };
  const compiled = ts.transpileModule(cleanup + '\n' + declaration(file, name) + '\n' + name + '()', {
    compilerOptions: { target: ts.ScriptTarget.ES2022 },
  }).outputText;
  await vm.runInNewContext(compiled, context);
  return { requests, errors, statuses, handoffs, warnings, context };
}

for (const handler of handlers) {
  for (const cleanupFailure of [true, false]) {
    test(`${handler[0]} queue error stays truthful with ${cleanupFailure ? 'rejected cleanup' : 'failed-row acknowledgement'}`, async () => {
      const f = await runHandler(handler, { cleanupFailure });
      const message = f.errors.at(-1);
      assert.match(message, /Video uploaded/i);
      assert.match(message, /couldn’t confirm analysis started/i);
      assert.match(message, /File cleanup is not confirmed/i);
      assert.match(message, /Check Home for activity before trying again/i);
      assert.doesNotMatch(message, /cleaned up|synthetic queue request failed|synthetic cleanup failed/i);
      assert.deepEqual(f.requests.filter(request => ['queue', 'cleanup'].includes(request)), ['queue', 'cleanup']);
      assert.equal(f.warnings.length, cleanupFailure ? 1 : 0);
      assert.equal(f.handoffs.length, 0);
      assert.equal(f.context.analysisStatus, null);
      assert.equal(f.context.analysisStartInFlightRef.current, false);
      assert.equal(f.context.uploading, false);
    });
  }

  test(`${handler[0]} acknowledged queue preserves queued result and does not clean up`, async () => {
    const f = await runHandler(handler, { queueFailure: null });
    assert.deepEqual(f.requests.filter(request => ['queue', 'cleanup'].includes(request)), ['queue']);
    assert.equal(f.errors.at(-1), null);
    assert.equal(f.context.analysisStatus, 'queued');
    assert.equal(f.context.analysisQueuedForVideoRef.current, UPLOAD.videoId);
    assert.equal(f.handoffs.length, handler[0] === 'legacy hook' ? 0 : 1);
    if (f.handoffs.length) {
      assert.equal(f.handoffs[0].videoId, UPLOAD.videoId);
      assert.equal(f.handoffs[0].jobId, QUEUE.job_id);
    }
  });

  test(`${handler[0]} Auth recovery remains specific`, async () => {
    const f = await runHandler(handler, { queueFailure: 'auth' });
    assert.equal(f.errors.at(-1), AUTH_MESSAGE);
    assert.deepEqual(f.requests.filter(request => ['queue', 'cleanup'].includes(request)), ['queue', 'cleanup']);
  });
}

test('initial preflight and pre-upload errors retain their specific messages', async () => {
  const quality = await runHandler(handlers[0], { qualityFailure: true });
  assert.equal(quality.errors.at(-1), QUALITY_MESSAGE);
  assert.deepEqual(quality.requests, ['upload', 'quality', 'cleanup']);
  const upload = await runHandler(handlers[0], { uploadFailure: true });
  assert.equal(upload.errors.at(-1), 'Synthetic upload failed');
  assert.deepEqual(upload.requests, ['upload']);
});
