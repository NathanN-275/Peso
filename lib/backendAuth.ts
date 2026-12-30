import type { Session } from '@supabase/supabase-js';
import { supabase, supabaseConfigError, waitForAcceptedAuthSession } from './supabase';

const TOKEN_REFRESH_BUFFER_SECONDS = 60;

function sessionNeedsRefresh(session: Session | null) {
  if (!session?.access_token) {
    return true;
  }

  if (!session.expires_at) {
    return false;
  }

  const refreshBefore = Math.floor(Date.now() / 1000) + TOKEN_REFRESH_BUFFER_SECONDS;
  return session.expires_at <= refreshBefore;
}

function formatAuthError(error: { message?: string } | null | undefined) {
  return error?.message ? ` ${error.message}` : '';
}

function checkOwner(session: Session | null, expectedUserId?: string) {
  if (expectedUserId !== undefined && session?.user?.id !== expectedUserId) {
    throw new Error('Your sign-in session changed. Sign in again and retry the upload.');
  }
}

export async function getFreshBackendAccessToken(expectedUserId?: string) {
  if (!supabase) {
    throw new Error(supabaseConfigError ?? 'Supabase is not configured.');
  }

  const {
    data: { session },
    error,
  } = await supabase.auth.getSession();

  if (error) {
    throw new Error(`Unable to read the current sign-in session.${formatAuthError(error)}`);
  }

  const acceptedSession = await waitForAcceptedAuthSession(session);
  checkOwner(acceptedSession, expectedUserId);
  if (acceptedSession && !sessionNeedsRefresh(acceptedSession)) {
    return acceptedSession.access_token;
  }

  const {
    data: { session: refreshedSession },
    error: refreshError,
  } = await supabase.auth.refreshSession();

  if (refreshError) {
    throw new Error(`Unable to refresh the current sign-in session.${formatAuthError(refreshError)}`);
  }

  const nextSession = refreshedSession ? await waitForAcceptedAuthSession(refreshedSession) : null;

  if (!nextSession?.access_token) {
    throw new Error('You must be logged in to start analysis.');
  }

  checkOwner(nextSession, expectedUserId);
  return nextSession.access_token;
}

export function isBackendAuthError(error: unknown) {
  const message = error instanceof Error ? error.message.toLowerCase() : String(error ?? '').toLowerCase();

  return (
    message.includes('401') ||
    message.includes('unauthorized') ||
    message.includes('missing bearer token') ||
    message.includes('invalid bearer token') ||
    message.includes('authenticated user') ||
    message.includes('sign-in session') ||
    message.includes('logged in')
  );
}

export function backendAuthRecoveryMessage() {
  return 'Your sign-in session expired or changed. Sign in again and try again.';
}
