const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.resolve(__dirname, '..');
const beta = fs.readFileSync(path.join(root, 'render-beta.yaml'), 'utf8');
const YAML = require('yaml');
const production = fs.readFileSync(path.join(root, 'render.yaml'), 'utf8');
const netlify = fs.readFileSync(path.join(root, 'netlify.toml'), 'utf8');
const workflow = fs.readFileSync(path.join(root, '.github/workflows/render-beta-validate.yml'), 'utf8');

function serviceBlock(name, nextName) {
  const start = beta.indexOf(`    name: ${name}`);
  const end = nextName ? beta.indexOf(`    name: ${nextName}`, start) : beta.length;
  assert.ok(start >= 0 && end > start, `missing ${name}`);
  return beta.slice(start, end);
}

test('Render beta is isolated from the unchanged production Blueprint', () => {
  assert.match(production, /name: Peso-backend/);
  assert.match(production, /name: peso-analysis-worker/);
  assert.doesNotMatch(production, /peso-beta-/);
  assert.match(beta, /name: peso-beta-api/);
  assert.match(beta, /name: peso-beta-analysis-worker/);
  assert.doesNotMatch(beta, /name: Peso-backend|name: peso-analysis-worker\n/);
});

function readServices(file) {
  const blueprint = YAML.parse(fs.readFileSync(path.join(root, file), 'utf8'));
  assert.deepEqual(Object.keys(blueprint), ['services'], file);
  return blueprint.services;
}

test('production API and worker have independent plans, staging stays paired', () => {
  const apiFile = 'render-public-beta.yaml';
  const workerFile = 'render-public-beta-worker.yaml';
  const apiOnly = readServices(apiFile);
  const workerOnly = readServices(workerFile);
  assert.equal(apiOnly.length, 1);
  assert.equal(workerOnly.length, 1);
  const api = apiOnly[0];
  assert.equal(api.type, 'pserv');
  assert.equal(api.name, 'peso-public-beta-api');
  assert.ok(!('domains' in api) && !('healthCheckPath' in api));
  assert.equal(api.dockerCommand, 'python -m uvicorn app.main:create_private_api --factory --host 0.0.0.0 --port 10000 --no-proxy-headers --ssl-keyfile /etc/secrets/peso-api.key --ssl-certfile /etc/secrets/peso-api-chain.pem');
  assert.equal(workerOnly[0].name, 'peso-public-beta-analysis-worker');
  assert.equal(workerOnly[0].maxShutdownDelaySeconds, 300);

  const staging = readServices('render-public-beta-staging.yaml');
  assert.equal(staging.length, 2);
  assert.equal(staging[0].type, 'web');
  assert.equal(staging[0].name, 'peso-public-beta-staging-api');
  assert.equal(staging[0].healthCheckPath, '/health');
  assert.equal(staging[0].dockerCommand, 'python -m uvicorn app.staging_origin:create_staging_api --factory --host 0.0.0.0 --port 10000 --no-proxy-headers');
  for (const key of ['PESO_STAGING_ACCESS_ISSUER', 'PESO_STAGING_ACCESS_AUDIENCE', 'PESO_STAGING_ACCESS_OWNER_EMAIL']) {
    assert.deepEqual(staging[0].envVars.find(entry => entry.key === key), { key, sync: false });
    assert.ok(!staging[1].envVars.some(entry => entry.key === key));
    assert.ok(!api.envVars.some(entry => entry.key === key));
    assert.ok(!workerOnly[0].envVars.some(entry => entry.key === key));
  }
  assert.equal(staging[1].name, 'peso-public-beta-staging-worker');

  const preferences = require('../config/public-beta-owner-preferences.json');
  const example = fs.readFileSync(path.join(root, 'backend/.env.example'), 'utf8');
  assert.equal(example.match(/^INTAKE_STOP_PROJECTED_MONTHLY_USD=(.*)$/m)?.[1],
    String(preferences.stop_new_uploads_at_projected_monthly_usd));
  const stagingBinding = require('../config/staging-web-release-binding.json');
  for (const [services, environment, project, cors] of [
    [[api, workerOnly[0]], 'production', preferences.supabase_project_ref, { sync: false }],
    [staging, 'student', 'iseqgaewjpjcxrndibep', { value: stagingBinding.site_origin }],
  ]) {
    assert.equal(services[0].plan, '0.5c-512mb');
    assert.equal(services[1].type, 'worker');
    assert.equal(services[1].plan, '1c-2g');
    assert.equal(services[1].dockerCommand, 'python -m app.jobs.analysis_worker');
    for (const service of services) {
      assert.equal(service.autoDeployTrigger, 'off');
      assert.equal(service.runtime, 'docker');
      assert.equal(service.dockerfilePath, './Dockerfile.mvp');
      assert.equal(service.dockerContext, '.');
      if (environment === 'production') assert.equal(service.region, 'virginia');
      const groups = service.envVars.filter(entry => 'fromGroup' in entry);
      assert.deepEqual(groups, service === api ? [{ fromGroup: 'peso-private-api-tls' }] : []);
      const variables = service.envVars.filter(entry => !('fromGroup' in entry));
      assert.ok(variables.every(entry => typeof entry.key === 'string' && entry.key.length > 0));
      const env = Object.fromEntries(variables.map(({ key, ...entry }) => [key, entry]));
      assert.equal(Object.keys(env).length, variables.length, 'duplicate environment key');
      assert.deepEqual(env.PESO_MVP_USER, service === api ? { value: '10001' } : undefined);
      assert.deepEqual(env.PESO_DEPLOYMENT_ENVIRONMENT, { value: environment });
      assert.deepEqual(env.SUPABASE_URL, { value: `https://${project}.supabase.co` });
      assert.deepEqual(env.UPLOAD_STORAGE_PROVIDER, { value: 'supabase' });
      assert.deepEqual(env.UPLOAD_RESERVATIONS_ENABLED, { value: (service === api || service === staging[0]) ? 'false' : 'true' });
      assert.deepEqual(env.ANALYSIS_INTAKE_ENABLED, (service === api || service === staging[0] || service === staging[1]) ? { value: "false" } : undefined);
      assert.deepEqual(env.INTAKE_STOP_PROJECTED_MONTHLY_USD, { value: String(preferences.stop_new_uploads_at_projected_monthly_usd) });
      assert.deepEqual(env.SAVED_VIDEO_STORAGE_TTL_HOURS, { value: '72' });
      assert.deepEqual(env.PRIVATE_MEDIA_ENABLED, { value: 'false' });
      assert.deepEqual(env.BACKEND_CORS_ORIGINS, cors);
      for (const key of ['BUDGET_SHUTDOWN_TOKEN', 'SUPABASE_SERVICE_ROLE_KEY', 'CLEANUP_JOB_TOKEN']) {
        assert.deepEqual(env[key], { sync: false });
      }
      const otherProject = environment === 'production' ? 'iseqgaewjpjcxrndibep' : preferences.supabase_project_ref;
      assert.ok(!JSON.stringify(service).includes(otherProject));
      assert.doesNotMatch(JSON.stringify(service), /SUPABASE_JWT_SECRET|PRIVATE_MEDIA_PUBLIC_ORIGIN|PRIVATE_MEDIA_BROWSER_ORIGINS|US_IP_BETA_ENABLED|TRUSTED_PROXY_CIDRS|main\.usepeso\.com|peso-beta-/);
    }
  }
});

test('each production Blueprint triggers validation without provisioning', () => {
  const config = YAML.parse(workflow);
  const commands = config.jobs.validate.steps.flatMap(step => (step.run || '').split('\n'));
  for (const file of ['render-public-beta.yaml', 'render-public-beta-worker.yaml']) {
    assert.ok(config.on.pull_request.paths.includes(file));
    assert.ok(commands.includes(`render blueprints validate ${file} --workspace "$RENDER_WORKSPACE_ID"`));
  }
});

test('both beta services use the root Dockerfile and manual deploys', () => {
  for (const block of [
    serviceBlock('peso-beta-api', 'peso-beta-analysis-worker'),
    serviceBlock('peso-beta-analysis-worker'),
  ]) {
    assert.match(block, /runtime: docker/);
    assert.match(block, /dockerfilePath: \.\/Dockerfile/);
    assert.match(block, /dockerContext: \./);
    assert.match(block, /autoDeployTrigger: "off"/);
    assert.match(block, /PESO_DEPLOYMENT_ENVIRONMENT\n\s+value: student/);
    assert.match(block, /BACKEND_ENV\n\s+value: production/);
    assert.match(block, /BACKEND_CORS_ORIGINS\n\s+value: https:\/\/main\.usepeso\.com\n/);
    assert.doesNotMatch(block, /main--peso-webapp|value: https:\/\/main\.usepeso\.com[,/*]/);
    assert.match(block, /UPLOAD_RESERVATIONS_ENABLED\n\s+value: "true"/);
    assert.match(block, /UPLOAD_STORAGE_PROVIDER\n\s+value: supabase/);
    assert.doesNotMatch(block, /AZURE_BLOB|BUDGET_SHUTDOWN/);
    for (const key of [
      'SUPABASE_URL',
      'SUPABASE_SERVICE_ROLE_KEY',
      'SUPABASE_JWT_SECRET',
      'CLEANUP_JOB_TOKEN',
    ]) {
      assert.match(block, new RegExp(`${key}\\n\\s+sync: false`));
    }
  }
});

test('beta API readiness and Starter worker sizing are explicit', () => {
  assert.match(serviceBlock('peso-beta-api', 'peso-beta-analysis-worker'), /healthCheckPath: \/health\/ready/);
  assert.match(serviceBlock('peso-beta-analysis-worker'), /plan: starter/);
  assert.match(serviceBlock('peso-beta-analysis-worker'), /dockerCommand: python -m app\.jobs\.analysis_worker/);
});

test('only the historical private main deploy receives the bound Render beta environment', () => {
  const { APP_SITE_ID, buildEnvironment } = require('./netlify-build');
  const stagingBinding = require('../config/render-beta-release-binding.json');
  assert.deepEqual(buildEnvironment({ SITE_ID: APP_SITE_ID, CONTEXT: 'branch-deploy', BRANCH: 'main' }), {
    SITE_ID: APP_SITE_ID, CONTEXT: 'branch-deploy', BRANCH: 'main', PESO_RELEASE_ENV: 'render-beta',
    EXPO_PUBLIC_SUPABASE_URL: 'https://iseqgaewjpjcxrndibep.supabase.co',
    EXPO_PUBLIC_PRODUCTION_BACKEND_URL: stagingBinding.api_url,
    EXPO_PUBLIC_AUTH_CHALLENGE_URL: 'https://main--peso-webapp.netlify.app/auth/turnstile/',
    EXPO_PUBLIC_PRIVATE_MEDIA_ENABLED: 'false',
  });
  assert.doesNotMatch(netlify, /\[context\.[^\]]*environment\]/);
  assert.doesNotMatch(netlify, /EXPO_PUBLIC_|PESO_RELEASE_ENV/);
});

test('beta validation runs Blueprint, policy, and runtime gates without deploying', () => {
  assert.match(workflow, /render blueprints validate render-beta\.yaml --workspace "\$RENDER_WORKSPACE_ID"/);
  assert.match(workflow, /render blueprints validate render-public-beta-staging\.yaml --workspace "\$RENDER_WORKSPACE_ID"/);
  assert.match(workflow, /RENDER_API_KEY: \$\{\{ secrets\.RENDER_API_KEY \}\}/);
  assert.match(workflow, /npm run test:policy/);
  assert.match(workflow, /npm run typecheck/);
  assert.match(workflow, /python -m pytest tests/);
  assert.match(workflow, /docker build --pull/);
  assert.match(workflow, /verify_container_runtime\.sh/);
  assert.deepEqual(Object.keys(YAML.parse(workflow).jobs), ['validate']);
  assert.doesNotMatch(workflow, /SUPABASE_DB_URL|supabase db push|supabase migration list|render deploys create|render blueprint sync/);
});

test('manual beta validation pins reviewed source without accepting arbitrary branches or mutable refs', () => {
  assert.match(workflow, /release_sha:\n\s+description:[^\n]+\n\s+required: true\n\s+type: string/);
  assert.match(workflow, /refs\/heads\/main\|refs\/heads\/feat\/combined-public-beta/);
  assert.match(workflow, /git merge-base --is-ancestor "\$EXPECTED_SOURCE_COMMIT" "\$GITHUB_SHA"/);
  assert.match(workflow, /\^\[a-f0-9\]\{40\}\$/);
  assert.match(workflow, /test "\$\(git rev-parse HEAD\)" = "\$EXPECTED_SOURCE_COMMIT"/);
  assert.doesNotMatch(workflow, /pull_request_target|secrets: inherit/);
});

test('staging zero-pending preview never runs on PRs or reads the secret in setup', () => {
  const raw = fs.readFileSync(path.join(root, '.github/workflows/staging-migration-preview.yml'), 'utf8');
  const doc = YAML.parse(raw);
  assert.deepEqual(Object.keys(doc.on), ['workflow_dispatch']);
  assert.deepEqual(Object.keys(doc.on.workflow_dispatch.inputs), ['reviewed_main_sha']);
  assert.equal(doc.on.workflow_dispatch.inputs.reviewed_main_sha.required, true);
  assert.equal(doc.on.workflow_dispatch.inputs.reviewed_main_sha.type, 'string');
  assert.deepEqual(doc.permissions, { contents: 'read' });
  assert.deepEqual(Object.keys(doc.jobs), ['preview']);
  const job = doc.jobs.preview;
  assert.equal(job.if, "github.event_name == 'workflow_dispatch' && github.repository == 'NathanN-275/Peso' && github.ref == 'refs/heads/main' && github.ref_protected && github.run_attempt == 1 && inputs.reviewed_main_sha == github.sha");
  assert.equal(job.environment, 'staging-ledger-preview');
  const [checkout, setup, check] = job.steps;
  assert.equal(job.steps.length, 3);
  assert.match(checkout.uses, /^actions\/checkout@[a-f0-9]{40}$/);
  assert.deepEqual(checkout.with, { ref: '${{ github.sha }}', 'fetch-depth': 0, 'persist-credentials': false });
  assert.match(setup.run, /0f59df9e6837e876f309e0b4f47005133c51296e85a02727b2927f33ed9adb2d/);
  assert.match(setup.run, /700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7/);
  assert.match(setup.run, /releases\/download\/v2\.98\.2\/supabase_linux_amd64\.tar\.gz/);
  assert.equal((setup.run.match(/sha256sum --check --status/g) || []).length, 3);
  assert.match(setup.run, /test "\$REVIEWED_MAIN_SHA" = "\$GITHUB_SHA"/);
  assert.match(setup.run, /psql_bin=\/usr\/lib\/postgresql\/16\/bin\/psql/);
  assert.match(setup.run, /"\$REVIEWED_PSQL_SHA256" "\$psql_bin" \| sha256sum --check --status/);
  assert.equal(setup.env.REVIEWED_PSQL_SHA256, '${{ vars.STAGING_LEDGER_PSQL_SHA256 }}');
  assert.equal(setup.env.REVIEWED_MAIN_SHA, '${{ inputs.reviewed_main_sha }}');
  assert.ok(YAML.parse(workflow).on.pull_request.paths.includes('.github/workflows/staging-migration-preview.yml'));
  assert.match(workflow, /unittest discover -s scripts -p test_staging_migration_preview\.py/);
  assert.equal(check.env.STAGING_LEDGER_READBACK_DB_URL, '${{ secrets.STAGING_LEDGER_READBACK_DB_URL }}');
  assert.deepEqual(raw.match(/\$\{\{\s*secrets\.[^}]+\}\}/g), ['${{ secrets.STAGING_LEDGER_READBACK_DB_URL }}']);
  assert.match(check.run, /python3 -B scripts\/staging_migration_preview\.py/);
  assert.match(check.run, /--source 33850ca00914e981f45ab619654a9e457606a583/);
  assert.doesNotMatch(raw, /upload-artifact|supabase db push|\|\s*tee|RENDER_API_KEY|set -x/);
});
