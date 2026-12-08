const { createHash } = require('node:crypto');
const { readFileSync, writeFileSync } = require('node:fs');
const { execFileSync } = require('node:child_process');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const output = process.argv[2] || 'release-evidence/candidate.json';
const sha = process.env.RELEASE_SOURCE_SHA || '';

function sha256(file) {
  return createHash('sha256').update(readFileSync(path.join(root, file))).digest('hex');
}

function git(...args) {
  return execFileSync('git', args, { cwd: root, encoding: 'utf8' }).trim();
}

if (!/^[a-f0-9]{40}$/.test(sha)) throw new Error('RELEASE_SOURCE_SHA must be a full lowercase Git SHA.');
if (git('rev-parse', 'HEAD') !== sha) throw new Error('Candidate record checkout does not match RELEASE_SOURCE_SHA.');
git('merge-base', '--is-ancestor', sha, 'origin/main');

const stagingWeb = JSON.parse(readFileSync(path.join(root, 'config/staging-web-release-binding.json'), 'utf8'));
const productionWeb = JSON.parse(readFileSync(path.join(root, 'config/combined-web-release-binding.json'), 'utf8'));
const migrations = JSON.parse(readFileSync(path.join(root, 'config/web-mvp-migrations.json'), 'utf8'));
const migrationFiles = execFileSync('git', ['ls-tree', '-r', '--name-only', sha, 'supabase/migrations'], {
  cwd: root,
  encoding: 'utf8',
}).trim().split('\n').filter((file) => file.endsWith('.sql')).sort();
const modelConfig = readFileSync(path.join(root, 'backend/app/services/config.py'), 'utf8');
const defaultModelVersion = modelConfig.match(/^DEFAULT_MODEL_VERSION\s*=\s*["']([^"']+)["']/m)?.[1];
const modelVersion = process.env.RELEASE_ANALYSIS_MODEL_VERSION || defaultModelVersion;
if (!modelVersion) throw new Error('Could not identify the default analysis model version.');

const record = {
  schema_version: 1,
  source_sha: sha,
  source_ref: 'refs/heads/main',
  created_at_utc: new Date().toISOString(),
  lockfiles: {
    root: sha256('package-lock.json'),
    web: sha256('web/package-lock.json'),
    dashboard: sha256('dashboard/package-lock.json'),
  },
  migrations: migrationFiles.map((file) => ({ file, sha256: sha256(file) })),
  migration_catalog: {
    evidence_base_commit: migrations.evidenceBaseCommit,
    manifest_sha256: sha256('config/web-mvp-migrations.json'),
  },
  analysis_model_version: modelVersion,
  backend_build: {
    dockerfile: 'Dockerfile.mvp',
    dockerfile_sha256: sha256('Dockerfile.mvp'),
    docker_image_id: process.env.RELEASE_BACKEND_IMAGE_ID || null,
    deployment_binding: 'source-sha',
  },
  targets: {
    staging: {
      readiness: stagingWeb.status === 'private-config-verified' ? 'verified' : 'pending',
      site_id: stagingWeb.site_id,
      site_origin: stagingWeb.site_origin,
      api_service_id: stagingWeb.api_service_id,
      worker_service_id: stagingWeb.worker_service_id,
      supabase_url: stagingWeb.supabase_url,
    },
    production: {
      readiness: productionWeb.status === 'private-candidate-verified' ? 'verified' : 'pending',
      site_id: productionWeb.site_id,
      site_origin: productionWeb.site_origin,
      api_service_id: productionWeb.api_service_id,
      worker_service_id: productionWeb.worker_service_id,
      supabase_url: 'https://jfgiydtrskpqxyorvvbc.supabase.co',
    },
  },
};

const destination = path.resolve(root, output);
writeFileSync(destination, `${JSON.stringify(record, null, 2)}\n`, { flag: 'w', mode: 0o600 });
console.log(`Wrote release candidate evidence for ${sha} to ${path.relative(root, destination)}.`);
