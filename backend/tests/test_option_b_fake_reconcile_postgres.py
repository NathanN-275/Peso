"""Private synthetic data and loopback PostgreSQL 17 only, never hosted providers.

Requires BOTH PESO_OPTION_B_RECONCILE_NATIVE=1 and PESO_OPTION_B_PHASE1_NATIVE=1
and a brand-new cluster+database named peso_revocation_test on 127.0.0.1:<port>.
Never point this installation fixture at any existing database. Each case resets
only the newly installed candidate's synthetic manifest/receipt and work tables.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import unittest
from uuid import uuid4

import test_account_deletion_phase_one_postgres as phase1
import test_video_revocation_postgres as baseline
from option_b_reconcile_tick import Claim, run_one

SCHEMA = 'peso_reconcile_fixture'
CALLER = 'peso_reconcile_caller'
WITNESS = 'peso_reconcile_witness'
CANDIDATE = Path(__file__).resolve().parents[2] / 'supabase/candidates/20261223000300_fake_reconciliation.sql'
FACTS = ('version_bound', 'writer_quiescent', 'access_drained', 'inventory_verified')
F = lambda fn: f'{SCHEMA}.{fn}'


class RestrictedRepository:
  """A new transaction for each public SQL operation; never grants witness capabilities."""
  def __init__(self, case):
    self.case = case
  def seed_one(self):
    return self.case.rpc('seed_one')
  def claim_one(self, worker):
    rows = self.case.query(f'select * from {F("claim_one")}(%s)', (worker,), CALLER)
    return Claim(**rows[0]) if rows else None
  def begin_action(self, item, worker):
    return self.case.rpc('begin_action', item.item_id, worker, item.epoch)
  def checkpoint(self, item, worker):
    return self.case.rpc('checkpoint', item.item_id, worker, item.epoch)


@unittest.skipUnless(os.environ.get('PESO_OPTION_B_RECONCILE_NATIVE') == '1',
                     'Explicit disposable reconciliation PG17 opt-in required.')
class TestSyntheticWorkerPostgres(unittest.TestCase):
  connect = classmethod(baseline.VideoRevocationPostgresTest.connect.__func__)
  sql = baseline.VideoRevocationPostgresTest.sql

  @classmethod
  def setUpClass(cls):
    phase1.require_disposable_native(baseline.DATABASE_URL, os.environ)
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(baseline.DATABASE_URL, row_factory=dict_row, connect_timeout=3, autocommit=True) as c:
      if c.execute("select to_regclass('public.private_media_owners') is not null or "
                   "to_regnamespace('peso_reconcile_fixture') is not null as used").fetchone()['used']:
        raise RuntimeError('Fresh empty synthetic fixture required.')
    phase1.avatar.AvatarWritesPostgresTest.setUpClass.__func__(cls)
    with cls.connect(autocommit=True) as c:
      c.execute(phase1.CANDIDATE.read_text())
      c.execute(CANDIDATE.read_text())

  def setUp(self):
    # All these relations were created by setUpClass in a new disposable DB.
    # No CASCADE: unexpected dependencies must cause failure, not be truncated.
    with self.connect() as c:
      tables = [SCHEMA+'.evidence', SCHEMA+'.items']+[
          'public.account_deletion_'+n for n in ('observations','manifest','receipts')]
      c.execute('truncate '+','.join(tables))
    self.repo = RestrictedRepository(self)
    self.owner, self.attempt, self.w1, self.w2 = (uuid4() for _ in range(4))
    self.path = f'{self.owner}/source/{self.attempt}.mp4'
    self.sql('insert into public.private_media_owners(user_id) values (%s)', (self.owner,))
    # A historical source attempt, not a call to any Storage service. Same seeded
    # replica-only historical transaction as phase one, with actual CHECK constraints.
    with self.connect() as c:
      c.execute('set local session_replication_role=replica')
      c.execute("""insert into public.private_media_write_attempts(attempt_id,user_id,reservation_id,bucket,
                   storage_path,content_type,size_bytes) values (%s,%s,%s,'videos',%s,'video/mp4',100)""",
                (self.attempt,self.owner,uuid4(),self.path))
    self.receipt = self.query(phase1.ACCEPT, (self.owner,uuid4(),phase1.verifier()), 'service_role')[0]['receipt_id']
    self.assertTrue(self.repo.seed_one())
    self.assertFalse(self.repo.seed_one())
    self.i = self.sql(f'select item_id from {SCHEMA}.items')[0]['item_id']
    self.version = 'fixture-version-1'

  def query(self, stmt, values, role):
    assert role in (CALLER,WITNESS,'anon','authenticated','service_role')
    with self.connect() as c:
      c.execute('set local role '+role)
      return c.execute(stmt,values).fetchall()
  def rpc(self,name,*args,role=CALLER):
    assert name in ('seed_one','begin_action','checkpoint','observe','start_probe')
    marks=','.join(['%s']*len(args))
    return self.query(f'select {F(name)}({marks}) result',args,role)[0]['result']
  def observe(self, fact, *, ticket=None, **changes):
    vals = dict(item=self.i,owner=self.owner,receipt=self.receipt,ledger='source',attempt=self.attempt,
                provider='supabase',bucket='videos',path=self.path,version=self.version,fact=fact)
    vals.update(changes)
    args=tuple(vals.values()) if ticket is None else (*vals.values(),ticket)
    return self.rpc('observe', *args,role=WITNESS)
  def start_probe(self, claim):
    return self.rpc('start_probe', claim.item_id, claim.epoch, role=WITNESS)
  def confirm_absent(self, claim):
    ticket=self.start_probe(claim)
    self.assertIsNotNone(ticket)
    return self.observe('origin_absent_exact',ticket=ticket)
  def ready(self):
    for fact in FACTS:
      self.assertTrue(self.observe(fact),fact)
  def expire(self):
    self.sql(f"update {SCHEMA}.items set lease_until=clock_timestamp()-interval '1 second', "
             "available_at=clock_timestamp()-interval '1 second' where item_id=%s",(self.i,))
  def retry_now(self):
    self.sql(f"update {SCHEMA}.items set available_at=clock_timestamp()-interval '1 second' where item_id=%s",(self.i,))
  def receipt_unchanged(self):
    rows = self.sql('select * from public.account_deletion_receipts where receipt_id=%s',(self.receipt,))
    self.assertEqual(len(rows),1)
    self.assertEqual(rows[0]['user_id'],self.owner)
    self.assertFalse({'completed_at','erased_at','deletion_complete'}.intersection(rows[0]))
    self.assertEqual(self.sql('select count(*) n from public.account_deletion_manifest where receipt_id=%s',(self.receipt,))[0]['n'],1)

  def test_two_real_claimants_skip_locked_item_then_fence_late_worker(self):
    self.ready()
    with ThreadPoolExecutor(max_workers=1) as pool:
      with self.connect() as holder:
        holder.execute('set local role '+CALLER)
        first=Claim(**holder.execute(f'select * from {F("claim_one")}(%s)',(self.w1,)).fetchone())
        # The competing connection must not wait for this open transaction or see its item.
        self.assertIsNone(pool.submit(self.repo.claim_one, self.w2).result(timeout=2))
      self.assertIsNone(self.repo.claim_one(self.w2))
      self.assertEqual(self.repo.begin_action(first,self.w1),'dispatch')
      self.expire()
      successor=self.repo.claim_one(self.w2)
      self.assertEqual(successor.item_id,first.item_id)
      self.assertGreater(successor.epoch,first.epoch)
      self.assertEqual(self.repo.begin_action(first,self.w1),'stale')
      self.assertEqual(self.repo.checkpoint(first,self.w1),'stale')
      self.assertEqual(self.repo.begin_action(successor,self.w2),'recover')
      self.assertEqual(self.repo.checkpoint(successor,self.w2),'unresolved')
    self.receipt_unchanged()

  def test_no_intent_to_delete_without_all_prerequisites_and_immutable_version(self):
    claim=self.repo.claim_one(self.w1)
    self.assertIsNone(claim.object_version)
    self.assertEqual(self.repo.begin_action(claim,self.w1),'hold')
    self.assertTrue(self.observe('version_bound'))
    for key, wrong in (('version','fixture-v2'),('owner',uuid4()),('receipt',uuid4()),('item',uuid4()),
                       ('attempt',uuid4()),('ledger','generated'),('provider','other'),('bucket','other'),
                       ('path',self.path+'.other')):
      with self.subTest(key=key):
        self.assertFalse(self.observe('writer_quiescent',**{key:wrong}))
    self.assertFalse(self.observe('version_bound',version='fixture-v2'))
    self.assertEqual(self.repo.begin_action(claim,self.w1),'hold')
    self.receipt_unchanged()

  def test_weak_provider_answers_or_unordered_proof_do_not_verify_an_item(self):
    self.ready()
    claim=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(claim,self.w1),'dispatch')
    for raw in ('204','404','bulk_success','partial','unknown'):
      with self.subTest(raw=raw): self.assertFalse(self.observe(raw))
    self.observe('origin_absent_exact')  # absence alone is not positive item removal.
    self.assertEqual(self.repo.checkpoint(claim,self.w1),'unresolved')
    self.receipt_unchanged()

  def test_item_verification_requires_fresh_ordered_positive_independent_proof(self):
    self.ready(); claim=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(claim,self.w1),'dispatch')
    self.assertTrue(self.observe('individual_removed'))
    self.assertTrue(self.confirm_absent(claim))
    self.assertEqual(self.repo.checkpoint(claim,self.w1),'active_removal_verified')
    self.receipt_unchanged()

  def test_possible_backing_orphan_maps_only_to_provider_followup(self):
    self.ready(); claim=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(claim,self.w1),'dispatch')
    self.assertTrue(self.observe('possible_backing_orphan'))
    self.assertTrue(self.confirm_absent(claim))
    self.assertEqual(self.repo.checkpoint(claim,self.w1),'provider_followup_pending')
    self.receipt_unchanged()

  def test_current_lease_must_refresh_absence_after_worker_crash(self):
    self.ready(); old=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(old,self.w1),'dispatch')
    self.assertTrue(self.observe('individual_removed'))
    self.assertTrue(self.confirm_absent(old))
    self.expire()
    new=self.repo.claim_one(self.w2)
    self.assertEqual(self.repo.begin_action(new,self.w2),'recover')
    self.assertEqual(self.repo.checkpoint(new,self.w2),'unresolved')
    self.receipt_unchanged()

  def test_later_generation_change_refuses_older_positive_witness(self):
    self.ready(); claim=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(claim,self.w1),'dispatch')
    self.assertTrue(self.observe('individual_removed'))
    self.assertTrue(self.confirm_absent(claim))
    self.assertTrue(self.observe('generation_changed'))
    self.assertEqual(self.repo.checkpoint(claim,self.w1),'unresolved')
    self.receipt_unchanged()

  def test_worker_and_witness_cannot_manufacture_each_others_results(self):
    call=f'{F("observe")}(uuid,uuid,uuid,text,uuid,text,text,text,text,text,uuid)'
    claim=f'{F("claim_one")}(uuid)'
    for role,fn in [(CALLER,call),(WITNESS,claim),('anon',call),('authenticated',claim)]:
      with self.subTest(role=role, function=fn):
        self.assertFalse(self.sql('select has_function_privilege(%s,%s,%s) ok',(role,fn,'EXECUTE'))[0]['ok'])
    for role in (CALLER,WITNESS,'anon','authenticated'):
      self.assertFalse(self.sql("select has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE') ok",
                                (role,SCHEMA+'.items'))[0]['ok'])

  def test_integrated_fake_crash_and_exact_recovery_preserve_accepted_receipt(self):
    self.ready(); hits=[]
    case=self
    class Fake:
      def dispatch_exact(self, claim):
        hits.append(('dispatch',claim.item_id,claim.object_version))
        case.assertTrue(case.observe('individual_removed'))
        raise OSError('simulated outcome ambiguity')
      def recover_exact(self, claim):
        hits.append(('recover',claim.item_id,claim.object_version))
        case.assertTrue(case.confirm_absent(claim))
    fake=Fake()
    self.assertEqual(run_one(self.repo,fake,self.w1,cleanup_credit=False,intake_open=False),'budget_hold')
    self.assertFalse(hits)
    self.assertEqual(run_one(self.repo,fake,self.w1,cleanup_credit=True,intake_open=False),'unresolved')
    self.retry_now()
    self.assertEqual(run_one(self.repo,fake,self.w2,cleanup_credit=True,intake_open=False),'active_removal_verified')
    self.assertEqual(hits,[('dispatch',self.i,self.version),('recover',self.i,self.version)])
    self.receipt_unchanged()


  def test_probe_requires_prior_individual_result_and_cannot_cross_leases_or_replay(self):
    self.ready(); old=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(old,self.w1),'dispatch')
    self.assertIsNone(self.start_probe(old))
    self.assertTrue(self.observe('individual_removed'))
    ticket=self.start_probe(old)
    self.assertIsNotNone(ticket)
    self.expire(); new=self.repo.claim_one(self.w2)
    self.assertEqual(self.repo.begin_action(new,self.w2),'recover')
    self.assertFalse(self.observe('origin_absent_exact',ticket=ticket))
    current=self.start_probe(new)
    self.assertIsNotNone(current)
    self.assertTrue(self.observe('origin_absent_exact',ticket=current))
    self.assertFalse(self.observe('origin_absent_exact',ticket=current))
    self.assertEqual(self.repo.checkpoint(new,self.w2),'active_removal_verified')
    self.receipt_unchanged()

  def test_orphan_evidence_after_active_verification_reopens_the_item_not_the_account(self):
    self.ready(); first=self.repo.claim_one(self.w1)
    self.assertEqual(self.repo.begin_action(first,self.w1),'dispatch')
    self.assertTrue(self.observe('individual_removed'))
    self.assertTrue(self.confirm_absent(first))
    self.assertEqual(self.repo.checkpoint(first,self.w1),'active_removal_verified')
    self.assertTrue(self.observe('possible_backing_orphan'))
    self.retry_now()
    successor=self.repo.claim_one(self.w2)
    self.assertIsNotNone(successor)
    self.assertEqual(self.repo.begin_action(successor,self.w2),'recover')
    # A later active-store success is not independent proof of backing-storage cleanup.
    self.assertTrue(self.observe('individual_removed'))
    self.assertTrue(self.confirm_absent(successor))
    self.assertEqual(self.repo.checkpoint(successor,self.w2),'provider_followup_pending')
    self.receipt_unchanged()
