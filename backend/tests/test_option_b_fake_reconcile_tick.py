"""Offline reconciliation behavior; a synthetic provider cannot decide account status."""
import unittest
from uuid import uuid4

from option_b_reconcile_tick import Claim, run_one


class MemoryQueue:
  def __init__(self, item):
    self.item, self.calls = item, []
    self.decision, self.state = 'dispatch', 'unresolved'
  def seed_one(self):
    self.calls.append('seed'); return True
  def claim_one(self, worker):
    self.calls.append('claim'); return self.item
  def begin_action(self, item, worker):
    self.calls.append('begin')
    decision = self.decision
    if decision == 'dispatch': self.decision = 'recover'
    return decision
  def checkpoint(self, item, worker):
    self.calls.append('checkpoint'); return self.state


class FakeProvider:
  """A provider's raw response is not an independently committed witness fact."""
  def __init__(self):
    self.dispatches, self.recoveries, self.actions = [], [], set()
    self.outcome = None
  def dispatch_exact(self, claim):
    self.dispatches.append(claim)
    self.actions.add(claim.item_id)
    if isinstance(self.outcome, Exception): raise self.outcome
    return self.outcome
  def recover_exact(self, claim):
    self.recoveries.append(claim)
    if isinstance(self.outcome, Exception): raise self.outcome
    return self.outcome


class TestReconciliationTick(unittest.TestCase):
  def setUp(self):
    self.worker, self.owner = uuid4(), uuid4()
    self.item = Claim(item_id=uuid4(), owner_id=self.owner, receipt_id=uuid4(), ledger='source',
                      attempt_id=uuid4(), provider='supabase', bucket='videos',
                      storage_path=f'{self.owner}/source/fixture.mp4', object_version='fixture-v1', epoch=1)
    self.queue, self.provider = MemoryQueue(self.item), FakeProvider()
  def run_tick(self, *, credit=True, intake=False):
    return run_one(self.queue, self.provider, self.worker, cleanup_credit=credit, intake_open=intake)

  def test_budget_hold_runs_no_database_or_provider_operations(self):
    self.assertEqual(self.run_tick(credit=False), 'budget_hold')
    self.assertEqual(self.queue.calls, [])
    self.assertEqual(self.provider.dispatches, [])
    self.assertEqual(self.provider.recoveries, [])

  def test_closed_new_intake_does_not_block_one_previously_accepted_cleanup(self):
    self.queue.state = 'active_removal_verified'
    self.assertEqual(self.run_tick(intake=False), 'active_removal_verified')
    self.assertEqual(self.queue.calls, ['seed', 'claim', 'begin', 'checkpoint'])
    self.assertEqual(self.provider.dispatches, [self.item])

  def test_empty_queue_is_idle_and_does_not_contact_fake_provider(self):
    self.queue.item = None
    self.assertEqual(self.run_tick(), 'idle')
    self.assertEqual(self.queue.calls, ['seed', 'claim'])
    self.assertEqual(self.provider.actions, set())

  def test_transport_success_absence_partial_and_errors_are_not_individual_removal(self):
    for response in (204, 404, {'status': 204}, {'deleted': [], 'errors': ['one item']},
                     ('partial', 'pending'), TimeoutError('fixture timeout')):
      with self.subTest(response=type(response).__name__):
        self.queue = MemoryQueue(self.item)
        self.provider.outcome = response
        self.assertEqual(self.run_tick(), 'unresolved')
        self.assertEqual(self.queue.calls[-1], 'checkpoint')

  def test_crash_after_a_fake_action_recovers_same_item_without_second_dispatch(self):
    self.provider.outcome = TimeoutError('lost provider acknowledgement')
    self.assertEqual(self.run_tick(), 'unresolved')
    self.provider.outcome = None
    self.queue.state = 'provider_followup_pending'
    self.assertEqual(self.run_tick(), 'provider_followup_pending')
    self.assertEqual(self.provider.dispatches, [self.item])
    self.assertEqual(self.provider.recoveries, [self.item])
    self.assertEqual(self.provider.actions, {self.item.item_id})

  def test_only_exact_owner_scoped_known_target_and_pinned_version_are_actionable(self):
    from dataclasses import replace
    for fields in (dict(owner_id=uuid4()), dict(object_version=None), dict(object_version=''),
                   dict(bucket='other'), dict(provider='unknown'), dict(epoch=0)):
      with self.subTest(fields=tuple(fields)):
        self.queue.item = replace(self.item, **fields)
        self.queue.state = 'active_removal_verified'
        self.assertEqual(self.run_tick(), 'unresolved')
    self.assertFalse(self.provider.actions)

  def test_absent_evidence_and_stale_worker_never_dispatch(self):
    for gate, status in (('hold','unresolved'), ('stale','stale'), ('unknown','unresolved')):
      self.queue.decision = gate
      self.assertEqual(self.run_tick(), status)
    self.assertEqual(self.provider.actions, set())

  def test_only_safe_per_item_states_are_returned_not_account_or_receipt_completion(self):
    for bad in ('account_deleted', 'completed', 204, None):
      self.queue.state = bad
      self.assertEqual(self.run_tick(), 'unresolved')

  def test_lost_checkpoint_does_not_leak_diagnostics_or_claim_physical_erasure(self):
    import io, logging
    from contextlib import redirect_stderr, redirect_stdout
    def fail(*unused):
      raise OSError('fixture-specific diagnostic: '+self.item.storage_path)
    self.queue.checkpoint = fail
    buf = io.StringIO()
    with self.assertNoLogs(level=logging.DEBUG), redirect_stderr(buf), redirect_stdout(buf):
      self.assertEqual(self.run_tick(), 'unresolved')
    self.assertEqual(buf.getvalue(), '')
