"""Unregistered Option B request/status prototype. No default repository or live adapters."""
from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Callable, Protocol
from uuid import UUID, uuid4


_AUTH_WINDOW = timedelta(minutes=5)
_CONFIRM_WINDOW = timedelta(minutes=10)
_LOOKUP_WINDOW = timedelta(hours=24)
_FAILED = object()


class Rejected(Exception):
  """Invalid authentication, confirmation, or preparation. No sensitive details."""


class Unavailable(Exception):
  """A preparation could not be verified. No recovery secret is returned."""


class Status(str, Enum):
  NOT_CONFIRMED = 'not_confirmed'
  ACCEPTED_PENDING = 'accepted_pending'
  STATUS_UNAVAILABLE = 'status_unavailable'


@dataclass(frozen=True, repr=False)
class VerifiedOwner:
  # Trusted adapter input, never from the client, refreshed bearer iat, or exp.
  owner_id: UUID
  reauthenticated_at: datetime


@dataclass(frozen=True, repr=False)
class Prepared:
  request_id: UUID
  recovery_code: str


@dataclass(frozen=True, repr=False)
class Binding:
  owner_id: UUID
  request_id: UUID
  verifier: str
  issued_at: datetime


@dataclass(frozen=True, repr=False)
class Receipt:
  owner_id: UUID
  request_id: UUID
  verifier: str
  receipt_id: UUID
  accepted_at: datetime


class Repository(Protocol):
  """A future trusted adapter; no I/O implementation included.

  Persist bindings before exposure; never overwrite/reassign them. Return only
  fresh committed facts, looked up by the exact verifier. The acceptance write
  must use the ORIGINAL three phase-one RPC values. The adapter must check
  not_after against a trusted clock inside the transaction after any wait,
  rolling the fence/receipt back if expired. No other side effects.
  """
  def save_preparation(self, binding: Binding) -> None: ...
  def find_preparation(self, verifier: str) -> Binding | None: ...
  def accept_receipt(self, owner_id: UUID, request_id: UUID, verifier: str, *, not_after: datetime) -> None: ...
  def find_receipt(self, verifier: str) -> Receipt | None: ...


def _id(value):
  return type(value) is UUID and value.int != 0


def _utc(value):
  if type(value) is datetime and value.tzinfo is not None:
    try:
      if value.utcoffset() is not None:
        return value.astimezone(timezone.utc)
    except (OverflowError, TypeError, ValueError):
      pass
  return None


def _age(now, then, limit):
  then = _utc(then)
  return now is not None and then is not None and timedelta(0) <= now - then < limit


def _verifier(code):
  # secrets.token_urlsafe(32) -> 43 canonical unpadded base64url characters.
  if type(code) is not str or len(code) != 43 or not code.isascii():
    return None
  try:
    raw = base64.b64decode(code + '=', altchars=b'-_', validate=True)
  except ValueError:
    return None
  if len(raw) != 32 or base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii') != code:
    return None
  return hashlib.sha256(code.encode('ascii')).hexdigest()


def _safe(call, *args, **kwargs):
  # Never propagate adapter errors: exception text may contain identifiers or credentials.
  try:
    return call(*args, **kwargs)
  except Exception:
    return _FAILED


def _binding(value, verifier):
  return (type(value) is Binding and _id(value.owner_id) and _id(value.request_id)
          and type(value.verifier) is str and value.verifier == verifier
          and _utc(value.issued_at) is not None)


def _receipt(value, binding, now):
  accepted_at = _utc(value.accepted_at) if type(value) is Receipt else None
  return (accepted_at is not None and now is not None and _id(value.receipt_id)
          and _id(value.owner_id) and _id(value.request_id) and type(value.verifier) is str
          and value.owner_id == binding.owner_id and value.request_id == binding.request_id
          and value.verifier == binding.verifier and accepted_at <= now
          and _age(accepted_at, binding.issued_at, _CONFIRM_WINDOW))


class DeletionService:
  def __init__(self, repository: Repository, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
    self._repo = repository
    self._clock = clock

  def _now(self):
    return _utc(_safe(self._clock))

  def _authorize(self, owner):
    now = self._now()
    if type(owner) is not VerifiedOwner or not _id(owner.owner_id) or not _age(now, owner.reauthenticated_at, _AUTH_WINDOW):
      raise Rejected('Recent owner authentication required.')
    return now

  def prepare(self, owner: VerifiedOwner) -> Prepared:
    now = self._authorize(owner)
    code = secrets.token_urlsafe(32)
    binding = Binding(owner.owner_id, uuid4(), _verifier(code), now)
    if _safe(self._repo.save_preparation, binding) is _FAILED:
      raise Unavailable('Preparation unavailable.')
    saved = _safe(self._repo.find_preparation, binding.verifier)
    if not _binding(saved, binding.verifier) or saved != binding:
      raise Unavailable('Preparation unavailable.')
    return Prepared(binding.request_id, code)

  def accept(self, owner: VerifiedOwner, request_id: UUID, recovery_code: str, confirmation: str) -> Status:
    self._authorize(owner)
    verifier = _verifier(recovery_code)
    if type(confirmation) is not str or confirmation != 'DELETE' or not _id(request_id) or verifier is None:
      raise Rejected('Deletion request not confirmed.')
    binding = _safe(self._repo.find_preparation, verifier)
    if binding is _FAILED:
      return Status.NOT_CONFIRMED
    if (not _binding(binding, verifier) or binding.owner_id != owner.owner_id or binding.request_id != request_id
        or not _age(self._now(), binding.issued_at, _CONFIRM_WINDOW)):
      raise Rejected('Deletion request not confirmed.')

    existing = _safe(self._repo.find_receipt, verifier)
    if existing is not None:  # includes failure, malformed row, or exact replay
      return self._accept_view(existing, binding)
    # Dependency calls can take time. Recheck both freshness limits before the write.
    now = self._authorize(owner)
    if not _age(now, binding.issued_at, _CONFIRM_WINDOW):
      raise Rejected('Deletion request not confirmed.')
    try:
      deadline = min(_utc(owner.reauthenticated_at) + _AUTH_WINDOW, _utc(binding.issued_at) + _CONFIRM_WINDOW)
    except OverflowError:
      raise Rejected('Deletion request not confirmed.') from None
    _safe(self._repo.accept_receipt, owner.owner_id, request_id, verifier, not_after=deadline)
    # A write return value alone is insufficient; its response may have been lost.
    # Never retry or switch to the existing destructive DELETE /account route.
    return self._accept_view(_safe(self._repo.find_receipt, verifier), binding, not_after=deadline)

  def _accept_view(self, receipt, binding, *, not_after=None):
    now = self._now()
    if (_age(now, binding.issued_at, _LOOKUP_WINDOW) and _receipt(receipt, binding, now)
        and (not_after is None or _utc(receipt.accepted_at) < not_after)):
      return Status.ACCEPTED_PENDING
    return Status.NOT_CONFIRMED

  def status(self, recovery_code: str) -> Status:
    verifier = _verifier(recovery_code)
    if verifier is None:
      return Status.STATUS_UNAVAILABLE
    binding = _safe(self._repo.find_preparation, verifier)
    if not _binding(binding, verifier) or not _age(self._now(), binding.issued_at, _LOOKUP_WINDOW):
      return Status.STATUS_UNAVAILABLE
    receipt = _safe(self._repo.find_receipt, verifier)
    now = self._now()
    if not _age(now, binding.issued_at, _LOOKUP_WINDOW):
      return Status.STATUS_UNAVAILABLE
    if receipt is None:
      return Status.NOT_CONFIRMED
    return Status.ACCEPTED_PENDING if _receipt(receipt, binding, now) else Status.STATUS_UNAVAILABLE
