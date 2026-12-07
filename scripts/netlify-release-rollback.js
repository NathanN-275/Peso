const siteId = process.env.NETLIFY_SITE_ID || '';
const token = process.env.NETLIFY_AUTH_TOKEN || '';

if (!/^[a-f0-9-]{36}$/i.test(siteId)) throw new Error('NETLIFY_SITE_ID must be a project UUID.');
if (!token) throw new Error('NETLIFY_AUTH_TOKEN is required.');

async function main() {
  const response = await fetch(`https://api.netlify.com/api/v1/sites/${siteId}/deploys`, {
    headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
    signal: AbortSignal.timeout(30000),
    redirect: 'error',
  });
  if (!response.ok) throw new Error(`Netlify API returned HTTP ${response.status} while reading rollback target.`);
  const deploys = await response.json();
  if (!Array.isArray(deploys)) throw new Error('Netlify did not return a deployment list.');
  const published = deploys.filter((deploy) => deploy?.id && deploy?.published_at
    && ['ready', 'current', 'old'].includes(deploy.state)
    && (deploy.context === 'production' || deploy.context == null))
    .sort((left, right) => Date.parse(right.published_at) - Date.parse(left.published_at));
  const target = published[0];
  if (!target) throw new Error(`Netlify project ${siteId} has no published production rollback deployment.`);
  console.log(JSON.stringify({ site_id: siteId, deploy_id: target.id, published_at: target.published_at }));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
