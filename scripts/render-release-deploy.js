const serviceId = process.env.RENDER_SERVICE_ID || '';
const sourceSha = process.env.RELEASE_SOURCE_SHA || '';
const apiKey = process.env.RENDER_API_KEY || '';
const mode = process.argv[2] || 'deploy';
const base = 'https://api.render.com/v1';

if (!/^srv-[a-z0-9]{20}$/.test(serviceId)) throw new Error('RENDER_SERVICE_ID is not a Render service ID.');
if (!/^[a-f0-9]{40}$/.test(sourceSha)) throw new Error('RELEASE_SOURCE_SHA must be a full Git SHA.');
if (!apiKey) throw new Error('RENDER_API_KEY is required.');

async function request(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: {
      Authorization: `Bearer ${apiKey}`,
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
    signal: AbortSignal.timeout(30000),
    redirect: 'error',
  });
  const body = await response.text();
  if (!response.ok) throw new Error(`Render API returned HTTP ${response.status} for ${url.replace(base, 'Render API')}.`);
  return body ? JSON.parse(body) : null;
}

async function deploy() {
  const result = await request(`${base}/services/${serviceId}/deploys`, {
    method: 'POST',
    body: JSON.stringify({ commitId: sourceSha }),
  });
  const deployId = result?.id || result?.deploy?.id;
  if (!/^dep-[a-z0-9]+$/.test(deployId || '')) throw new Error('Render did not return a valid deployment ID.');
  console.log(deployId);
}

async function waitForLive() {
  const deployId = process.env.RENDER_DEPLOY_ID || '';
  if (!/^dep-[a-z0-9]+$/.test(deployId)) throw new Error('RENDER_DEPLOY_ID is invalid.');
  const deadline = Date.now() + 45 * 60 * 1000;
  while (Date.now() < deadline) {
    const deploy = await request(`${base}/services/${serviceId}/deploys/${deployId}`);
    const status = deploy?.status || deploy?.deploy?.status;
    const deployedSha = deploy?.commit?.id || deploy?.deploy?.commit?.id || deploy?.commitId;
    if (status === 'live') {
      if (deployedSha !== sourceSha) throw new Error(`Render deployment ${deployId} is live at a different source revision.`);
      console.log(JSON.stringify({ service_id: serviceId, deploy_id: deployId, source_sha: deployedSha, status }));
      return;
    }
    if (['build_failed', 'pre_deploy_failed', 'update_failed', 'canceled', 'deactivated'].includes(status)) {
      throw new Error(`Render deployment ${deployId} ended with status ${status}.`);
    }
    await new Promise((resolve) => setTimeout(resolve, 15000));
  }
  throw new Error(`Render deployment ${process.env.RENDER_DEPLOY_ID} did not become live before timeout.`);
}

async function snapshot() {
  const result = await request(`${base}/services/${serviceId}/deploys?limit=20`);
  const rows = Array.isArray(result) ? result : result?.results || result?.deploys || [];
  const live = rows.map((row) => row?.deploy || row)
    .find((deployRecord) => deployRecord?.status === 'live' && deployRecord?.id);
  if (!live) throw new Error(`Render service ${serviceId} has no live rollback deployment.`);
  const deployedSha = live?.commit?.id || live?.commitId;
  if (!/^dep-[a-z0-9]+$/.test(live.id) || !/^[a-f0-9]{40}$/.test(deployedSha || '')) {
    throw new Error('Render did not report a valid source revision and deployment ID for rollback.');
  }
  console.log(JSON.stringify({ service_id: serviceId, deploy_id: live.id, source_sha: deployedSha }));
}

(mode === 'deploy' ? deploy() : mode === 'wait' ? waitForLive()
  : mode === 'snapshot' ? snapshot() : Promise.reject(new Error('Use deploy, wait, or snapshot.')))
  .catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
