const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const YAML = require('yaml');

const root = path.resolve(__dirname, '..');
const blueprintFile = 'render-public-beta-api.yaml';
const rawBlueprint = fs.readFileSync(path.join(root, blueprintFile), 'utf8');
const blueprint = YAML.parse(rawBlueprint);
const workflow = fs.readFileSync(path.join(root, '.github/workflows/render-beta-validate.yml'), 'utf8');
const preferences = require('../config/public-beta-owner-preferences.json');

test('production product API Blueprint defines a single web service without self-TLS or factory mode', () => {
  assert.deepEqual(Object.keys(blueprint), ['services']);
  assert.equal(blueprint.services.length, 1);

  const [api] = blueprint.services;
  assert.equal(api.type, 'web');
  assert.equal(api.name, 'peso-public-beta-product-api');
  assert.equal(api.runtime, 'docker');
  assert.equal(api.region, 'virginia');
  assert.equal(api.plan, '0.5c-512mb');
  assert.equal(api.dockerfilePath, './Dockerfile.mvp');
  assert.equal(api.dockerContext, '.');
  assert.equal(
    api.dockerCommand,
    'python -m uvicorn app.main:app --host 0.0.0.0 --port 10000 --no-proxy-headers',
  );
  assert.equal(api.healthCheckPath, '/health');
  assert.equal(api.autoDeployTrigger, 'off');
  assert.ok(!('domains' in api), 'unexpected custom domains in review-ready Blueprint');
  assert.doesNotMatch(api.dockerCommand, /--ssl-keyfile|--ssl-certfile|--factory|\/etc\/secrets\//);
  assert.match(rawBlueprint, /\/health\/ready/);
});

test('production product API Blueprint pins exact production envVars with all gates closed', () => {
  const [api] = blueprint.services;
  const groups = api.envVars.filter(entry => 'fromGroup' in entry);
  assert.deepEqual(groups, []);

  const variables = api.envVars.filter(entry => !('fromGroup' in entry));
  assert.ok(variables.every(entry => typeof entry.key === 'string' && entry.key.length > 0));
  const env = Object.fromEntries(variables.map(({ key, ...entry }) => [key, entry]));
  assert.equal(Object.keys(env).length, variables.length, 'duplicate environment key');

  assert.equal(preferences.supabase_project_ref, 'jfgiydtrskpqxyorvvbc');
  assert.deepEqual(env, {
    PESO_RUNTIME_PROFILE: { value: 'web-mvp' },
    BACKEND_ENV: { value: 'production' },
    PESO_DEPLOYMENT_ENVIRONMENT: { value: 'production' },
    BACKEND_CORS_ORIGINS: { sync: false },
    BACKEND_CORS_ALLOW_PRIVATE_NETWORK: { value: 'false' },
    PRIVATE_MEDIA_ENABLED: { value: 'false' },
    SUPABASE_URL: { value: `https://${preferences.supabase_project_ref}.supabase.co` },
    SUPABASE_SERVICE_ROLE_KEY: { sync: false },
    CLEANUP_JOB_TOKEN: { sync: false },
    BUDGET_SHUTDOWN_TOKEN: { sync: false },
    INTAKE_STOP_PROJECTED_MONTHLY_USD: { value: String(preferences.stop_new_uploads_at_projected_monthly_usd) },
    SAVED_VIDEO_STORAGE_TTL_HOURS: { value: '72' },
    VIDEO_BUCKET: { value: 'videos' },
    UPLOAD_RESERVATIONS_ENABLED: { value: 'false' },
    ANALYSIS_INTAKE_ENABLED: { value: 'false' },
    UPLOAD_STORAGE_PROVIDER: { value: 'supabase' },
    MAX_USER_IN_PROGRESS_VIDEOS: { value: '3' },
    ANALYSIS_PROFILE_MODE: { value: 'legacy' },
    ANALYSIS_TRACE_ENABLED: { value: 'false' },
  });
  assert.deepEqual(env.INTAKE_STOP_PROJECTED_MONTHLY_USD, { value: '45' });
  assert.ok(!('PESO_MVP_USER' in env));
});

test('production product API Blueprint excludes staging, Azure, TLS group, private media, and JWT secrets', () => {
  const [api] = blueprint.services;
  const serialized = JSON.stringify(api);
  const forbidden = [
    'PESO_STAGING_ACCESS_',
    'iseqgaewjpjcxrndibep',
    'AZURE_',
    'azurecontainerapps',
    'blob.core.windows.net',
    'PRIVATE_MEDIA_PUBLIC_ORIGIN',
    'PRIVATE_MEDIA_BROWSER_ORIGINS',
    'SUPABASE_JWT_SECRET',
    'peso-private-api-tls',
    'PESO_MVP_USER',
    'US_IP_BETA_ENABLED',
    'TRUSTED_PROXY_CIDRS',
    'main.usepeso.com',
    'peso-beta-',
    'create_private_api',
    'staging_origin',
  ];
  for (const token of forbidden) {
    assert.ok(!rawBlueprint.includes(token), `raw Blueprint must not contain ${token}`);
    assert.ok(!serialized.includes(token), `parsed service must not contain ${token}`);
  }
});

test('production product API Blueprint is validated by CI without provisioning and stays separate from pilot and worker', () => {
  const config = YAML.parse(workflow);
  const commands = config.jobs.validate.steps.flatMap(step => (step.run || '').split('\n'));
  assert.ok(config.on.pull_request.paths.includes(blueprintFile));
  assert.ok(commands.includes(`render blueprints validate ${blueprintFile} --workspace "$RENDER_WORKSPACE_ID"`));
  assert.doesNotMatch(workflow, /render deploys create|render blueprint sync/);

  const pilot = YAML.parse(fs.readFileSync(path.join(root, 'render-public-beta.yaml'), 'utf8'));
  const worker = YAML.parse(fs.readFileSync(path.join(root, 'render-public-beta-worker.yaml'), 'utf8'));
  assert.equal(pilot.services[0].type, 'pserv');
  assert.equal(pilot.services[0].name, 'peso-public-beta-api');
  assert.equal(worker.services[0].type, 'worker');
  assert.equal(worker.services[0].name, 'peso-public-beta-analysis-worker');
});
