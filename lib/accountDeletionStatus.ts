// Account access, identity removal and storage settlement are separate facts.
export type AccountDeletionNotice = 'locked_pending' | 'profile_removed' | 'auth_removed' | 'identity_removed';

export const ACCOUNT_DELETION_UNCONFIRMED = "We couldn't confirm the deletion outcome. Account access may already be locked. Check your account status or email support@usepeso.com.";

export function getAccountDeletionNotice(result: unknown): AccountDeletionNotice | null {
  if (!result || typeof result !== 'object') return null;
  const row = result as Record<string, unknown>;
  if (typeof row.deleted !== 'boolean' || typeof row.fenced_at !== 'string'
      || !Number.isFinite(Date.parse(row.fenced_at))
      || (row.access_locked !== undefined && row.access_locked !== true)
      || (row.status !== 'pending_orphan_reconciliation' && row.status !== 'completed')) return null;

  // Legacy and inconsistent responses never establish identity or settlement evidence.
  if (row.status !== 'pending_orphan_reconciliation' || row.deleted !== false
      || row.access_locked !== true || row.cleanup_verified !== false) return 'locked_pending';
  if (row.profile_deleted === true && row.auth_deleted === true) return 'identity_removed';
  if (row.profile_deleted === true) return 'profile_removed';
  if (row.auth_deleted === true) return 'auth_removed';
  return 'locked_pending';
}

export function accountDeletionNoticeText(notice: unknown): string {
  const identity = notice === 'identity_removed' ? 'Profile and sign-in removal were reported.'
    : notice === 'profile_removed' ? 'Profile removal was reported; sign-in removal is unverified.'
      : notice === 'auth_removed' ? 'Sign-in removal was reported; profile removal is unverified.'
        : 'Removal of account data is pending or unverified.';
  return `Account access is locked. ${identity} Storage cleanup has not yet been verified. For help, email support@usepeso.com.`;
}
