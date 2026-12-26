"""Public contract of the offline, unmounted password-only reauthentication candidate."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from uuid import UUID, uuid4

from app.services.account_deletion_reauth_candidate import (
    Denied, LiveSession, MethodEvent, ProofBinding, StepUpService, VerifiedSession,
)

PROJECT = 'https://stage.example.invalid/auth/v1'


class Clock:
  def __init__(self):
    self.now = datetime(2026, 12, 23, 16, 0, 0, 500000, tzinfo=timezone.utc)
  def __call__(self):
    return self.now
  def advance(self, **delta):
    self.now += timedelta(**delta)


class TrustedSessions:
  """Synthetic provider-side live records; no SDK or token parsing."""
  def __init__(self, clock):
    self.clock, self.known = clock, {}
  def read_live(self, owner_id, session_id):
    row = self.known.get(session_id)
    return replace(row, checked_at=self.clock()) if row is not None else None
  def publish(self, session):
    self.known[session.session_id] = LiveSession(
        session.owner_id, session.session_id, True, 'password_only', self.clock(), PROJECT)


class AtomicMemoryPort:
  """Models commit-time deadline and two uniqueness constraints; not real DB evidence."""
  def __init__(self, clock):
    self.clock, self.rows, self.used, self.proofs = clock, {}, set(), set()
    self.callbacks, self.transactions = {}, set()
    self.before_decision = lambda: None
  def save_intent(self, intent):
    if intent.intent_id in self.rows:
      raise ValueError('duplicate')
    self.rows[intent.intent_id] = intent
  def read_intent(self, intent_id):
    return self.rows.get(intent_id)
  def read_proof_binding(self, intent_id, proof_session_id):
    return self.callbacks.get((intent_id, proof_session_id))
  def consume(self, intent, proof_session_id, event_at, not_after, *, correlation):
    self.before_decision()
    proof = (intent.owner_id, proof_session_id)
    if (self.clock() >= not_after or self.rows.get(intent.intent_id) != intent
        or self.callbacks.get((intent.intent_id, proof_session_id)) != correlation
        or correlation.auth_transaction_id in self.transactions
        or intent.intent_id in self.used or proof in self.proofs):
      return False
    self.used.add(intent.intent_id)
    self.proofs.add(proof)
    self.transactions.add(correlation.auth_transaction_id)
    return True


class TestOptionBReauth(unittest.TestCase):
  def setUp(self):
    self.clock = Clock()
    self.repo, self.live = AtomicMemoryPort(self.clock), TrustedSessions(self.clock)
    self.service = StepUpService(issuer=PROJECT, repository=self.repo, verifier=self.live, clock=self.clock)
    self.owner, self.browser = uuid4(), uuid4()
    self.original = VerifiedSession(
        issuer=PROJECT, audience='authenticated', role='authenticated', owner_id=self.owner,
        session_id=uuid4(), expires_at=self.clock()+timedelta(hours=1), is_anonymous=False,
        aal='aal1', amr=(MethodEvent('password', int(self.clock().timestamp())-60),))
    self.live.publish(self.original)
    self.intent = self.service.begin_step_up(self.original, self.browser)
    self.clock.advance(seconds=2)
    self.event = int(self.clock().timestamp())
    self.proof = replace(self.original, session_id=uuid4(), amr=(MethodEvent('password', self.event),))
    self.live.publish(self.proof)
    self.callback = ProofBinding(auth_transaction_id=uuid4(), intent_id=self.intent, owner_id=self.owner,
        original_session_id=self.original.session_id, browser_id=self.browser,
        proof_session_id=self.proof.session_id, purpose='account_deletion', issuer=PROJECT)
    self.callback_key = (self.intent, self.proof.session_id)
    self.repo.callbacks[self.callback_key] = self.callback

  def confirm(self, **overrides):
    args = dict(intent_id=self.intent, browser_id=self.browser, original=self.original, proof=self.proof)
    args.update(overrides)
    return self.service.confirm(**args)

  def test_only_a_new_verified_password_session_after_this_intent_yields_authorization(self):
    grant = self.confirm()
    self.assertEqual((grant.intent_id, grant.owner_id, grant.proof_session_id),
                     (self.intent, self.owner, self.proof.session_id))
    self.assertEqual(grant.reauthenticated_at, datetime.fromtimestamp(self.event, timezone.utc))
    self.assertGreater(grant.not_after, self.clock())
    self.assertLessEqual(grant.not_after, self.repo.rows[self.intent].issued_at + timedelta(minutes=5))

  def assert_denied_without_commit(self, **overrides):
    with self.assertRaises(Denied):
      self.confirm(**overrides)
    self.assertFalse(self.repo.used)
    self.assertFalse(self.repo.proofs)
    self.assertFalse(self.repo.transactions)

  def test_untrusted_claim_dict_or_text_is_never_a_verified_session(self):
    # Deliberately not a token. Fully matching client input still has no trust provenance.
    claimed = {name: getattr(self.proof, name) for name in self.proof.__dataclass_fields__}
    for wrong in (claimed, 'opaque-fixture-text', None):
      with self.subTest(kind=type(wrong).__name__):
        self.assert_denied_without_commit(proof=wrong)
        self.assert_denied_without_commit(original=wrong)
        with self.assertRaises(Denied):
          self.service.begin_step_up(wrong, self.browser)

  def test_both_projections_must_match_exact_project_audience_and_role(self):
    for slot, good in (('original', self.original), ('proof', self.proof)):
      for field, bad in (('issuer', PROJECT+'/'), ('issuer', 'https://other.example.invalid/auth/v1'),
                         ('audience', 'other'), ('role', 'anon'), ('is_anonymous', True),
                         ('expires_at', self.clock()), ('owner_id', UUID(int=0)),
                         ('session_id', UUID(int=0))):
        with self.subTest(slot=slot, field=field, bad=bad):
          self.assert_denied_without_commit(**{slot: replace(good, **{field: bad})})

  def test_browser_intent_original_session_and_subject_are_bound(self):
    other_original = replace(self.original, session_id=uuid4())
    other_person = replace(self.proof, owner_id=uuid4(), session_id=uuid4())
    self.live.publish(other_original)
    self.live.publish(other_person)
    for opts in (dict(intent_id=uuid4()), dict(browser_id=uuid4()), dict(original=other_original),
                 dict(proof=other_person), dict(proof=replace(self.proof, session_id=self.original.session_id))):
      with self.subTest(fields=tuple(opts)):
        self.assert_denied_without_commit(**opts)

  def test_issue_uses_clock_scoped_purpose_and_stored_intent_must_still_match(self):
    issued = self.repo.rows[self.intent]
    self.assertEqual(issued.purpose, 'account_deletion')
    self.assertEqual(issued.owner_id, self.owner)
    self.assertEqual(issued.browser_id, self.browser)
    self.assertEqual(issued.original_session_id, self.original.session_id)
    for field, bad in (('purpose', 'change_email'), ('issuer', PROJECT+'/'), ('intent_id', uuid4()), ('owner_id', uuid4()),
                       ('original_session_id', uuid4()), ('browser_id', uuid4()),
                       ('issued_at', self.clock() + timedelta(seconds=1))):
      with self.subTest(field=field):
        self.repo.rows[self.intent] = replace(issued, **{field: bad})
        self.assert_denied_without_commit()

  def test_password_event_is_after_the_intent_not_same_second_old_or_in_future(self):
    same_second = int(self.repo.rows[self.intent].issued_at.timestamp())
    for t in (same_second, same_second-1, same_second-3600, self.event+1,
              True, float(self.event), str(self.event), None):
      with self.subTest(timestamp=t):
        self.assert_denied_without_commit(proof=replace(self.proof, amr=(MethodEvent('password', t),)))

  def test_current_refresh_or_new_expiry_is_not_password_reauthentication(self):
    old = int(self.repo.rows[self.intent].issued_at.timestamp()) - 5
    for events in ((), (MethodEvent('token_refresh', self.event),),
                   (MethodEvent('password', old), MethodEvent('token_refresh', self.event)),
                   (MethodEvent('otp', self.event),),
                   (MethodEvent('password', self.event), MethodEvent('password', self.event))):
      with self.subTest(methods=tuple(e.method for e in events)):
        self.assert_denied_without_commit(proof=replace(self.proof, amr=events,
                                                       expires_at=self.clock()+timedelta(days=1)))

  def test_original_and_proof_must_currently_belong_to_live_matching_sessions(self):
    for session in (self.original, self.proof):
      key = session.session_id
      right = self.live.known.pop(key)
      with self.subTest(leg=key, wrong='missing'):
        self.assert_denied_without_commit()
      for field, bad in (('active', False), ('owner_id', uuid4()), ('session_id', uuid4()), ('issuer', PROJECT+'/')):
        with self.subTest(leg=key, field=field):
          self.live.known[key] = replace(right, **{field: bad})
          self.assert_denied_without_commit()
      self.live.known[key] = right

  def test_ineligible_begin_does_not_mint_an_intent(self):
    count = len(self.repo.rows)
    live = self.live.known[self.original.session_id]
    self.live.known[self.original.session_id] = replace(live, active=False)
    for browser in (self.browser, UUID(int=0), None):
      with self.subTest(browser=browser), self.assertRaises(Denied):
        self.service.begin_step_up(self.original, browser)
    self.assertEqual(len(self.repo.rows), count)

  def test_stale_future_or_failed_liveness_cannot_be_proof(self):
    read = self.live.read_live
    for seconds in (-10, -5, 1):
      self.live.read_live = lambda owner, session: replace(
          read(owner, session), checked_at=self.clock()+timedelta(seconds=seconds))
      with self.subTest(offset=seconds):
        self.assert_denied_without_commit()
    def offline(*unused):
      raise OSError('fixture unavailable')
    self.live.read_live = offline
    self.assert_denied_without_commit()

  def test_unsupported_mfa_policy_assurance_or_methods_do_not_downgrade(self):
    for session in (self.original, self.proof):
      slot = 'original' if session is self.original else 'proof'
      right = self.live.known[session.session_id]
      for level in ('aal2', 'unknown'):
        with self.subTest(slot=slot, level=level):
          self.assert_denied_without_commit(**{slot: replace(session, aal=level)})
      for policy in ('enrolled', 'required', 'unknown', None):
        self.live.known[session.session_id] = replace(right, mfa_policy=policy)
        with self.subTest(slot=slot, policy=policy):
          self.assert_denied_without_commit()
      self.live.known[session.session_id] = right
    self.assert_denied_without_commit(proof=replace(self.proof, amr=(
        MethodEvent('password', self.event), MethodEvent('totp', self.event))))

  def test_two_intents_cannot_spend_the_same_proof(self):
    # Both intents precede the trusted sign-in; no timing shortcut can explain the rejection.
    self.clock.now = self.repo.rows[self.intent].issued_at
    second = self.service.begin_step_up(self.original, self.browser)
    self.assertNotEqual(second, self.intent)
    # Even a duplicate synthetic callback for the second flow cannot spend this proof.
    self.repo.callbacks[second, self.proof.session_id] = replace(self.callback, intent_id=second)
    self.clock.advance(seconds=2)
    self.confirm()
    for attempted in (self.intent, second):
      with self.subTest(same=attempted == self.intent), self.assertRaises(Denied):
        self.confirm(intent_id=attempted)
    self.assertEqual(self.repo.used, {self.intent})

  def test_exact_intent_expiry_inside_atomic_decision_yields_no_grant(self):
    expires = self.repo.rows[self.intent].issued_at + timedelta(minutes=5)
    self.repo.before_decision = lambda: setattr(self.clock, 'now', expires)
    self.assert_denied_without_commit()

  def test_either_session_expiring_during_atomic_wait_denies_without_commit(self):
    start = self.clock()
    for slot, session in (('original', self.original), ('proof', self.proof)):
      self.clock.now = start
      expires = start+timedelta(seconds=1)
      self.repo.before_decision = lambda: setattr(self.clock, 'now', expires)
      with self.subTest(slot=slot):
        self.assert_denied_without_commit(**{slot: replace(session, expires_at=expires)})

  def test_commit_returns_only_a_confirmed_single_use_success(self):
    for bad in (None, False, 'ok', 1):
      self.repo.consume = lambda *args, **kwargs: bad
      with self.subTest(response=bad):
        self.assert_denied_without_commit()

  def test_failures_do_not_emit_private_identifiers_or_dependency_exception_details(self):
    import io
    import logging
    import traceback
    from contextlib import redirect_stderr, redirect_stdout
    marker = 'synthetic-private-diagnostic'
    err, out = io.StringIO(), io.StringIO()
    def fail(*_args, **_kwargs):
      raise OSError(marker)
    self.live.read_live = fail
    with self.assertNoLogs(level=logging.DEBUG), redirect_stderr(err), redirect_stdout(out):
      try:
        self.confirm()
      except Denied as exc:
        diagnostic = ''.join(traceback.format_exception(exc))
      else:
        self.fail('offline provider must deny the step-up')
    for secret in (marker, str(self.owner), str(self.browser), str(self.original.session_id),
                   str(self.proof.session_id), str(self.intent)):
      self.assertNotIn(secret, diagnostic+err.getvalue()+out.getvalue())
    self.assertFalse(self.repo.used)

  def test_commit_cannot_outlive_the_older_authoritative_liveness_check(self):
    read = self.live.read_live
    # Original evidence was fresh when validation started, but becomes stale
    # before the store's decision. The second leg is not a refresh of the first.
    def asymmetric(owner_id, session_id):
      row = read(owner_id, session_id)
      return replace(row, checked_at=row.checked_at-timedelta(seconds=4)) if session_id == self.original.session_id else row
    self.live.read_live = asymmetric
    self.repo.before_decision = lambda: self.clock.advance(seconds=1)
    self.assert_denied_without_commit()

  def test_despite_later_refresh_only_password_event_sets_reauth_time(self):
    self.clock.advance(seconds=1)
    token_metadata = MethodEvent('token_refresh', int(self.clock().timestamp()))
    grant = self.confirm(proof=replace(self.proof, amr=self.proof.amr+(token_metadata,)))
    self.assertEqual(grant.reauthenticated_at, datetime.fromtimestamp(self.event, timezone.utc))
    for private_id in (self.owner, self.browser, self.intent, self.original.session_id, self.proof.session_id):
      self.assertNotIn(str(private_id), repr(grant))

  def test_bad_intent_readback_never_exposes_a_new_challenge(self):
    self.repo.read_intent = lambda _id: None
    with self.assertRaises(Denied):
      self.service.begin_step_up(self.original, self.browser)

  def test_new_amr_for_same_spent_proof_session_is_not_a_second_fresh_login(self):
    self.clock.now = self.repo.rows[self.intent].issued_at
    second = self.service.begin_step_up(self.original, self.browser)
    self.repo.callbacks[second, self.proof.session_id] = replace(self.callback, intent_id=second, auth_transaction_id=uuid4())
    self.clock.advance(seconds=2)
    self.confirm()
    self.clock.advance(seconds=1)
    changed = replace(self.proof, amr=(MethodEvent('password', int(self.clock().timestamp())),))
    with self.assertRaises(Denied):
      self.confirm(intent_id=second, proof=changed)
    self.assertEqual(self.repo.used, {self.intent})

  def test_missing_or_misbound_trusted_callback_denies_even_a_fresh_same_owner_proof(self):
    del self.repo.callbacks[self.callback_key]
    self.assert_denied_without_commit()
    for field, value in (('owner_id', uuid4()), ('auth_transaction_id', UUID(int=0)),
                         ('intent_id', uuid4()), ('original_session_id', uuid4()), ('browser_id', uuid4()),
                         ('proof_session_id', uuid4()), ('purpose', 'login'), ('issuer', PROJECT+'/')):
      with self.subTest(field=field):
        self.repo.callbacks[self.callback_key] = replace(self.callback, **{field: value})
        self.assert_denied_without_commit()

  def test_two_live_intents_which_have_not_spent_any_proof_cannot_exchange_callbacks(self):
    original_issue = self.repo.rows[self.intent].issued_at
    self.clock.now = original_issue
    other_browser = uuid4()
    second = self.service.begin_step_up(self.original, other_browser)
    self.clock.advance(seconds=2)
    # Original browser's callback remains only on the original intent.
    self.assert_denied_without_commit(intent_id=second, browser_id=other_browser)
    grant = self.confirm()
    self.assertEqual(grant.intent_id, self.intent)

  def test_callback_must_still_match_during_atomic_consumption(self):
    self.repo.before_decision = lambda: self.repo.callbacks.pop(self.callback_key)
    self.assert_denied_without_commit()

  def test_auth_transaction_cannot_be_reused_with_another_session_and_intent(self):
    self.clock.now = self.repo.rows[self.intent].issued_at
    second = self.service.begin_step_up(self.original, self.browser)
    self.clock.advance(seconds=2)
    self.confirm()
    other = replace(self.proof, session_id=uuid4())
    self.live.publish(other)
    self.repo.callbacks[second, other.session_id] = replace(
        self.callback, intent_id=second, proof_session_id=other.session_id)
    with self.assertRaises(Denied):
      self.confirm(intent_id=second, proof=other)
    self.assertEqual(self.repo.used, {self.intent})

  def test_late_acknowledgement_can_spend_the_proof_but_cannot_return_an_expired_grant(self):
    commit = self.repo.consume
    def slow_ack(intent, sid, event, not_after, *, correlation):
      committed = commit(intent, sid, event, not_after, correlation=correlation)
      self.clock.now = not_after
      return committed
    self.repo.consume = slow_ack
    with self.assertRaises(Denied):
      self.confirm()
    self.assertEqual(self.repo.used, {self.intent})
    with self.assertRaises(Denied):
      self.confirm()

  def test_lost_acknowledgement_does_not_reissue_a_spent_grant(self):
    commit = self.repo.consume
    def lost_ack(*args, **kwargs):
      if commit(*args, **kwargs):
        raise OSError('fixture acknowledgement lost')
      return False
    self.repo.consume = lost_ack
    for _attempt in range(2):
      with self.assertRaises(Denied):
        self.confirm()
    self.assertEqual(len(self.repo.used), 1)
