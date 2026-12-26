"""One unregistered reconciliation tick. Injected synthetic ports only; no CLI or defaults."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, repr=False)
class Claim:
  item_id: UUID
  owner_id: UUID
  receipt_id: UUID
  ledger: str
  attempt_id: UUID
  provider: str
  bucket: str
  storage_path: str
  object_version: str | None
  epoch: int


class JobPort(Protocol):
  def seed_one(self) -> bool: ...
  def claim_one(self, worker: UUID) -> Claim | None: ...
  def begin_action(self, item: Claim, worker: UUID) -> str: ...
  def checkpoint(self, item: Claim, worker: UUID) -> str: ...


class SyntheticProvider(Protocol):
  """Only fake exact-version actions/witnesses. Never pass a real storage client."""
  def dispatch_exact(self, item: Claim) -> None: ...
  def recover_exact(self, item: Claim) -> None: ...


def _safe_target(c: Claim) -> bool:
  if not isinstance(c, Claim) or not all(type(i) is UUID and i.int for i in
      (c.item_id,c.owner_id,c.receipt_id,c.attempt_id)) or type(c.epoch) is not int or c.epoch <= 0:
    return False
  version = c.object_version
  if not isinstance(version, str) or not 1 <= len(version) <= 160 or not version.isascii() or not all(
      ch.isalnum() or ch in '._:-' for ch in version):
    return False
  if c.provider != 'supabase' or c.ledger not in {'source','generated','avatar'}: return False
  buckets = {'source':{'videos'},'generated':{'videos','saved-lift-exports'},'avatar':{'profile-avatars'}}
  if c.bucket not in buckets[c.ledger] or type(c.storage_path) is not str: return False
  parts = c.storage_path.split('/')
  return (1 < len(parts) and len(c.storage_path) <= 1024 and parts[0] == str(c.owner_id)
          and all(p not in ('','.','..') and p.isascii() and
                  all(ch.isalnum() or ch in '._-' for ch in p) for p in parts))


def run_one(repo: JobPort, provider: SyntheticProvider, worker_id: UUID, *,
            cleanup_credit: bool, intake_open: bool) -> str:
  """Only the durable checkpoint may report verification; transport results never do."""
  # This FAKE per-tick permit is independent of new intake; no budget API or paid operation.
  if cleanup_credit is not True: return 'budget_hold'
  if type(intake_open) is not bool or type(worker_id) is not UUID or worker_id.int == 0: return 'unresolved'
  try:
    repo.seed_one()
    claim = repo.claim_one(worker_id)
    if claim is None: return 'idle'
    safe = _safe_target(claim)
    if safe:
      action = repo.begin_action(claim,worker_id)
      if action == 'stale': return 'stale'
      if action not in ('dispatch','recover','hold'): return 'unresolved'
      if action != 'hold':
        # begin_action committed its stable operation marker first. Recovery
        # inspects that marker; it must not issue another unconditional delete.
        try:
          if action == 'dispatch': provider.dispatch_exact(claim)
          else: provider.recover_exact(claim)
        except Exception:
          pass  # An ambiguous acknowledgement is not evidence either way.
    elif not isinstance(claim, Claim): return 'unresolved'
    result = repo.checkpoint(claim,worker_id)
    if result == 'stale': return 'stale'
    if safe and result in ('active_removal_verified','provider_followup_pending'): return result
  except Exception:
    pass  # Never expose raw paths, driver errors, credentials or provider bodies.
  return 'unresolved'
