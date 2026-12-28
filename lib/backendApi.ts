import type {
  AnalysisResponse,
  AnalysisActivityResponse,
  SaveState,
  SavedLiftExportJob,
  SavedVideo,
  VideoAnalysisStatus,
  VideoStatusResponse,
  SavedVideoOverview,
  SavedVideosPage,
  QualityPreflightResult,
} from '../src/types/videoAnalysis';
import { Platform } from 'react-native';
import { getPrivateMediaEpoch, getActivePrivateMediaSessionKey, registerPrivateMediaRelease } from './privateMediaLifecycle';
import { getPrivateMediaSessionKey } from './privateMediaLogout';
import {
  getBackendApiUrl,
  getBackendConnectionDiagnostics,
  resolveBackendApiConfig,
} from './backendConfig';
import {
  buildAnalyzedVideoExportPayload,
  buildRegisterUploadedVideoPayload,
} from './videoRequestPayloadPolicy';
import { getBackendErrorMessage } from './backendErrorPolicy';
import { isStagingBrowserApiRequest } from './stagingApiRequestPolicy';

let loggedBackendConfig = false;
const PLAYBACK_URL_CACHE_TTL_MS = 2 * 60 * 1000;
const DEFAULT_BACKEND_REQUEST_TIMEOUT_MS = __DEV__ ? 10_000 : 30_000;
const HEALTH_CHECK_TIMEOUT_MS = __DEV__ ? 3_000 : 8_000;
const EXPORT_REQUEST_TIMEOUT_MS = 5 * 60 * 1000;
const QUALITY_PREFLIGHT_TIMEOUT_MS = 90 * 1000;
const playbackUrlCache = new Map<string, { url: string; expiresAt: number }>();
registerPrivateMediaRelease(() => { playbackUrlCache.clear(); });

type BackendRequestInit = RequestInit & {
  timeoutMs?: number;
  allowLoopbackRetry?: boolean;
};

export class BackendHttpError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = 'BackendHttpError';
  }
}

class BackendRequestTimeoutError extends Error {
  constructor(timeoutMs: number) {
    super(`Request timed out after ${Math.round(timeoutMs / 1000)}s.`);
    this.name = 'BackendRequestTimeoutError';
  }
}

function ensureBackendApiUrl() {
  // Fail fast when the backend URL is missing.
  const backend = resolveBackendApiConfig();

  if (!backend.url) {
    throw new Error(backend.error ?? (
      'Missing video analysis backend URL. Set EXPO_PUBLIC_BACKEND_URL before building or running the production app.'
    ));
  }

  return backend;
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number,
  externalSignal?: AbortSignal
) {
  const controller = new AbortController();
  let didTimeout = false;
  let timeoutId: ReturnType<typeof setTimeout> | null = null;

  const handleExternalAbort = () => {
    controller.abort();
  };

  if (externalSignal?.aborted) {
    controller.abort();
  } else {
    externalSignal?.addEventListener('abort', handleExternalAbort, { once: true });
  }

  if (timeoutMs > 0) {
    timeoutId = setTimeout(() => {
      didTimeout = true;
      controller.abort();
    }, timeoutMs);
  }

  try {
    return await fetch(url, {
      ...init,
      signal: controller.signal,
    });
  } catch (error) {
    if (didTimeout) {
      throw new BackendRequestTimeoutError(timeoutMs);
    }

    throw error;
  } finally {
    if (timeoutId) {
      clearTimeout(timeoutId);
    }

    externalSignal?.removeEventListener('abort', handleExternalAbort);
  }
}

function summarizeError(error: unknown, fallbackMessage: string) {
  return error instanceof Error ? error.message : fallbackMessage;
}

function getFirstMessageLine(message: string) {
  return message.split('\n').find((line) => line.trim().length > 0)?.trim() || message;
}

function getWebLoopbackFallbackUrl(requestUrl: string) {
  // Local web dev sometimes needs 127.0.0.1 instead of localhost.
  if (!__DEV__ || Platform.OS !== 'web' || !requestUrl.startsWith('http://localhost:')) {
    return null;
  }

  return requestUrl.replace('http://localhost:', 'http://127.0.0.1:');
}

function getHostname(value: string) {
  try {
    return new URL(value).hostname;
  } catch {
    return null;
  }
}

function isLoopbackUrl(value: string) {
  const hostname = getHostname(value);
  return hostname === 'localhost' || hostname === '127.0.0.1';
}

function buildBackendUnreachableMessage({
  backend,
  diagnostics,
  fallbackUrl,
  message,
  method,
  requestUrl,
}: {
  backend: ReturnType<typeof resolveBackendApiConfig>;
  diagnostics: ReturnType<typeof getBackendConnectionDiagnostics>;
  fallbackUrl: string | null;
  message: string;
  method: string;
  requestUrl: string;
}) {
  const hints = [
    `No response came back from ${backend.url}. FastAPI may not be running or may still be starting.`,
  ];

  if (__DEV__) {
    if (
      Platform.OS !== 'web'
      && diagnostics.target === 'physical-device'
      && diagnostics.explicitUrlIsLoopback
    ) {
      hints.push(
        'Loopback backend URLs point at the phone in physical-device mode. Use your Mac LAN IP, for example http://10.0.0.221:8000.'
      );
    }

    if (Platform.OS === 'web' && backend.source === 'web same-origin proxy') {
      hints.push(
        'The Expo web proxy could not reach FastAPI. Start both services with npm run web or npm start.'
      );
    } else if (Platform.OS === 'web' && isLoopbackUrl(backend.url)) {
      hints.push('For Expo web, start the backend with npm start or run FastAPI on 127.0.0.1:8000.');
    }

    if (diagnostics.explicitUrl && diagnostics.explicitUrl !== diagnostics.url) {
      hints.push(
        `The configured backend URL (${diagnostics.explicitUrl}) was resolved to ${diagnostics.url} for this platform.`
      );
    }

    if (backend.source === 'env override') {
      hints.push(
        'If this URL differs from your current .env, restart Expo with npm start so EXPO_PUBLIC_BACKEND_URL is rebuilt.'
      );
    }

    hints.push(
      'If /health works in a browser but the app still fails, check CORS, device network, and firewall access.'
    );
  }

  return [
    'Backend unreachable.',
    `Current backend URL: ${backend.url}`,
    `Backend URL source: ${backend.source}`,
    `Request: ${method} ${requestUrl}`,
    ...(fallbackUrl ? [`Fallback also failed: ${method} ${fallbackUrl}`] : []),
    ...hints.map((hint) => `Hint: ${hint}`),
    `Original error: ${message}`,
  ].join('\n');
}

async function requestJson<T>(path: string, accessToken?: string, init: BackendRequestInit = {}): Promise<T> {
  // Every backend call flows through this helper.
  const mediaEpoch = getPrivateMediaEpoch();
  if (accessToken && process.env.EXPO_PUBLIC_PRIVATE_MEDIA_ENABLED === 'true') {
    const issuer = `${(process.env.EXPO_PUBLIC_SUPABASE_URL ?? '').replace(/\/$/, '')}/auth/v1`;
    const key = getPrivateMediaSessionKey(accessToken, issuer);
    if (!key || key !== getActivePrivateMediaSessionKey()) throw new Error('Your sign-in session changed. Please try again.');
  }
  const backend = ensureBackendApiUrl();
  const requestUrl = `${backend.url}${path}`;
  const {
    timeoutMs = DEFAULT_BACKEND_REQUEST_TIMEOUT_MS,
    allowLoopbackRetry = true,
    signal,
    headers: initHeaders,
    ...fetchInit
  } = init;
  const externalSignal = signal ?? undefined;
  const method = fetchInit.method ?? 'GET';
  const hasBody = typeof fetchInit.body !== 'undefined';
  let response: Response;

  if (__DEV__ && !loggedBackendConfig) {
    // Log backend config once so connection issues are easier to trace.
    loggedBackendConfig = true;
    console.info('[BackendAPI] backend config', getBackendConnectionDiagnostics());
  }

  if (__DEV__) {
    console.info('[BackendAPI] request', {
      method,
      url: requestUrl,
      backendUrl: backend.url,
      backendUrlSource: backend.source,
    });
  }

  try {
    const headers: HeadersInit = {
      ...(hasBody ? { 'Content-Type': 'application/json' } : {}),
      ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      ...(initHeaders ?? {}),
    };
    const stagingAccess = isStagingBrowserApiRequest(
      Platform.OS, typeof window === 'undefined' ? undefined : window.location.origin, backend.url, requestUrl
    );
    const requestOptions: RequestInit = {
      ...fetchInit,
      headers,
      ...(stagingAccess ? { credentials: 'include', redirect: 'error' } : {}),
    };

    try {
      // Try the configured backend URL first.
      response = await fetchWithTimeout(requestUrl, requestOptions, timeoutMs, externalSignal);
    } catch (error) {
      if (externalSignal?.aborted || (error instanceof Error && error.name === 'AbortError')) {
        throw error;
      }
      const fallbackUrl = allowLoopbackRetry ? getWebLoopbackFallbackUrl(requestUrl) : null;

      if (!fallbackUrl) {
        throw error;
      }

      if (__DEV__) {
        console.warn('[BackendAPI] localhost request failed, retrying 127.0.0.1', {
          originalUrl: requestUrl,
          fallbackUrl,
          error,
        });
      }

      response = await fetchWithTimeout(fallbackUrl, requestOptions, timeoutMs, externalSignal);
    }
  } catch (error) {
    if (externalSignal?.aborted || (error instanceof Error && error.name === 'AbortError')) {
      throw error;
    }
    // Expand network failures with the exact URL and environment details.
    const message = summarizeError(error, 'Unknown network error.');
    const fallbackUrl = allowLoopbackRetry ? getWebLoopbackFallbackUrl(requestUrl) : null;
    const diagnostics = getBackendConnectionDiagnostics();

    console.error('[BackendAPI] fetch failed', {
      method,
      url: requestUrl,
      fallbackUrl,
      error,
      backend: diagnostics,
    });

    throw new Error(buildBackendUnreachableMessage({
      backend,
      diagnostics,
      fallbackUrl,
      message,
      method,
      requestUrl,
    }));
  }

  if (!response.ok) {
    const errorText = await response.text();
    throw new BackendHttpError(getBackendErrorMessage(errorText, response.status), response.status);
  }

  const value = (await response.json()) as T;
  if (accessToken && mediaEpoch !== getPrivateMediaEpoch()) throw new Error('Your sign-in session changed. Please try again.');
  return value;
}

// Profile responses stay unknown until the profile boundary validates the complete record.
export function fetchOwnProfileMetadata(accessToken: string): Promise<unknown> {
  return requestJson('/profile', accessToken);
}

export function updateOwnProfileMetadata(
  accessToken: string,
  details: { profile_revision: string | null; username: string | null; display_name: string | null }
): Promise<unknown> {
  return requestJson('/profile', accessToken, {
    method: 'PUT', body: JSON.stringify(details), allowLoopbackRetry: false,
  });
}

export function uploadOwnProfileAvatar(
  accessToken: string,
  revision: string | null,
  body: Blob,
  contentType: string
): Promise<unknown> {
  return requestJson('/profile/avatar', accessToken, {
    method: 'POST',
    headers: { 'Content-Type': contentType, 'X-Peso-Profile-Revision': revision ?? 'absent' },
    body,
    // A transport failure can follow a successful write. Never dispatch these bytes again implicitly.
    allowLoopbackRetry: false,
  });
}

export function publishOwnProfileAvatar(
  accessToken: string,
  attemptId: string,
  details: { username: string | null; display_name: string | null }
): Promise<unknown> {
  return requestJson(`/profile/avatar/${attemptId}/publish`, accessToken, {
    method: 'POST', body: JSON.stringify(details), allowLoopbackRetry: false,
  });
}

export { getBackendApiUrl, getBackendConnectionDiagnostics };

export type { SaveState, SavedVideo };

export type StorageUsageResponse = {
  storage_limit_bytes: number;
  database_limit_bytes: number;
  monthly_egress_limit_bytes: number;
  current_storage_bytes: number;
  upload_size_bytes: number;
  playback_allowance_bytes: number;
  thumbnail_allowance_bytes: number;
  projected_peak_bytes: number;
  warning_threshold_bytes: number;
  block_threshold_bytes: number;
  status: 'ok' | 'warning' | 'blocked';
  blocked: boolean;
  message: string;
};

export type VideoCapabilitiesResponse = {
  pin_assisted_tracking: boolean;
  tracking_setup_versions: number[];
  side_squat_quality_preflight?: boolean;
  quality_preflight_versions?: string[];
  reason: string | null;
};

export type AnalyzedVideoExportOptions = {
  pose: boolean;
  barbell: boolean;
};

export type RegisterUploadedVideoRequest = {
  storage_path: string;
  source_type: 'camera' | 'camera_roll';
  exercise_type: string;
  view_type: string;
  duration_ms: number | null;
  tracking_setup?: unknown;
};

export async function testBackendConnection(signal?: AbortSignal, timeoutMs = HEALTH_CHECK_TIMEOUT_MS) {
  // Health checks confirm the backend is reachable before upload starts.
  return requestJson<{ status: string }>('/health', undefined, { signal, timeoutMs });
}

export async function describeBackendRequestFailure(error: unknown, fallbackMessage: string) {
  const requestMessage = summarizeError(error, fallbackMessage);
  const diagnostics = getBackendConnectionDiagnostics();

  try {
    await testBackendConnection(undefined, HEALTH_CHECK_TIMEOUT_MS);

    return [
      requestMessage,
      `Health check succeeded at ${diagnostics.url}/health, so the backend is running but this request failed.`,
    ].join('\n');
  } catch (healthError) {
    const healthMessage = getFirstMessageLine(
      summarizeError(healthError, 'Backend health check failed.')
    );

    return [
      requestMessage,
      `Health check failed for ${diagnostics.url}/health: ${healthMessage}`,
    ].join('\n');
  }
}

type MediaRevocationScope = 'global' | 'local';
export type PrivateMediaRevocationPage<Scope extends MediaRevocationScope = MediaRevocationScope> = {
  scope: Scope; owner_id: string; session_id: string;
  completed_at: string; replayed: boolean; next_cursor: string | null;
  cookie_cleanup_complete: boolean;
  cookie_inventory_version?: 2;
};
export type PrivateMediaRevocationProgress<Scope extends MediaRevocationScope = MediaRevocationScope> = {
  progress?: PrivateMediaRevocationPage<Scope> | null;
  globalIntent?: { owner_id: string; session_id: string; backend: string; mode: 'global'; version: 2; inventory_version: 1 | 2 };
  onProgress?: (page: PrivateMediaRevocationPage<Scope>) => Promise<void>;
};

const MEDIA_TRANSITION_FAILURE = 'Unable to confirm the previous media session ended. Check your connection and retry.';
const COOKIE_UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const COOKIE_NIL = '00000000-0000-0000-0000-000000000000';
const COOKIE_CURSOR = new RegExp(`^(archive|avatar|video):(${COOKIE_UUID})$`);
const COOKIE_CURSOR_V2 = new RegExp(`^(archive|avatar|video):(${COOKIE_UUID}):(${COOKIE_UUID})$`);

function validateRevocationPage<Scope extends MediaRevocationScope>(value: unknown, scope: Scope, identity: string, version?: 1 | 2): PrivateMediaRevocationPage<Scope> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(MEDIA_TRANSITION_FAILURE);
  const page = value as PrivateMediaRevocationPage<Scope>;
  const actualVersion = Object.hasOwn(page, 'cookie_inventory_version') ? 2 : 1;
  const names = ['scope', 'owner_id', 'session_id', 'completed_at', 'replayed', 'next_cursor', 'cookie_cleanup_complete',
    ...(actualVersion === 2 ? ['cookie_inventory_version'] : [])];
  const match = typeof page.next_cursor === 'string' ? (actualVersion === 2 ? COOKIE_CURSOR_V2 : COOKIE_CURSOR).exec(page.next_cursor) : null;
  if ((version !== undefined && actualVersion !== version) || (actualVersion === 2 && page.cookie_inventory_version !== 2)
      || Object.keys(page).length !== names.length || names.some((name) => !Object.hasOwn(page, name))
      || page.scope !== scope || `${page.owner_id}:${page.session_id}` !== identity
      || typeof page.replayed !== 'boolean' || typeof page.completed_at !== 'string' || page.completed_at.length > 64
      || !/^\d{4}-\d\d-\d\dT.*(?:Z|[+-]\d\d:\d\d)$/.test(page.completed_at)
      || !Number.isFinite(Date.parse(page.completed_at)) || typeof page.cookie_cleanup_complete !== 'boolean'
      || (page.next_cursor !== null && (!match || match[2] === COOKIE_NIL))
      || page.cookie_cleanup_complete !== (page.next_cursor === null)) throw new Error(MEDIA_TRANSITION_FAILURE);
  return page;
}

async function revokePrivateMediaSessionPages<Scope extends MediaRevocationScope>(
  accessToken: string, expectedBackendUrl: string, scope: Scope, options: PrivateMediaRevocationProgress<Scope> = {}
): Promise<PrivateMediaRevocationPage<Scope>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const controller = new AbortController();
  try {
    const backend = new URL(expectedBackendUrl);
    const actual = () => new URL(getBackendApiUrl()).href.replace(/\/$/, '');
    if (backend.protocol !== 'https:' || backend.username || backend.password || backend.search || backend.hash
        || backend.href.replace(/\/$/, '') !== expectedBackendUrl || actual() !== expectedBackendUrl) throw new Error(MEDIA_TRANSITION_FAILURE);
    const issuer = `${(process.env.EXPO_PUBLIC_SUPABASE_URL ?? '').replace(/\/$/, '')}/auth/v1`;
    const identity = getPrivateMediaSessionKey(accessToken, issuer);
    if (!identity) throw new Error(MEDIA_TRANSITION_FAILURE);
    let previous = options.progress == null ? null : validateRevocationPage(options.progress, scope, identity);
    const browser = Platform.OS === 'web';
    const targetVersion = browser ? 2 : 1;
    if (!browser && previous?.cookie_inventory_version !== undefined) throw new Error(MEDIA_TRANSITION_FAILURE);
    let inventoryVersion: 1 | 2 = previous && previous.cookie_inventory_version === undefined ? 1 : targetVersion;
    const stableCompletedAt = previous?.completed_at;
    const hasBoundGlobalProgress = previous !== null;
    const requireGlobalIntent = () => {
      if (scope !== 'global' || process.env.EXPO_PUBLIC_PRIVATE_MEDIA_ENABLED !== 'true') return;
      const active = getActivePrivateMediaSessionKey();
      // A blocked transition may resume only a validated, durably retained global cookie page.
      const intent = options.globalIntent;
      const pendingIntent = intent && Object.keys(intent).sort().join(',') === 'backend,inventory_version,mode,owner_id,session_id,version'
        && intent.version === 2 && intent.mode === 'global' && intent.inventory_version === targetVersion && intent.backend === expectedBackendUrl
        && `${intent.owner_id}:${intent.session_id}` === identity;
      if (active !== identity && !(active === null && (previous !== null || hasBoundGlobalProgress || pendingIntent))) throw new Error(MEDIA_TRANSITION_FAILURE);
    };
    requireGlobalIntent();
    if (previous?.cookie_cleanup_complete && inventoryVersion === targetVersion) return previous;
    if (previous?.cookie_cleanup_complete) { inventoryVersion = targetVersion; previous = null; }
    const operationPath = scope === 'global' ? '/logout' : '/session-replacement';
    const deadline = new Promise<never>((_, reject) => {
      timer = setTimeout(() => { controller.abort(); reject(new Error(MEDIA_TRANSITION_FAILURE)); }, 60_000);
    });
    for (let pageNumber = 0; pageNumber < 256; pageNumber += 1) {
      if (controller.signal.aborted || actual() !== expectedBackendUrl) throw new Error(MEDIA_TRANSITION_FAILURE);
      requireGlobalIntent();
      const cursor = previous?.next_cursor ?? null;
      const path = '/private-media' + (inventoryVersion === 2 ? '/v2' : '') + operationPath;
      const readResponse = async () => {
        const response = await fetch(`${expectedBackendUrl}${path}`, {
          method: 'POST', credentials: Platform.OS === 'web' ? 'include' : 'omit',
          redirect: 'error', cache: 'no-store', keepalive: false, signal: controller.signal,
          headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
          body: JSON.stringify({ transport: Platform.OS === 'web' ? 'browser' : 'native', ...(cursor ? { cursor } : {}) }),
        });
        if (!response.ok) throw new Error(MEDIA_TRANSITION_FAILURE);
        const raw = await response.text();
        if (raw.length > 8192) throw new Error(MEDIA_TRANSITION_FAILURE);
        return raw;
      };
      const raw = await Promise.race([readResponse(), deadline]);
      const page = validateRevocationPage(JSON.parse(raw), scope, identity, inventoryVersion);
      if ((stableCompletedAt && page.completed_at !== stableCompletedAt) || (previous && page.completed_at !== previous.completed_at)) throw new Error(MEDIA_TRANSITION_FAILURE);
      if (page.next_cursor && cursor && page.next_cursor <= cursor) throw new Error(MEDIA_TRANSITION_FAILURE);
      if (Platform.OS !== 'web' && !page.cookie_cleanup_complete) throw new Error(MEDIA_TRANSITION_FAILURE);
      if (page.cookie_cleanup_complete) {
        // Retain even the final global page if persisting its compact receipt fails afterward.
        if (scope === 'global' && options.onProgress) {
          await options.onProgress(page);
          previous = page;
        }
        requireGlobalIntent();
        if (actual() !== expectedBackendUrl) throw new Error(MEDIA_TRANSITION_FAILURE);
        if (inventoryVersion !== targetVersion) {
          if (!options.onProgress) throw new Error(MEDIA_TRANSITION_FAILURE);
          if (scope !== 'global') await options.onProgress(page);
          inventoryVersion = targetVersion; previous = null; continue;
        }
        return page;
      }
      // Persist each confirmed page before requesting another; retries resume without guessing.
      if (!options.onProgress) throw new Error(MEDIA_TRANSITION_FAILURE);
      await options.onProgress(page);
      previous = page;
    }
    throw new Error(MEDIA_TRANSITION_FAILURE);

  } catch {
    throw new Error(MEDIA_TRANSITION_FAILURE);
  } finally {
    if (timer) clearTimeout(timer);
    controller.abort();
  }
}

export async function revokeGlobalPrivateMediaSession(
  accessToken: string, expectedBackendUrl: string, options: PrivateMediaRevocationProgress<'global'> = {}
) {
  const receipt = await revokePrivateMediaSessionPages(accessToken, expectedBackendUrl, 'global', options);
  return { scope: 'global' as const, completed_at: receipt.completed_at, replayed: receipt.replayed,
    ...(receipt.cookie_inventory_version === 2 ? { cookie_inventory_version: 2 as const } : {}) };
}

export async function revokeReplacementPrivateMediaSession(
  accessToken: string, expectedBackendUrl: string, options: PrivateMediaRevocationProgress<'local'> = {}
) {
  return revokePrivateMediaSessionPages(accessToken, expectedBackendUrl, 'local', options);
}

// This fixed decision seam authorizes no media and never adopts the candidate token itself.
export async function verifyIncomingPrivateMediaSession(accessToken: string, expectedBackendUrl: string) {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    const backend = new URL(expectedBackendUrl);
    const currentBackend = () => new URL(getBackendApiUrl()).href.replace(/\/$/, '');
    if (backend.protocol !== 'https:' || backend.username || backend.password || backend.search || backend.hash
        || backend.href.replace(/\/$/, '') !== expectedBackendUrl || currentBackend() !== expectedBackendUrl) throw new Error(MEDIA_TRANSITION_FAILURE);
    const issuer = `${(process.env.EXPO_PUBLIC_SUPABASE_URL ?? '').replace(/\/$/, '')}/auth/v1`;
    const identity = getPrivateMediaSessionKey(accessToken, issuer);
    if (!identity) throw new Error(MEDIA_TRANSITION_FAILURE);
    const request = (async () => {
      const response = await fetch(`${expectedBackendUrl}/private-media/session-acceptance`, {
        method: 'POST', credentials: Platform.OS === 'web' ? 'include' : 'omit',
        redirect: 'error', cache: 'no-store', signal: controller.signal,
        headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ transport: Platform.OS === 'web' ? 'browser' : 'native' }),
      });
      if (!response.ok) throw new Error(MEDIA_TRANSITION_FAILURE);
      const raw = await response.text();
      if (raw.length > 8192 || currentBackend() !== expectedBackendUrl) throw new Error(MEDIA_TRANSITION_FAILURE);
      const value = JSON.parse(raw) as { owner_id: string; session_id: string; accepted: true };
      if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length !== 3
          || !['owner_id', 'session_id', 'accepted'].every((name) => Object.hasOwn(value, name))
          || value.accepted !== true || `${value.owner_id}:${value.session_id}` !== identity) throw new Error(MEDIA_TRANSITION_FAILURE);
      return value;
    })();
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => { controller.abort(); reject(new Error(MEDIA_TRANSITION_FAILURE)); }, 30_000);
    });
    return await Promise.race([request, timeout]);
  } catch { throw new Error(MEDIA_TRANSITION_FAILURE); }
  finally { if (timer) clearTimeout(timer); controller.abort(); }
}

export async function fetchStorageUsage(uploadSizeBytes: number, accessToken: string) {
  const normalizedSize = Math.max(0, Math.floor(uploadSizeBytes));
  return requestJson<StorageUsageResponse>(
    `/videos/storage-usage?upload_size_bytes=${normalizedSize}`,
    accessToken
  );
}

export async function fetchVideoCapabilities(accessToken: string) {
  return requestJson<VideoCapabilitiesResponse>('/videos/capabilities', accessToken);
}

export async function registerUploadedVideo(payload: RegisterUploadedVideoRequest, accessToken: string) {
  const requestPayload = buildRegisterUploadedVideoPayload(payload);

  return requestJson<{
    video_id: string;
    status: 'uploaded';
    storage_path: string;
    uploaded_size_bytes: number;
  }>('/videos', accessToken, {
    method: 'POST',
    body: JSON.stringify(requestPayload),
  });
}

export type CreateUploadReservationRequest = Omit<RegisterUploadedVideoRequest, 'storage_path'> & {
  file_name: string;
  content_type: string;
  size_bytes: number;
};

export async function createUploadReservation(payload: CreateUploadReservationRequest, accessToken: string) {
  return requestJson<{
    reservation_id: string;
    state: 'issued';
    blob_path: string;
    upload_url: string;
    upload_method: 'PUT';
    upload_body_format: 'raw';
    upload_authentication: 'none' | 'bearer';
    upload_headers: Record<string, string>;
    expires_at: string;
  }>('/upload-reservations', accessToken, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function completeUploadReservation(reservationId: string, accessToken: string) {
  return requestJson<{
    reservation_id: string;
    state: 'verified' | 'consumed';
    video_id: string;
    status: 'uploaded';
    storage_path: string;
    uploaded_size_bytes: number;
    media_metadata: Record<string, unknown>;
  }>(`/upload-reservations/${reservationId}/complete`, accessToken, {
    method: 'POST',
    timeoutMs: 180_000,
  });
}

export async function cancelUploadReservation(reservationId: string, accessToken: string) {
  return requestJson<{ cancelled: boolean }>(`/upload-reservations/${reservationId}`, accessToken, {
    method: 'DELETE',
  });
}

export async function markVideoUploadFailed(videoId: string, accessToken: string) {
  return requestJson<{ video_id: string; status: 'failed' }>(
    `/videos/${videoId}/upload-failed`,
    accessToken,
    {
      method: 'POST',
    }
  );
}

export async function triggerVideoAnalysis(videoId: string, accessToken: string, signal?: AbortSignal) {
  // Queue analysis for an uploaded video.
  const analyzePath = `/analyze/${videoId}`;

  return requestJson<{
    video_id: string;
    job_id: string | null;
    status: VideoAnalysisStatus;
    stage: AnalysisActivityResponse['items'][number]['stage'];
  }>(
    analyzePath,
    accessToken,
    {
      method: 'POST',
      signal,
    }
  );
}

export async function getAnalysisActivity(accessToken: string, signal?: AbortSignal) {
  return requestJson<AnalysisActivityResponse>('/videos/analysis-activity', accessToken, { signal });
}

export async function runVideoQualityPreflight(
  videoId: string,
  accessToken: string,
  signal?: AbortSignal
) {
  return requestJson<QualityPreflightResult>(
    `/videos/${videoId}/quality-preflight`,
    accessToken,
    {
      method: 'POST',
      signal,
      timeoutMs: QUALITY_PREFLIGHT_TIMEOUT_MS,
    }
  );
}

export async function fetchVideoStatus(videoId: string, accessToken: string, signal?: AbortSignal) {
  // Poll the backend for the current analysis status.
  return requestJson<VideoStatusResponse>(`/videos/${videoId}/status`, accessToken, { signal });
}

export async function fetchAnalysisResult(videoId: string, accessToken: string, signal?: AbortSignal) {
  // Fetch the completed analysis payload once processing finishes.
  const startedAt = Date.now();
  try {
    const response = await requestJson<AnalysisResponse>(`/analysis/${videoId}`, accessToken, { signal });
    const durationMs = Date.now() - startedAt;
    console.info('[analysis-metric] result_download_ms', { videoId, durationMs });
    return response;
  } catch (error) {
    console.warn('[analysis-metric] result_download_failed', {
      videoId,
      durationMs: Date.now() - startedAt,
      error: error instanceof Error ? error.message : String(error),
    });
    throw error;
  }
}

export async function getSavedVideos(accessToken: string, signal?: AbortSignal) {
  // Saved video lists include thumbnail URLs only; playback URLs are fetched on demand.
  return requestJson<SavedVideo[]>('/videos/saved', accessToken, { signal });
}

export async function getSavedVideosPage(
  accessToken: string,
  options: {
    exerciseType?: string | null;
    limit?: number;
    cursor?: string | null;
  } = {},
  signal?: AbortSignal
) {
  const params = new URLSearchParams();
  const normalizedLimit = Math.max(1, Math.min(50, Math.floor(options.limit ?? 20)));

  params.set('limit', `${normalizedLimit}`);

  if (options.exerciseType) {
    params.set('exercise_type', options.exerciseType);
  }

  if (options.cursor) {
    params.set('cursor', options.cursor);
  }

  return requestJson<SavedVideosPage>(`/videos/saved-page?${params.toString()}`, accessToken, { signal });
}

export async function getSavedVideoOverview(accessToken: string, signal?: AbortSignal) {
  return requestJson<SavedVideoOverview>('/videos/saved-overview', accessToken, { signal });
}

export async function getVideoPlaybackUrl(videoId: string, accessToken: string, signal?: AbortSignal) {
  if (process.env.EXPO_PUBLIC_PRIVATE_MEDIA_ENABLED === 'true') throw new Error('Use a private media session for video playback.');
  const mediaEpoch = getPrivateMediaEpoch();
  const cacheKey = `${accessToken}:${videoId}`;
  const cached = playbackUrlCache.get(cacheKey);

  if (cached && cached.expiresAt > Date.now()) {
    return {
      video_id: videoId,
      video_url: cached.url,
      expires_in: Math.floor((cached.expiresAt - Date.now()) / 1000),
    };
  }

  const response = await requestJson<{
    video_id: string;
    video_url: string;
    expires_in: number;
  }>(`/videos/${videoId}/playback-url`, accessToken, { signal });

  if (mediaEpoch !== getPrivateMediaEpoch()) throw new Error('Your sign-in session changed. Please try again.');
  playbackUrlCache.set(cacheKey, {
    url: response.video_url,
    expiresAt: Date.now() + PLAYBACK_URL_CACHE_TTL_MS,
  });

  return response;
}

export type SaveVideoMetadata = {
  performed_reps: number | null;
  load_value: number | null;
  load_unit: 'lb' | 'kg' | null;
  user_notes?: string | null;
};

export async function saveAnalyzedVideo(
  videoId: string,
  details: SaveVideoMetadata,
  accessToken: string
) {
  // Persist the analyzed clip to the user's saved list.
  return requestJson<{
    video_id: string;
    save_state: SaveState;
    performed_reps: number | null;
    load_value: number | null;
    load_unit: 'lb' | 'kg' | null;
    user_notes: string | null;
  }>(
    `/videos/${videoId}/save`,
    accessToken,
    {
      method: 'POST',
      body: JSON.stringify(details),
    }
  );
}

export async function exportAnalyzedVideo(
  videoId: string,
  accessToken: string,
  options: AnalyzedVideoExportOptions = { pose: true, barbell: false },
  signal?: AbortSignal,
) {
  if (process.env.EXPO_PUBLIC_PRIVATE_MEDIA_ENABLED === 'true') {
    throw new Error('Use private media to export this video.');
  }
  const requestPayload = buildAnalyzedVideoExportPayload(options);
  return requestJson<{
    video_id: string;
    analysis_id: string;
    storage_path: string;
    export_url: string;
    variant: string;
  }>(
    `/videos/${videoId}/analyzed-export`,
    accessToken,
    {
      method: 'POST',
      body: JSON.stringify(requestPayload),
      timeoutMs: EXPORT_REQUEST_TIMEOUT_MS,
      signal,
    }
  );
}

export async function createSavedLiftExport(liftIds: string[], accessToken: string) {
  return requestJson<SavedLiftExportJob>('/saved-lift-exports', accessToken, {
    method: 'POST',
    body: JSON.stringify({ lift_ids: liftIds }),
  });
}

export async function getSavedLiftExport(jobId: string, accessToken: string, signal?: AbortSignal) {
  return requestJson<SavedLiftExportJob>(`/saved-lift-exports/${jobId}`, accessToken, { signal });
}

export async function deleteSavedLifts(liftIds: string[], accessToken: string) {
  return requestJson<{
    deleted_lift_ids: string[];
    deleted_count: number;
  }>('/saved-lifts/delete', accessToken, {
    method: 'POST',
    body: JSON.stringify({ lift_ids: liftIds }),
  });
}

export async function checkAccountAccess(accessToken: string, userId: string) {
  const result = await requestJson<{ user_id: string }>('/account/access', accessToken);
  if (result.user_id !== userId) throw new Error('Unable to verify account access.');
}

export type AccountDeleteResult = {
  deleted: boolean;
  status?: 'completed' | 'pending_orphan_reconciliation';
  fenced_at?: string | null;
  replayed?: boolean;
  pending_buckets?: string[];
  access_locked?: boolean;
  profile_deleted?: boolean;
  auth_deleted?: boolean;
  cleanup_verified?: boolean;
};

export async function deleteAccount(accessToken: string) {
  return requestJson<AccountDeleteResult>('/account', accessToken, {
    method: 'DELETE',
  });
}

export async function getSavedVideoPlaybackUrl(videoId: string, accessToken: string, signal?: AbortSignal) {
  return getVideoPlaybackUrl(videoId, accessToken, signal);
}

export async function discardAnalyzedVideo(videoId: string, accessToken: string) {
  // Delete the upload and its analysis result from the backend.
  return requestJson<{ video_id: string; discarded: boolean }>(
    `/videos/${videoId}/discard`,
    accessToken,
    {
      method: 'POST',
    }
  );
}

export async function deleteSavedVideo(videoId: string, accessToken: string) {
  const response = await deleteSavedLifts([videoId], accessToken);
  return { video_id: response.deleted_lift_ids[0], deleted: response.deleted_count === 1 };
}
