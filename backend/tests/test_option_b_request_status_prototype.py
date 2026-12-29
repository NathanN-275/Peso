"""Offline public behavior of the unmounted account deletion service. No provider SDK."""
from datetime import datetime, timedelta, timezone
import unittest
from uuid import UUID, uuid4

from app.services.account_deletion_prototype import DeletionService, VerifiedOwner, Status, Receipt, Rejected, Unavailable


class MemoryPort:
  """Only contract ports, no auth erasure, storage, network, or legacy fallback."""
  def __init__(self, now):
    self.now = now
    self.preparations, self.receipts, self.commands = {}, {}, []
    self.fault = None
    self.accept_barrier = lambda: None
    self.deadlines = []

  def save_preparation(self, binding):
    if self.fault == "prepare": raise OSError("store offline")
    self.preparations[binding.verifier] = binding

  def find_preparation(self, verifier):
    if self.fault == "read-preparation": raise OSError("store offline")
    return self.preparations.get(verifier)

  def accept_receipt(self, owner_id, request_id, verifier, *, not_after):
    self.commands.append((owner_id, request_id, verifier))
    self.deadlines.append(not_after)
    # Simulate waiting for the owner lock. Decide while holding it, not before the wait.
    self.accept_barrier()
    if self.now() >= not_after: raise TimeoutError("authorization expired before decision")
    if self.fault == "before-commit": raise OSError("write status unknown")
    # Phase one allows one accepted receipt per owner, request ID and verifier.
    if any((r.owner_id == owner_id or r.request_id == request_id or r.verifier == verifier)
           and (r.owner_id,r.request_id,r.verifier) != (owner_id,request_id,verifier)
           for r in self.receipts.values()):
      raise ValueError("conflicting acceptance")
    if verifier not in self.receipts:
      self.receipts[verifier] = Receipt(owner_id, request_id, verifier, uuid4(), self.now())
    if self.fault == "after-commit": raise OSError("acknowledgement lost")

  def find_receipt(self, verifier):
    if self.fault == "read-receipt": raise OSError("store offline")
    return self.receipts.get(verifier)


class TestDeletionPrototype(unittest.TestCase):
  def setUp(self):
    self.t = datetime(2026,12,23,12,tzinfo=timezone.utc)
    self.repo = MemoryPort(lambda: self.t)
    self.service = DeletionService(self.repo, clock=lambda: self.t)
    self.a, self.b = uuid4(), uuid4()

  def owner(self, owner_id=None, age=timedelta(0)):
    return VerifiedOwner(owner_id or self.a, self.t - age)

  def test_preparation_is_not_acceptance_or_a_deletion_command(self):
    prepared = self.service.prepare(self.owner())
    self.assertIsInstance(prepared.request_id, UUID)
    self.assertEqual(self.service.status(prepared.recovery_code), Status.NOT_CONFIRMED)
    self.assertFalse(self.repo.commands)
    self.assertFalse(self.repo.receipts)

  def test_only_opaque_verifiers_enter_binding_and_acceptance_port(self):
    import base64
    seen_codes, seen_verifiers = set(), set()
    for _ in range(2):
      prepared = self.service.prepare(self.owner())
      code = prepared.recovery_code
      self.assertNotIn(code, seen_codes)
      seen_codes.add(code)
      self.assertEqual(base64.urlsafe_b64encode(base64.urlsafe_b64decode(code + '=')).decode().rstrip('='), code)
      self.assertEqual(len(base64.urlsafe_b64decode(code + '=')), 32)
      binding = next(b for b in self.repo.preparations.values() if b.request_id == prepared.request_id)
      self.assertRegex(binding.verifier, r'^[0-9a-f]{64}$')
      self.assertNotIn(binding.verifier, seen_verifiers)
      seen_verifiers.add(binding.verifier)
      self.assertNotIn(code, repr(prepared))
      self.assertNotIn(code, repr(binding))
      self.assertEqual(self.service.status(binding.verifier), Status.STATUS_UNAVAILABLE)
    self.assertEqual(self.service.accept(self.owner(), prepared.request_id, code, "DELETE"), Status.ACCEPTED_PENDING)
    self.assertEqual(self.repo.commands, [(self.a, prepared.request_id, binding.verifier)])
    self.assertNotIn(code, repr(self.repo.commands))

  def test_prepare_must_not_issue_code_if_repository_cannot_save_binding(self):
    self.repo.fault = "prepare"
    with self.assertRaises(Unavailable):
      self.service.prepare(self.owner())
    self.assertFalse(self.repo.commands)
    self.assertFalse(self.repo.preparations)

  def test_fresh_verified_auth_required_at_prepare_and_at_confirm(self):
    prepared = self.service.prepare(self.owner())
    for age in (timedelta(minutes=5), timedelta(hours=1), timedelta(seconds=-1)):
      with self.subTest(age=age):
        owner = self.owner(age=age)
        with self.assertRaises(Rejected): self.service.prepare(owner)
        with self.assertRaises(Rejected):
          self.service.accept(owner, prepared.request_id, prepared.recovery_code, "DELETE")
    self.assertFalse(self.repo.commands)
    self.assertEqual(len(self.repo.preparations), 1)

  def test_exact_confirmation_owner_request_and_recovery_code_are_all_required(self):
    p = self.service.prepare(self.owner()); other = self.service.prepare(self.owner(self.b))
    for owner, request, code, text in (
        (self.owner(self.b),p.request_id,p.recovery_code,"DELETE"),
        (self.owner(),other.request_id,p.recovery_code,"DELETE"),
        (self.owner(),p.request_id,other.recovery_code,"DELETE"),
        *((self.owner(),p.request_id,p.recovery_code,word) for word in ("delete"," DELETE","DELETE\n","DELETＥ",""))):
      with self.subTest(confirmation=text), self.assertRaises(Rejected):
        self.service.accept(owner, request, code, text)
    self.assertFalse(self.repo.commands)
    self.assertEqual(self.service.status(other.recovery_code), Status.NOT_CONFIRMED)

  def test_signed_out_status_survives_confirmation_window_but_expires_at_day(self):
    p = self.service.prepare(self.owner())
    self.t += timedelta(minutes=10)
    with self.assertRaises(Rejected):
      self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE")
    self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)
    self.t += timedelta(hours=23,minutes=50)
    self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
    self.assertFalse(self.repo.commands)

  def test_retry_after_lost_ack_uses_one_receipt_and_only_reports_pending(self):
    p = self.service.prepare(self.owner())
    self.repo.fault = "after-commit"  # transaction committed, HTTP response lost
    result = self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE")
    self.assertEqual(result,Status.ACCEPTED_PENDING)
    first_receipt = next(iter(self.repo.receipts.values())).receipt_id
    self.repo.fault = None
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    self.assertEqual({r.receipt_id for r in self.repo.receipts.values()},{first_receipt})
    self.assertEqual(self.service.status(p.recovery_code),Status.ACCEPTED_PENDING)
    # No session/user credentials supplied to status, even if the Auth record went away.
    self.t += timedelta(days=1)
    self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)

  def test_unconfirmed_write_can_retry_without_creating_another_preparation(self):
    p = self.service.prepare(self.owner())
    self.repo.fault = "before-commit"
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.NOT_CONFIRMED)
    self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)
    self.assertFalse(self.repo.receipts)
    self.repo.fault = None
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    self.assertEqual(len(self.repo.receipts),1)

  def test_null_or_unreadable_status_cannot_report_accepted_or_complete(self):
    p = self.service.prepare(self.owner())
    for invalid in (str(uuid4()), p.recovery_code + '=', '', p.recovery_code + '\n'):
      self.assertEqual(self.service.status(invalid),Status.STATUS_UNAVAILABLE)
    self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)
    for fault in ("read-receipt","read-preparation"):
      self.repo.fault = fault
      self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
    self.assertFalse(self.repo.commands)

  def test_cross_owner_or_malformed_receipt_never_verifies_acceptance(self):
    from dataclasses import replace
    from unittest.mock import ANY
    p = self.service.prepare(self.owner())
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    verifier, receipt = next(iter(self.repo.receipts.items()))
    for field, value in (("owner_id", self.b),("owner_id",str(self.a)),("owner_id",ANY),
                         ("request_id",uuid4()),("request_id",UUID(int=0)),("request_id",ANY),
                         ("verifier","0"*64),("verifier",123),("verifier",ANY),
                         ("receipt_id",None),("accepted_at",None),("accepted_at",self.t+timedelta(seconds=1)),
                         ("accepted_at",self.t-timedelta(seconds=1))):
      self.repo.receipts[verifier] = replace(receipt, **{field:value})
      with self.subTest(field=field,kind=type(value).__name__):
        self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
        self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.NOT_CONFIRMED)
    self.assertEqual(len(self.repo.commands),1)

  def test_unknown_canonical_code_and_malformed_binding_cannot_borrow_status(self):
    from dataclasses import replace
    from secrets import token_urlsafe
    from unittest.mock import ANY, patch
    p = self.service.prepare(self.owner())
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    unknown = token_urlsafe(32)
    while unknown == p.recovery_code:
      unknown = token_urlsafe(32)
    self.assertEqual(self.service.status(unknown),Status.STATUS_UNAVAILABLE)
    with self.assertRaises(Rejected):
      self.service.accept(self.owner(),p.request_id,unknown,"DELETE")
    verifier,binding = next(iter(self.repo.preparations.items()))
    receipt = self.repo.receipts[verifier]
    # ANY is synthetic malformed adapter data, never a valid opaque string verifier.
    # Even if the same receipt is returned for another code, it must not prove a match.
    for bad_verifier in (None, 123, "0"*64, ANY):
      with self.subTest(kind=type(bad_verifier).__name__), \
           patch.object(self.repo,"find_preparation",return_value=replace(binding,verifier=bad_verifier)), \
           patch.object(self.repo,"find_receipt",return_value=receipt):
        self.assertEqual(self.service.status(unknown),Status.STATUS_UNAVAILABLE)
        with self.assertRaises(Rejected):
          self.service.accept(self.owner(),p.request_id,unknown,"DELETE")
    # A genuine code still recovers exactly the same pending receipt with no write.
    self.assertEqual(self.service.status(p.recovery_code),Status.ACCEPTED_PENDING)
    self.assertEqual(self.service.status(p.recovery_code),Status.ACCEPTED_PENDING)
    self.assertEqual(len(self.repo.commands),1)
    self.assertEqual(self.repo.receipts[verifier],receipt)

  def test_status_or_exception_does_not_echo_owner_or_recovery_information(self):
    import contextlib
    import io
    import logging
    from unittest.mock import patch
    p = self.service.prepare(self.owner())
    verifier = next(iter(self.repo.preparations))
    secrets = (p.recovery_code,verifier,str(p.request_id),str(self.a),"person@example.invalid")
    output = io.StringIO(); handler = logging.StreamHandler(output); root = logging.getLogger()
    root.addHandler(handler); self.addCleanup(root.removeHandler,handler)
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
      with patch.object(self.repo,"find_receipt",side_effect=OSError(" ".join(secrets))):
        status = self.service.status(p.recovery_code)
      self.assertEqual(status,Status.STATUS_UNAVAILABLE)
      with patch.object(self.repo,"save_preparation",side_effect=OSError(" ".join(secrets))):
        try:
          self.service.prepare(self.owner())
        except Unavailable as exc:
          import traceback
          output.write(''.join(traceback.format_exception(exc)))
        else: self.fail("A missing durable binding cannot yield a recovery code")
    for value in secrets:
      self.assertNotIn(value,output.getvalue()+repr(status))

  def test_user_id_alone_or_unverifiable_auth_time_cannot_authorize(self):
    p = self.service.prepare(self.owner())
    for context in (self.a,{"owner_id":str(self.a),"expires_at":self.t},
                    VerifiedOwner(self.a,self.t.replace(tzinfo=None)),VerifiedOwner(UUID(int=0),self.t)):
      with self.subTest(kind=type(context).__name__), self.assertRaises(Rejected):
        self.service.accept(context,p.request_id,p.recovery_code,"DELETE")
    self.assertFalse(self.repo.commands)

  def test_second_preparation_for_same_owner_cannot_recover_first_receipt(self):
    old = self.service.prepare(self.owner())
    later = self.service.prepare(self.owner())
    def confirm(p):
      return self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE")
    self.assertEqual(confirm(old),Status.ACCEPTED_PENDING)
    self.assertEqual(confirm(later),Status.NOT_CONFIRMED)
    self.assertEqual(self.service.status(later.recovery_code),Status.NOT_CONFIRMED)
    self.assertEqual(self.service.status(old.recovery_code),Status.ACCEPTED_PENDING)
    self.assertEqual(len(self.repo.receipts),1)

  def test_database_ack_without_durable_matching_receipt_is_not_confirmation(self):
    from unittest.mock import patch
    p = self.service.prepare(self.owner())
    with patch.object(self.repo,"accept_receipt",return_value=True) as command:
      self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.NOT_CONFIRMED)
      self.assertEqual(command.call_count,1)
    self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)

  def test_expiry_during_repository_read_prevents_write(self):
    from unittest.mock import patch
    p = self.service.prepare(self.owner()); owner = self.owner()
    def crosses_freshness_boundary(_):
      self.t += timedelta(minutes=5)
      return None
    with patch.object(self.repo,"find_receipt",side_effect=crosses_freshness_boundary):
      with self.assertRaises(Rejected):
        self.service.accept(owner,p.request_id,p.recovery_code,"DELETE")
    self.assertFalse(self.repo.commands)

  def test_binding_must_read_back_before_returning_customer_recovery_code(self):
    from dataclasses import replace
    from unittest.mock import ANY, patch
    for mutate in (lambda x:None,lambda x:replace(x,owner_id=self.b),lambda x:replace(x,request_id=uuid4()),
                   lambda x:replace(x,owner_id=str(self.a)),lambda x:replace(x,owner_id=ANY),
                   lambda x:replace(x,request_id=ANY),lambda x:replace(x,verifier=ANY),
                   lambda x:replace(x,issued_at=ANY)):
      with self.subTest(),patch.object(self.repo,"find_preparation",
              side_effect=lambda v:mutate(self.repo.preparations[v])):
        with self.assertRaises(Unavailable): self.service.prepare(self.owner())
    self.assertFalse(self.repo.commands)

  def test_backend_404_and_absent_preparation_never_mean_account_deleted(self):
    from urllib.error import HTTPError
    from unittest.mock import patch
    p = self.service.prepare(self.owner())
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    from io import BytesIO
    missing = HTTPError(None,404,'not found',{},BytesIO()); self.addCleanup(missing.close)
    with patch.object(self.repo,"find_receipt",side_effect=missing):
      self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
    with patch.object(self.repo,"find_preparation",return_value=None):
      self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
    bad = self.service.prepare(self.owner(self.b))
    self.assertEqual(self.service.status(bad.recovery_code),Status.NOT_CONFIRMED)

  def test_deadline_is_enforced_after_wait_inside_acceptance_port(self):
    for age_before_confirm, expected_interval in ((timedelta(0),timedelta(minutes=5)),
                                                 (timedelta(minutes=9),timedelta(minutes=1))):
      with self.subTest(age_before_confirm=age_before_confirm):
        owner_id=uuid4()
        p=self.service.prepare(self.owner(owner_id))
        self.t += age_before_confirm; start=self.t
        def blocked_until_deadline():
          self.t += expected_interval
        self.repo.accept_barrier=blocked_until_deadline
        self.assertEqual(self.service.accept(self.owner(owner_id),p.request_id,p.recovery_code,"DELETE"),Status.NOT_CONFIRMED)
        self.assertEqual(self.repo.deadlines[-1],start+expected_interval)
        self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)
    self.assertFalse(self.repo.receipts)

  def test_signed_out_status_expires_during_receipt_read(self):
    from unittest.mock import patch
    p=self.service.prepare(self.owner())
    self.assertEqual(self.service.accept(self.owner(),p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    self.t += timedelta(days=1,seconds=-1)
    def crosses_lookup_deadline(verifier):
      self.t += timedelta(seconds=1)
      return self.repo.receipts[verifier]
    with patch.object(self.repo,"find_receipt",side_effect=crosses_lookup_deadline):
      self.assertEqual(self.service.status(p.recovery_code),Status.STATUS_UNAVAILABLE)
    self.assertEqual(len(self.repo.commands),1)
