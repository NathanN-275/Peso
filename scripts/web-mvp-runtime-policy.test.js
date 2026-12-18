const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const read = name => fs.readFileSync(path.resolve(__dirname, '..', name), 'utf8');

test('MVP dependency pins match the maintained backend set with Azure SDKs removed', () => {
  const pins = name => read(name).split('\n').map(line => line.trim()).filter(line => line && !line.startsWith('#'));
  assert.deepEqual(pins('backend/requirements-mvp.txt'), pins('backend/requirements.txt').filter(line => !line.startsWith('azure-')));
  assert.ok(pins('backend/requirements-mvp.txt').every(line => /^[a-z0-9_-]+(?:\[[a-z,]+\])?==[^ ]+$/.test(line)));
});

test('MVP image retains the complete verified media build while excluding the Azure adapter', () => {
  const mvp = read('Dockerfile.mvp');
  const normalized = mvp.replace('COPY backend/requirements-mvp.txt ./requirements.txt', 'COPY backend/requirements.txt ./requirements.txt')
    .replace('ENV PESO_RUNTIME_PROFILE=web-mvp \\\n    PYTHONDONTWRITEBYTECODE=1', 'ENV PYTHONDONTWRITEBYTECODE=1');
  const userBlock = "# Only the private API needs Render's group-readable runtime secret files.\n# An explicit GID in USER disables supplementary groups. Keep the default\n# unchanged and allow only the two non-root identities below.\nARG PESO_MVP_USER=10001:10001\nRUN case \"$PESO_MVP_USER\" in \\\n      10001:10001) ;; \\\n      10001) addgroup -g 1000 renderfiles && addgroup peso renderfiles ;; \\\n      *) exit 1 ;; \\\n    esac\nUSER ${PESO_MVP_USER}";
  assert.ok(normalized.includes(userBlock));
  assert.equal(normalized.replace(userBlock, 'USER 10001:10001'), read('Dockerfile'));
  assert.match(read('Dockerfile.mvp.dockerignore'), /^\*\*$/m);
  assert.match(read('Dockerfile.mvp.dockerignore'), /^!backend\/requirements-mvp\.txt$/m);
  assert.match(read('Dockerfile.mvp.dockerignore'), /^backend\/app\/services\/azure_blob_storage\.py$/m);
});

test('both production Blueprints select the Azure-free MVP image and Supabase provider', () => {
  for (const file of ['render-public-beta.yaml', 'render-public-beta-worker.yaml']) {
    const block = read(file);
    assert.match(block, /dockerfilePath: \.\/Dockerfile\.mvp\n/);
    assert.match(block, /PESO_RUNTIME_PROFILE\n\s+value: web-mvp/);
    assert.match(block, /UPLOAD_STORAGE_PROVIDER\n\s+value: supabase/);
    assert.match(block, /autoDeployTrigger: "off"/);
    assert.doesNotMatch(block, /key: AZURE_|azurecontainerapps|blob\.core\.windows\.net/);
  }
});

test('avatar normalization tests run against the pinned MVP runtime, not Ubuntu FFmpeg', () => {
  const security = read('.github/workflows/security.yml');
  const backendJob = security.split('\n  backend-security:\n')[1].split('\n  frontend-security:\n')[0];
  assert.match(backendJob, /PESO_SKIP_AVATAR_NORMALIZER_TESTS: "true"/);

  const runtime = read('scripts/verify_container_runtime.sh');
  assert.match(runtime, /loadTestsFromName\("test_avatar_writes\.AvatarNormalizerTests"\)/);
  assert.match(runtime, /--network none --read-only[\s\S]*\/checks\/tests:ro/);
  assert.match(read('backend/tests/test_avatar_writes.py'), /PESO_SKIP_AVATAR_NORMALIZER_TESTS/);
});

test('required container and Render validation build the MVP artifact and verify SDK absence', () => {
  for (const name of ['security.yml', 'render-beta-validate.yml']) {
    assert.match(read('.github/workflows/' + name), /docker build --pull --file Dockerfile\.mvp --tag/);
  }
  const runtime = read('scripts/container_runtime_check.py');
  assert.match(runtime, /find_spec\('azure'\) is None/);
  assert.match(runtime, /find_spec\('app.services.azure_blob_storage'\) is None/);
});
