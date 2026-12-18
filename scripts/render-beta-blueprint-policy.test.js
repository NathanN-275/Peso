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
  assert.equal(staging[0].healthCheckPath, '/health/ready');
  assert.equal(staging[1].name, 'peso-public-beta-staging-worker');

  const preferences = require('../config/public-beta-owner-preferences.json');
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
      assert.deepEqual(env.UPLOAD_RESERVATIONS_ENABLED, { value: service === api ? 'false' : 'true' });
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

test('beta validation runs Blueprint, policy, runtime, and peso-staging migration gates without deploying', () => {
  assert.match(workflow, /render blueprints validate render-beta\.yaml --workspace "\$RENDER_WORKSPACE_ID"/);
  assert.match(workflow, /render blueprints validate render-public-beta-staging\.yaml --workspace "\$RENDER_WORKSPACE_ID"/);
  assert.match(workflow, /RENDER_API_KEY: \$\{\{ secrets\.RENDER_API_KEY \}\}/);
  assert.match(workflow, /npm run test:policy/);
  assert.match(workflow, /npm run typecheck/);
  assert.match(workflow, /python -m pytest tests/);
  assert.match(workflow, /docker build --pull/);
  assert.match(workflow, /verify_container_runtime\.sh/);
  assert.match(workflow, /node scripts\/student-environment\.js --database-only/);
  assert.match(workflow, /supabase migration list --db-url "\$SUPABASE_DB_URL"/);
  assert.match(workflow, /supabase db push --db-url "\$SUPABASE_DB_URL" --dry-run/);
  assert.doesNotMatch(workflow, /render deploys create|render blueprint sync|supabase db push --db-url "\$SUPABASE_DB_URL"\s*$/m);
});

test('manual staging preview pins reviewed source without accepting arbitrary branches or mutable refs', () => {
  assert.match(workflow, /release_sha:\n\s+description:[^\n]+\n\s+required: true\n\s+type: string/);
  assert.match(workflow, /refs\/heads\/main\|refs\/heads\/feat\/combined-public-beta/);
  assert.match(workflow, /git merge-base --is-ancestor "\$EXPECTED_SOURCE_COMMIT" "\$GITHUB_SHA"/);
  assert.match(workflow, /\^\[a-f0-9\]\{40\}\$/);
  assert.match(workflow, /test "\$\(git rev-parse HEAD\)" = "\$EXPECTED_SOURCE_COMMIT"/);
  assert.match(workflow, /ref: \$\{\{ inputs\.release_sha \}\}/);
  assert.match(workflow, /needs: validate[\s\S]*environment: student/);
  assert.match(workflow, /source_commit=%s\\nworkflow_commit=%s\\n/);
  assert.match(workflow, /sha256sum supabase\/migrations\/\*\.sql/);
  assert.doesNotMatch(workflow, /pull_request_target|secrets: inherit/);
});
