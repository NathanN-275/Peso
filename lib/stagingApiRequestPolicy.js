const STAGING_WEB_ORIGIN = 'https://staging.usepeso.com';
const STAGING_API_ORIGIN = 'https://api-staging.usepeso.com';

function isStagingBrowserApiRequest(platform, pageOrigin, backendUrl, requestUrl) {
  if (platform !== 'web' || pageOrigin !== STAGING_WEB_ORIGIN || backendUrl !== STAGING_API_ORIGIN) {
    return false;
  }
  try {
    const target = new URL(requestUrl);
    return target.origin === STAGING_API_ORIGIN && !target.username && !target.password;
  } catch {
    return false;
  }
}

module.exports = { isStagingBrowserApiRequest };
