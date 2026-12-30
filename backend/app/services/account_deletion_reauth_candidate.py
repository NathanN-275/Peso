"""Offline candidate only. No token parsing, live Auth, HTTP routes, or deletion calls."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol
from urllib.parse import urlsplit
from uuid import UUID, uuid4


_PURPOSE = 'account_deletion'
_WINDOW = timedelta(minutes=5)
_LIVE_MAX_AGE = timedelta(seconds=5)


class Denied(Exception):
  """A deliberately coarse denial; no owner/session or provider error text."""


def _require(condition):
  if not condition:
    raise Denied('Step-up authorization unavailable.')


@dataclass(frozen=True, repr=False)
class MethodEvent:
  method: str
  timestamp: int  # Issuer AMR timestamp, integer epoch seconds; never token iat.


@dataclass(frozen=True, repr=False)
class VerifiedSession:
  """Trusted verifier projection of one exact bearer, NOT a request DTO."""
  issuer: str
  audience: str
  role: str
  owner_id: UUID
  session_id: UUID
  expires_at: datetime
  is_anonymous: bool
  aal: str
  amr: tuple[MethodEvent, ...]


@dataclass(frozen=True, repr=False)
class LiveSession:
  """Independent authority: exact live session and account-level step-up policy."""
  owner_id: UUID
  session_id: UUID
  active: bool
  mfa_policy: str
  checked_at: datetime
  issuer: str


@dataclass(frozen=True, repr=False)
class Intent:
  intent_id: UUID
  owner_id: UUID
  original_session_id: UUID
  browser_id: UUID  # Trusted server-resolved browser binding; NOT an input token.
  issued_at: datetime
  purpose: str
  issuer: str


@dataclass(frozen=True, repr=False)
class ProofBinding:
  """Private callback evidence. The caller cannot create or supply this association."""
  auth_transaction_id: UUID
  intent_id: UUID
  owner_id: UUID
  original_session_id: UUID
  browser_id: UUID
  proof_session_id: UUID
  purpose: str
  issuer: str


@dataclass(frozen=True, repr=False)
class Authorization:
  """Internal result for one intent only. Not a bearer credential or deletion receipt."""
  intent_id: UUID
  owner_id: UUID
  proof_session_id: UUID
  reauthenticated_at: datetime
  not_after: datetime


class LiveAuthority(Protocol):
  def read_live(self, owner_id: UUID, session_id: UUID) -> LiveSession | None: ...


class Repository(Protocol):
  """Port only: immutable intents, fresh reads. No production implementation.

  Only an independently verified, intent-bound auth ceremony may create a
  correlation. None is included here; accepting an arbitrary fresh token in a
  callback alongside an intent ID is NOT sufficient evidence of that ceremony.
  consume must atomically match both stored rows, spend the unused intent,
  auth transaction and proof session (regardless of event timestamp), and
  check authoritative wall time against the exclusive deadline after waits.
  Return exactly True only for committed success. Store only scoped references.
  """
  def save_intent(self, intent: Intent) -> None: ...
  def read_intent(self, intent_id: UUID) -> Intent | None: ...
  def read_proof_binding(self, intent_id: UUID, proof_session_id: UUID) -> ProofBinding | None: ...
  def consume(self, intent: Intent, proof_session_id: UUID, event_at: datetime, not_after: datetime,
              *, correlation: ProofBinding) -> bool: ...


def _id(value):
  return type(value) is UUID and value.int != 0


def _utc(value):
  _require(type(value) is datetime and value.tzinfo is not None and value.utcoffset() is not None)
  return value.astimezone(timezone.utc)


def _issuer_ok(value):
  if type(value) is not str or not value.isascii() or any(ch.isspace() for ch in value):
    return False
  try:
    url = urlsplit(value)
    return (url.scheme == 'https' and bool(url.hostname) and url.netloc == url.hostname
            and url.path == '/auth/v1' and not url.query and not url.fragment
            and value == 'https://' + url.netloc + url.path)
  except ValueError:
    return False


def _fresh_session(session, issuer, now):
  _require(type(session) is VerifiedSession and session.issuer == issuer
           and session.audience == 'authenticated' and session.role == 'authenticated'
           and _id(session.owner_id) and _id(session.session_id)
           and session.is_anonymous is False and session.aal == 'aal1'
           and now < _utc(session.expires_at))


def _live(evidence, session, now):
  _require(type(evidence) is LiveSession and evidence.active is True
           and evidence.issuer == session.issuer and evidence.owner_id == session.owner_id
           and evidence.session_id == session.session_id
           and evidence.mfa_policy == 'password_only'
           and timedelta(0) <= now - _utc(evidence.checked_at) < _LIVE_MAX_AGE)


def _password_event(events, issued_at, now):
  _require(type(events) is tuple and 0 < len(events) <= 8)
  password_at = None
  for item in events:
    _require(type(item) is MethodEvent and type(item.timestamp) is int
             and item.method in ('password', 'token_refresh'))
    at = datetime.fromtimestamp(item.timestamp, timezone.utc)
    _require(at <= now)
    if item.method == 'password':
      _require(password_at is None and issued_at < at)
      password_at = at
  _require(password_at is not None and now - password_at < _WINDOW)
  return password_at


class StepUpService:
  def __init__(self, *, issuer: str, repository: Repository, verifier: LiveAuthority,
               clock: Callable[[], datetime]):
    _require(_issuer_ok(issuer))
    self._issuer, self._repo, self._authority, self._clock = issuer, repository, verifier, clock

  def _now(self):
    return _utc(self._clock())

  def begin_step_up(self, original: VerifiedSession, browser_id: UUID) -> UUID:
    try:
      _require(_id(browser_id))
      _fresh_session(original, self._issuer, self._now())
      live = self._authority.read_live(original.owner_id, original.session_id)
      now = self._now()
      _fresh_session(original, self._issuer, now)
      _live(live, original, now)
      intent = Intent(uuid4(), original.owner_id, original.session_id, browser_id, now, _PURPOSE, self._issuer)
      self._repo.save_intent(intent)
      _require(self._repo.read_intent(intent.intent_id) == intent)
      return intent.intent_id
    except Exception:
      pass
    raise Denied('Step-up authorization unavailable.')

  def confirm(self, intent_id: UUID, browser_id: UUID, original: VerifiedSession,
              proof: VerifiedSession) -> Authorization:
    try:
      _require(_id(intent_id) and _id(browser_id))
      now = self._now()
      _fresh_session(original, self._issuer, now)
      _fresh_session(proof, self._issuer, now)
      _require(original.owner_id == proof.owner_id and original.session_id != proof.session_id)
      intent = self._repo.read_intent(intent_id)
      _require(type(intent) is Intent and intent.intent_id == intent_id and intent.browser_id == browser_id
               and intent.owner_id == original.owner_id and intent.original_session_id == original.session_id
               and intent.purpose == _PURPOSE and intent.issuer == self._issuer)
      issued = _utc(intent.issued_at)
      _require(timedelta(0) <= now - issued < _WINDOW)
      event = _password_event(proof.amr, issued, now)
      correlation = self._repo.read_proof_binding(intent_id, proof.session_id)
      _require(type(correlation) is ProofBinding and _id(correlation.auth_transaction_id)
               and correlation.intent_id == intent_id and correlation.purpose == _PURPOSE
               and correlation.issuer == self._issuer and correlation.owner_id == original.owner_id
               and correlation.original_session_id == original.session_id and correlation.browser_id == browser_id
               and correlation.proof_session_id == proof.session_id)
      first = self._authority.read_live(original.owner_id, original.session_id)
      second = self._authority.read_live(proof.owner_id, proof.session_id)
      now = self._now()
      _fresh_session(original, self._issuer, now)
      _fresh_session(proof, self._issuer, now)
      _live(first, original, now)
      _live(second, proof, now)
      # Recheck all time bounds, including an injected clock that moved backward.
      not_after = min(issued + _WINDOW, event + _WINDOW,
                      _utc(original.expires_at), _utc(proof.expires_at),
                      _utc(first.checked_at) + _LIVE_MAX_AGE, _utc(second.checked_at) + _LIVE_MAX_AGE)
      _require(issued < event <= now < not_after)
      _require(self._repo.consume(intent, proof.session_id, event, not_after, correlation=correlation) is True)
      _require(now <= self._now() < not_after)  # A late or lost acknowledgement is not an actionable grant.
      return Authorization(intent_id, original.owner_id, proof.session_id, event, not_after)
    except Exception:
      pass
    raise Denied('Step-up authorization unavailable.')
