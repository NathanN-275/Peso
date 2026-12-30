const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const YAML = require('yaml');

const workflow = YAML.parse(readFileSync(path.join(__dirname, '../.github/workflows/project-pages.yml'), 'utf8'));
const job = workflow.jobs['build-and-deploy'];
const upload = job.steps.findIndex(step => step.uses?.startsWith('actions/upload-pages-artifact@'));
const wait = job.steps[upload + 1];

test('Pages uploads and deploys the same attempt-specific artifact', () => {
  assert.equal(workflow.permissions.actions, 'read');
  assert.match(job.env.PAGES_ARTIFACT, /github\.run_attempt/);
  assert.equal(job.steps[upload].with.name, '${{ env.PAGES_ARTIFACT }}');
  assert.equal(wait.env.UPLOAD_ID, '${{ steps.site.outputs.artifact_id }}');
  assert.equal(job.steps[upload].id, 'site');
  assert.equal(wait['continue-on-error'], undefined);
  assert.equal(job.steps[upload + 2].with.artifact_name, job.steps[upload].with.name);
});

// Execute the workflow shell with only built-ins and fake responses. No network or real delays.
function probe(output, id = '42') {
  const fixture = `
    sleep() { attempt=$((attempt + 1)); }
    gh() {
      [[ "$1" == api && "$2" == 'repos/owner/repo/actions/runs/77/artifacts?name=github-pages-77-2' ]] || return 2
      if [[ $attempt -ge 2 ]]; then printf '%s' "$RESPONSE"; fi
    }
  `;
  return spawnSync('/bin/bash', ['-e', '-c', fixture + wait.run], {
    timeout: 3000,
    env: { PATH: '', RESPONSE: output, UPLOAD_ID: id, GITHUB_REPOSITORY: 'owner/repo',
      GITHUB_RUN_ID: '77', PAGES_ARTIFACT: 'github-pages-77-2' },
  }).status;
}

test('Pages waits for delayed visibility and rejects absent, stale or ambiguous IDs', () => {
  assert.equal(probe('42'), 0);
  for (const response of ['', '41', '41\n42', '42\n42']) assert.equal(probe(response), 1);
  assert.equal(probe('', ''), 1);
});
