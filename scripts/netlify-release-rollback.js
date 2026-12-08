const siteId = process.env.NETLIFY_SITE_ID || '';
const token = process.env.NETLIFY_AUTH_TOKEN || '';

if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(siteId)) {
  throw new Error('NETLIFY_SITE_ID must be a project UUID.');
}
if (!token) throw new Error('NETLIFY_AUTH_TOKEN is required.');

async function main() {
  const response = await fetch(`https://api.netlify.com/api/v1/sites/${siteId}`, {
    headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
    signal: AbortSignal.timeout(30000),
    redirect: 'error',
  });
  if (!response.ok) throw new Error(`Netlify API returned HTTP ${response.status} while reading rollback target.`);
  const site = await response.json();
  const target = site.published_deploy;
  if (site.id !== siteId || !/^[a-f0-9]{24}$/.test(target?.id || '')) {
    throw new Error('Netlify did not report a published deploy for the selected project.');
  }
  if (process.env.EXPECTED_NETLIFY_DEPLOY_ID && target.id !== process.env.EXPECTED_NETLIFY_DEPLOY_ID) {
    throw new Error('The new Netlify deploy is not the published deploy for this project.');
  }
  console.log(JSON.stringify({ site_id: siteId, deploy_id: target.id }));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
