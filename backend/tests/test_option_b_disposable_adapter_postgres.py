"""Inactive adapter on a fresh, explicitly opted-in loopback PostgreSQL 17 only.

Set both PESO_OPTION_B_PHASE3_NATIVE=1 and PESO_OPTION_B_PHASE1_NATIVE=1; VIDEO_REVOCATION_TEST_DATABASE_URL must refer to
the dedicated peso_revocation_test database. Setup installs synthetic fixtures.
Run this suite on its own new DB; it installs the phase-one fixture itself.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
import os
import secrets
from pathlib import Path
import time
import unittest
from uuid import UUID, uuid4

import test_account_deletion_phase_one_postgres as phase1
import test_video_revocation_postgres as baseline
from option_b_disposable_adapter import DisposableDeletionRepository, FixtureUnavailable
from app.services.account_deletion_prototype import Binding, DeletionService, Rejected, Status, VerifiedOwner

CANDIDATE = Path(__file__).resolve().parents[2] / "supabase/candidates/20261223000200_disposable_option_b_adapter.sql"
ROLE = "peso_deletion_adapter_caller"
SCHEMA = "peso_deletion_fixture"


@unittest.skipUnless(os.environ.get("PESO_OPTION_B_PHASE3_NATIVE") == "1",
                     "Native adapter needs explicit local PG17 opt-in.")
class DisposableAdapterPostgresTest(unittest.TestCase):
  connect = classmethod(baseline.VideoRevocationPostgresTest.connect.__func__)
  sql = baseline.VideoRevocationPostgresTest.sql

  @classmethod
  def setUpClass(cls):
    # No socket opens until validating purpose, numeric loopback, explicit port and no libpq overrides.
    phase1.require_disposable_native(baseline.DATABASE_URL, os.environ)
    phase1.avatar.AvatarWritesPostgresTest.setUpClass.__func__(cls)
    with cls.connect(autocommit=True) as c:
      c.execute(phase1.CANDIDATE.read_text())
      c.execute(CANDIDATE.read_text())
    cls.repo = DisposableDeletionRepository(baseline.DATABASE_URL)

  def now(self):
    return self.sql("select clock_timestamp() as t")[0]["t"]

  def setUp(self):
    self.a, self.b = uuid4(), uuid4()
    for owner in (self.a, self.b):
      self.sql("insert into public.private_media_owners(user_id) values (%s)",(owner,))
      self.sql("""insert into public.private_media_grants(token_hash,user_id,session_id,resource_kind,
        resource_id,asset_kinds,expires_at) values (%s,%s,%s,'video',%s,array['playback'],clock_timestamp()+interval '5 minutes')""",
        (sha256(uuid4().bytes).hexdigest(),owner,uuid4(),uuid4()))
    self.service = DeletionService(self.repo,clock=self.now)

  def binding(self, owner=None):
    return Binding(owner or self.a,uuid4(),sha256(uuid4().bytes).hexdigest(),self.now())

  def state(self,owner):
    return self.sql("""select o.deleting_at, g.revoked_at,
      (select count(*) from public.account_deletion_receipts r where r.user_id=o.user_id) as receipts
      from public.private_media_owners o join public.private_media_grants g using (user_id)
      where o.user_id=%s""",(owner,))[0]

  def test_real_repository_persists_preparation_before_ack_and_after_connection_close(self):
    b=self.binding()
    self.assertIsNone(self.repo.find_preparation(b.verifier)); self.assertIsNone(self.repo.find_receipt(b.verifier))
    self.repo.save_preparation(b)
    # Another repository instance and an independent SQL connection prove durable readback.
    reader=type(self.repo)(baseline.DATABASE_URL)
    self.assertEqual(reader.find_preparation(b.verifier),b); self.assertIsNone(reader.find_receipt(b.verifier))
    row=self.sql(f"select user_id,request_id,status_verifier,issued_at from {SCHEMA}.preparations where request_id=%s",(b.request_id,))[0]
    self.assertEqual((row["user_id"],row["request_id"],row["status_verifier"],row["issued_at"]),
                     (b.owner_id,b.request_id,b.verifier,b.issued_at))
    self.assertEqual(self.state(self.a),dict(deleting_at=None,revoked_at=None,receipts=0))

  def test_service_confirms_only_exact_owner_and_recovers_pending_without_auth(self):
    owner=VerifiedOwner(self.a,self.now()); other=VerifiedOwner(self.b,self.now())
    p=self.service.prepare(owner); q=self.service.prepare(other)
    for wrong_owner,request,code in ((other,p.request_id,p.recovery_code),(owner,q.request_id,p.recovery_code),
                                      (owner,p.request_id,q.recovery_code)):
      with self.subTest(),self.assertRaises(Rejected):
        self.service.accept(wrong_owner,request,code,"DELETE")
    self.assertEqual(self.service.status(p.recovery_code),Status.NOT_CONFIRMED)
    self.assertEqual(self.service.accept(owner,p.request_id,p.recovery_code,"DELETE"),Status.ACCEPTED_PENDING)
    self.assertEqual(self.service.status(p.recovery_code),Status.ACCEPTED_PENDING)
    b=sha256(p.recovery_code.encode("ascii")).hexdigest()
    # Database verifier and public request ID are not recovery credentials.
    for invalid in (b,str(p.request_id),"",p.recovery_code+"="):
      self.assertEqual(self.service.status(invalid),Status.STATUS_UNAVAILABLE)
    self.assertEqual(self.service.status(q.recovery_code),Status.NOT_CONFIRMED)
    self.assertEqual(self.state(self.b),dict(deleting_at=None,revoked_at=None,receipts=0))
    self.assertEqual(self.state(self.a)["receipts"],1)
    self.assertNotIn(p.recovery_code,str(self.sql(f"select * from {SCHEMA}.preparations")))
    self.assertNotIn(p.recovery_code,str(self.sql("select * from public.account_deletion_receipts")))

  def test_wire_tuple_cannot_borrow_second_owner_or_skip_preparation(self):
    b=self.binding(); self.repo.save_preparation(b)
    fresh=self.binding(self.b)
    for owner,request,verifier in ((self.b,b.request_id,b.verifier),(self.a,uuid4(),b.verifier),
                                   (self.a,b.request_id,fresh.verifier),
                                   (fresh.owner_id,fresh.request_id,fresh.verifier)):
      with self.subTest(),self.assertRaises(FixtureUnavailable):
        self.repo.accept_receipt(owner,request,verifier,not_after=self.now()+timedelta(minutes=2))
    for owner in (self.a,self.b):
      self.assertEqual(self.state(owner),dict(deleting_at=None,revoked_at=None,receipts=0))

  def test_already_committed_receipt_replays_read_only_after_deadline(self):
    b=self.binding(); self.repo.save_preparation(b)
    self.repo.accept_receipt(b.owner_id,b.request_id,b.verifier,not_after=self.now()+timedelta(minutes=2))
    r=self.repo.find_receipt(b.verifier); self.assertIsNotNone(r); self.assertIsInstance(r.receipt_id,UUID)
    before=self.state(b.owner_id)
    self.assertIsNotNone(before["deleting_at"]); self.assertEqual(before["deleting_at"],before["revoked_at"])
    # Existing tuple must still be obtainable without any second fence/write.
    with ThreadPoolExecutor(max_workers=1) as pool, self.connect() as holder:
      holder.execute("select user_id from public.private_media_owners where user_id=%s for update",(self.a,))
      # A true replay can finish while another transaction still owns the fence lock.
      future=pool.submit(self.repo.accept_receipt,b.owner_id,b.request_id,b.verifier,
                         not_after=self.now()-timedelta(seconds=1))
      future.result(timeout=1.5)
    self.assertEqual(self.repo.find_receipt(b.verifier),r)
    self.assertEqual(self.state(b.owner_id),before)
    self.assertEqual(self.sql("select count(*) n from public.account_deletion_observations where receipt_id=%s",
                              (r.receipt_id,))[0]["n"],0)

  def test_wrong_duplicate_binding_does_not_overwrite_the_original(self):
    from dataclasses import replace
    b=self.binding(); self.repo.save_preparation(b)
    for changed in (replace(b,owner_id=self.b),replace(b,request_id=uuid4()),
                    replace(b,verifier=sha256(uuid4().bytes).hexdigest())):
      with self.subTest(),self.assertRaises(FixtureUnavailable): self.repo.save_preparation(changed)
    self.assertEqual(self.repo.find_preparation(b.verifier),b)
    self.assertEqual(self.sql(f"select count(*) n from {SCHEMA}.preparations where request_id=%s",(b.request_id,))[0]["n"],1)

  def restricted_accept(self, b, cutoff):
    with self.connect() as c:
      c.execute("set local role peso_deletion_adapter_caller")
      self.assertEqual(c.execute("select current_user as role").fetchone()["role"],ROLE)
      c.execute(f"select {SCHEMA}.accept_binding(%s,%s,%s,%s)",(b.owner_id,b.request_id,b.verifier,cutoff))

  def expiry_race(self, blockage, *, direct=False):
    b=self.binding(); self.repo.save_preparation(b)
    untouched=dict(deleting_at=None,revoked_at=None,receipts=0)
    with ThreadPoolExecutor(max_workers=1) as pool:
      with self.connect() as holder:
        if blockage=="owner":
          holder.execute("select user_id from public.private_media_owners where user_id=%s for update",(self.a,))
        elif blockage=="grants":
          # Owner fence reaches grant revocation; force a later transaction delay.
          holder.execute("select user_id from public.private_media_grants where user_id=%s for update",(self.a,))
        else:
          self.fail("Unknown synthetic lock")
        cutoff=holder.execute("select clock_timestamp() + interval '1 second' t").fetchone()["t"]
        end=time.monotonic()+1.7; blocker=holder.info.backend_pid
        if direct:
          future=pool.submit(self.restricted_accept,b,cutoff)
        else:
          future=pool.submit(self.repo.accept_receipt,b.owner_id,b.request_id,b.verifier,not_after=cutoff)
        # Observe a real independent PostgreSQL backend blocked by the holder; fail if none.
        while time.monotonic()<end:
          # Activity stats are cached per transaction; refresh so a newly connected waiter is visible.
          holder.execute("select pg_stat_clear_snapshot()")
          found=holder.execute("""select exists(select 1 from pg_stat_activity a where
              a.pid <> pg_backend_pid() and %s = any(pg_blocking_pids(a.pid))) as waiting""",(blocker,)).fetchone()["waiting"]
          if found: break
          if future.done(): self.fail("Adapter terminated without the controlled blocking wait")
          time.sleep(0.012)
        else: self.fail("No database lock wait observed")
        holder.execute("""select pg_sleep(greatest(0::double precision,
            extract(epoch from (%s::timestamptz - clock_timestamp()))::double precision) + 0.02)""",(cutoff,))
        self.assertGreaterEqual(holder.execute("select clock_timestamp() t").fetchone()["t"],cutoff)
      if direct:
        with self.assertRaises(self.psycopg.errors.InvalidParameterValue) as error:
          future.result(timeout=4)
        self.assertEqual((error.exception.sqlstate,error.exception.diag.message_primary),
                         ("22023","Confirmation expired."))
      else:
        with self.assertRaises(FixtureUnavailable): future.result(timeout=4)
    self.assertEqual(self.state(self.a),untouched)
    self.assertEqual(self.state(self.b),untouched)
    self.assertIsNone(self.repo.find_receipt(b.verifier))
    self.assertEqual(self.repo.find_preparation(b.verifier),b)

  def test_deadline_passes_while_waiting_for_owner_row_no_fence_or_receipt(self):
    self.expiry_race("owner")

  def test_deadline_passes_during_grant_revocation_rolls_back_entire_fence(self):
    self.expiry_race("grants")

  def test_caller_roles_cannot_mutate_storage_or_bypass_timed_rpc(self):
    fn=f"{SCHEMA}.accept_binding(uuid,uuid,text,timestamptz)"
    direct="public.accept_account_deletion(uuid,uuid,text)"
    roles=(ROLE,"anon","authenticated","unrelated_caller")
    privs=self.sql("select rolcanlogin,rolsuper,rolbypassrls from pg_roles where rolname=%s",(ROLE,))[0]
    self.assertFalse(any(privs.values()))
    for role in roles:
      with self.subTest(role=role):
        for table in (f"{SCHEMA}.preparations","public.account_deletion_receipts"):
          q=self.sql("""select has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
             or has_any_column_privilege(%s,%s,'SELECT,INSERT,UPDATE') as can""",(role,table,role,table))[0]
          self.assertFalse(q["can"])
        self.assertFalse(self.sql("select has_function_privilege(%s,%s,'EXECUTE') as can",(role,direct))[0]["can"])
        self.assertEqual(self.sql("select has_function_privilege(%s,%s,'EXECUTE') as can",(role,fn))[0]["can"],role==ROLE)
        with self.connect() as c:
          c.execute(self.psycopg.sql.SQL("SET LOCAL ROLE {}").format(self.psycopg.sql.Identifier(role)))
          with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):
            c.execute(f"delete from {SCHEMA}.preparations where false")

  def test_expired_or_excessive_deadline_never_starts_a_fence(self):
    b=self.binding(); self.repo.save_preparation(b); now=self.now()
    for deadline in (now-timedelta(seconds=1),now+timedelta(minutes=6)):
      with self.subTest(),self.assertRaises(FixtureUnavailable):
        self.repo.accept_receipt(b.owner_id,b.request_id,b.verifier,not_after=deadline)
    self.assertIsNone(self.repo.find_receipt(b.verifier))
    self.assertEqual(self.state(b.owner_id),dict(deleting_at=None,revoked_at=None,receipts=0))

  def test_expired_lookup_is_unavailable_even_after_historical_acceptance(self):
    # Historical synthetic records, never a clock override in the adapter.
    raw=secrets.token_urlsafe(32); v=sha256(raw.encode("ascii")).hexdigest(); req=uuid4()
    now=self.now(); issued=now-timedelta(hours=24,minutes=1); accepted=issued+timedelta(seconds=1)
    self.sql(f"insert into {SCHEMA}.preparations(user_id,request_id,status_verifier,issued_at) values(%s,%s,%s,%s)",
             (self.a,req,v,issued))
    self.sql("""insert into public.account_deletion_receipts(user_id,request_id,status_verifier,fenced_at,accepted_at)
      values (%s,%s,%s,%s,%s)""",(self.a,req,v,accepted,accepted))
    self.assertIsNone(self.repo.find_preparation(v)); self.assertIsNone(self.repo.find_receipt(v))
    self.assertEqual(self.service.status(raw),Status.STATUS_UNAVAILABLE)

  def test_restricted_role_gets_expiry_not_lock_timeout_after_observed_wait(self):
    self.expiry_race("grants",direct=True)
