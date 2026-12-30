"""Disposable acceptance of the Option B migrations. No Auth/Storage/provider calls.
Native tests require PESO_OPTION_B_PHASE1_NATIVE=1 and VIDEO_REVOCATION_TEST_DATABASE_URL
for a brand-new, dedicated PG17 on 127.0.0.1:PORT/peso_revocation_test. Supply no
libpq PG* environment overrides. There is no default database, DSN, or port.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
from urllib.parse import urlsplit
import threading
import unittest
from uuid import uuid4

import test_avatar_writes_postgres as avatar
import test_video_revocation_postgres as database

CANDIDATE = Path(__file__).resolve().parents[2] / 'supabase/migrations/20261223000100_account_deletion_phase_one.sql'
ACCEPT = 'select * from public.accept_account_deletion(%s,%s,%s)'
OBSERVE = 'select public.record_account_deletion_observation(%s,%s,%s,%s,%s)'
TABLES = ('account_deletion_receipts', 'account_deletion_manifest', 'account_deletion_observations')


def verifier():
  return sha256(uuid4().bytes).hexdigest()


class ReceiptContract:
  """These cases use SQL against actual tables, owner-fence triggers, roles and candidate RPCs."""

  def setUp(self):
    self.a, self.b, self.request, self.attempt = (uuid4() for _ in range(4))
    self.proof = verifier()
    for owner in (self.a, self.b):
      self.rows('insert into public.private_media_owners(user_id) values (%s)', (owner,))
      self.rows("""insert into public.private_media_grants(token_hash,user_id,session_id,resource_kind,
        resource_id,asset_kinds,expires_at) values (%s,%s,%s,'video',%s,array['playback'],now()+interval '5 minutes')""",
        (verifier(), owner, uuid4(), uuid4()))

  def accept(self, *, owner=None, request=None, proof=None, role='service_role'):
    return self.rows(ACCEPT, (owner or self.a, request or self.request, self.proof if proof is None else proof), role)[0]

  def state(self, owner):
    return self.rows("""select o.deleting_at,g.revoked_at,(select count(*) from public.account_deletion_receipts r
      where r.user_id=o.user_id) as receipts from public.private_media_owners o
      join public.private_media_grants g on g.user_id=o.user_id where o.user_id=%s""", (owner,))[0]

  def test_accept_and_exact_replay_atomically_close_only_this_account(self):
    first=self.accept(); again=self.accept()
    self.assertEqual(first['receipt_id'],again['receipt_id'])
    self.assertEqual((first['replayed'],again['replayed']), (False,True))
    state=self.state(self.a)
    self.assertEqual(state['receipts'],1); self.assertIsNotNone(state['deleting_at'])
    self.assertEqual(state['deleting_at'], state['revoked_at'])
    self.assertEqual(self.state(self.b),dict(deleting_at=None,revoked_at=None,receipts=0))
    for changed in (dict(request=uuid4()),dict(proof=verifier())):
      with self.subTest(**changed), self.assertRaises(self.db_error): self.accept(**changed)
    self.assertEqual(self.state(self.a),state)

  def test_preexisting_tombstone_is_adopted_without_resetting_its_time(self):
    before=self.rows('select * from public.begin_private_media_owner_deletion(%s)',(self.a,),'service_role')[0]
    self.assertIsNotNone(before['deleting_at']); self.assertEqual(self.state(self.a)['receipts'],0)
    rid=self.accept()['receipt_id']
    self.assertEqual(self.rows('select fenced_at from public.account_deletion_receipts where receipt_id=%s',(rid,))[0]['fenced_at'],before['deleting_at'])
    self.assertEqual(self.state(self.a)['revoked_at'],before['deleting_at'])

  def test_another_owner_cannot_reuse_request_or_verifier_to_adopt_existing_receipt(self):
    original=self.accept()
    for request,proof in ((self.request,verifier()),(uuid4(),self.proof)):
      with self.subTest(request=request),self.assertRaises(self.db_error) as failure:
        self.accept(owner=self.b,request=request,proof=proof)
      self.assertEqual(failure.exception.sqlstate,'22023')
      self.assertEqual(self.state(self.b),dict(deleting_at=None,revoked_at=None,receipts=0))
    self.assertEqual(self.accept()['receipt_id'],original['receipt_id'])

  def test_old_snapshot_is_refused_before_writing_a_fence(self):
    for level in ('REPEATABLE READ','SERIALIZABLE'):
      with self.subTest(level=level),self.assertRaises(self.db_error) as failure:
        with self.isolated_transaction(level) as execute:
          execute(ACCEPT,(self.a,self.request,self.proof))
      self.assertEqual(failure.exception.sqlstate,'25000')
      self.assertEqual(self.state(self.a),dict(deleting_at=None,revoked_at=None,receipts=0))

  def test_roles_cannot_impersonate_definer_or_modify_receipts_directly(self):
    api_roles=('service_role','anon','authenticated','unrelated_caller')
    for role in api_roles:
      with self.subTest(role=role):
        self.assertFalse(self.rows("select pg_has_role(%s,'peso_deletion_phase1','MEMBER') as can",(role,))[0]['can'])
        for table in TABLES:
          self.assertFalse(self.rows("""select has_table_privilege(%s,%s,'INSERT,UPDATE,DELETE,TRUNCATE')
            or has_any_column_privilege(%s,%s,'INSERT,UPDATE') as can""",
            (role,'public.'+table,role,'public.'+table))[0]['can'])
    caps=self.rows("""select rolcanlogin,rolsuper,rolbypassrls,rolinherit,rolcreaterole from pg_roles
      where rolname='peso_deletion_phase1'""")
    self.assertEqual(len(caps),1);self.assertFalse(any(caps[0].values()))

  def test_rejected_request_does_not_fence_owner_or_revoke_grant(self):
    for invalid in ('', 'A'*64, 'not-a-verifier'):
      with self.subTest(invalid=invalid),self.assertRaises(self.db_error): self.accept(proof=invalid)
    self.assertEqual(self.state(self.a),dict(deleting_at=None,revoked_at=None,receipts=0))

  def test_error_after_fencing_rolls_back_receipt_and_grant_revocation(self):
    # Disposable fixture-owned fault at receipt insertion. Never disable the owner fence.
    self.rows("""create function public.test_reject_receipt_insert() returns trigger language plpgsql
      as $$begin raise exception 'fixture write fault' using errcode='P0001'; end$$""")
    try:
      self.rows("""create trigger test_reject_receipt_insert before insert on public.account_deletion_receipts
        for each row execute function public.test_reject_receipt_insert()""")
      with self.assertRaises(self.db_error) as failure: self.accept()
      self.assertEqual(failure.exception.sqlstate,'P0001')
      self.assertEqual(self.state(self.a),dict(deleting_at=None,revoked_at=None,receipts=0))
    finally:
      self.rows('drop function public.test_reject_receipt_insert() cascade')
    self.assertFalse(self.accept()['replayed'])

  def test_client_roles_cannot_accept_read_verifiers_or_write_evidence(self):
    receipt=self.accept()['receipt_id']
    for role in ('anon','authenticated','unrelated_caller'):
      for sql,args in [(ACCEPT,(self.b,uuid4(),verifier())),
                       (OBSERVE,(self.a,receipt,'source',self.attempt,'writer_unverified'))]+[
                         (f'select * from public.{name} limit 1',()) for name in TABLES]:
        with self.subTest(role=role,statement=sql),self.assertRaises(self.db_error) as failure:
          self.rows(sql,args, role)
        self.assertEqual(failure.exception.sqlstate,'42501')
    self.assertIsNone(self.state(self.b)['deleting_at'])
    for table in TABLES:
      with self.subTest(table=table),self.assertRaises(self.db_error) as failure:
        self.rows(f'delete from public.{table} where false',role='service_role')
      self.assertEqual(failure.exception.sqlstate,'42501')

  def seed_history(self, owner, attempt):
    """Construct historical evidence, not current actor authority. All CHECKs stay active."""
    # Only fixture setup bypasses INSERT-time writer/admission triggers, in a single
    # privileged transaction. The candidate always runs after this setting expires.
    video=uuid4()
    bindings=dict(source=f'{owner}/source/{attempt}.mp4', generated=f'{owner}/thumbnails/{attempt}.jpg',
                  avatar=f'{owner}/avatar-{attempt}.jpg')
    with self.history_transaction() as put:
      put("""insert into public.private_media_write_attempts(attempt_id,user_id,reservation_id,bucket,
        storage_path,content_type,size_bytes) values(%s,%s,%s,'videos',%s,'video/mp4',100)""",
        (attempt,owner,uuid4(),bindings['source']))
      put("""insert into public.private_media_generated_writes(attempt_id,user_id,video_id,purpose,bucket,
        storage_path,source_path,content_type,size_bytes,max_user_bytes,max_global_bytes,state,created_at,observed_at)
        values(%s,%s,%s,'thumbnail_backfill','videos',%s,%s,'image/jpeg',100,1000,1000,'succeeded',now(),now())""",
        (attempt,owner,video,bindings['generated'],bindings['source']))
      put("""insert into public.private_media_avatar_writes(attempt_id,user_id,session_id,storage_path,size_bytes,
        content_sha256,max_user_bytes,max_global_bytes) values(%s,%s,%s,%s,10,%s,1000,1000)""",
        (attempt,owner,uuid4(),bindings['avatar'],verifier()))
      for purpose in ('playback','analyzed_export','archive'):
        output=uuid4(); target=f'{owner}/{purpose}/{output}'
        bindings[purpose]=target
        if purpose=='playback':
          put("""insert into public.private_media_generated_writes(attempt_id,user_id,video_id,purpose,
            bucket,storage_path,source_path,content_type,size_bytes,max_user_bytes,max_global_bytes,job_id,worker_id,attempt_count)
            values(%s,%s,%s,'playback','videos',%s,%s,'video/mp4',80,1000,1000,%s,'fixture-worker',1)""",
            (output,owner,video,target,bindings['source'],uuid4()))
        elif purpose=='analyzed_export':
          put("""insert into public.private_media_generated_writes(attempt_id,user_id,video_id,purpose,bucket,
            storage_path,source_path,content_type,size_bytes,max_user_bytes,max_global_bytes,analysis_id,
            analysis_model_version,analysis_snapshot_hash,variant)
            values(%s,%s,%s,'analyzed_export','videos',%s,%s,'video/mp4',80,1000,1000,%s,'fixture',%s,'pose')""",
            (output,owner,video,target,bindings['source'],uuid4(),verifier()))
        else:
          put("""insert into public.private_media_generated_writes(attempt_id,user_id,purpose,bucket,storage_path,
            content_type,size_bytes,max_user_bytes,max_global_bytes,archive_job_id,archive_attempt_count,
            archive_started_at,video_ids,member_snapshots,content_sha256)
            values(%s,%s,'archive','saved-lift-exports',%s,'application/zip',80,1000,1000,%s,1,now(),array[%s::uuid],'[]',%s)""",
            (output,owner,target,uuid4(),video,verifier()))
    return bindings

  def test_manifest_includes_all_three_ledgers_despite_same_attempt_id_and_no_provider_proof(self):
    paths=self.seed_history(self.a,self.attempt); self.seed_history(self.b,uuid4())
    rid=self.accept()['receipt_id']
    def read():
      return self.rows('select ledger,purpose,attempt_id,provider,bucket,storage_path from public.account_deletion_manifest where receipt_id=%s order by ledger,purpose',(rid,),'service_role')
    rows=read(); self.assertEqual(len(rows),6)
    paths['thumbnail_backfill']=paths.pop('generated')
    self.assertEqual({r['purpose']:r['storage_path'] for r in rows},paths)
    self.assertEqual({r['ledger'] for r in rows if r['attempt_id']==self.attempt},{'source','generated','avatar'})
    self.assertEqual({r['provider'] for r in rows},{'supabase'})
    self.assertEqual({r['purpose']:r['bucket'] for r in rows},dict(source='videos',thumbnail_backfill='videos',
      playback='videos',analyzed_export='videos',archive='saved-lift-exports',avatar='profile-avatars'))
    # Neither provider success nor the passage of time is deletion/settlement evidence.
    self.assertTrue(self.accept()['replayed']); self.assertEqual(read(),rows)
    for kind in ('settled','erased','verified_complete'):
      with self.subTest(kind=kind),self.assertRaises(self.db_error):
        self.rows(OBSERVE,(self.a,rid,'generated',self.attempt,kind),'service_role')

  def test_observation_replay_wrong_owner_and_untracked_attempt(self):
    self.seed_history(self.a,self.attempt); rid=self.accept()['receipt_id']
    for owner,attempt in ((self.b,self.attempt),(self.a,uuid4())):
      with self.subTest(owner=owner,attempt=attempt),self.assertRaises(self.db_error):
        self.rows(OBSERVE,(owner,rid,'source',attempt,'provider_uncertain'),'service_role')
    for _ in range(2):
      self.rows(OBSERVE,(self.a,rid,'source',self.attempt,'provider_uncertain'),'service_role')
    self.assertEqual(self.rows("""select count(*) as n from public.account_deletion_observations where
      receipt_id=%s and ledger='source' and attempt_id=%s and kind='provider_uncertain'""",(rid,self.attempt)),[{'n':1}])
    self.assertIsNone(self.state(self.b)['deleting_at'])


def require_disposable_native(url, environment):
  """Fail before psycopg import/connect; never print a DSN or environment values."""
  reason='Native Option B tests require an explicit disposable PostgreSQL 17 loopback URL, no libpq overrides.'
  if environment.get('PESO_OPTION_B_PHASE1_NATIVE')!='1' or not url or any(k.startswith('PG') for k in environment):
    raise RuntimeError(reason)
  try:
    parts=urlsplit(url)
    valid=(parts.scheme=='postgresql' and parts.hostname=='127.0.0.1' and parts.port is not None
      and parts.port>0 and parts.path=='/peso_revocation_test' and '?' not in url and '#' not in url
      and not any(ord(c)<32 or c.isspace() for c in url))
  except ValueError:
    valid=False
  if not valid: raise RuntimeError(reason)


@unittest.skipUnless(os.environ.get('PESO_OPTION_B_PHASE1_NATIVE')=='1',
                     'Native tests require the explicit PESO_OPTION_B_PHASE1_NATIVE=1 opt-in.')
class AccountDeletionPhaseOnePostgresTest(ReceiptContract,unittest.TestCase):
  connect=classmethod(database.VideoRevocationPostgresTest.connect.__func__)
  wait_blocked=database.VideoRevocationPostgresTest.wait_blocked
  sql=database.VideoRevocationPostgresTest.sql

  @classmethod
  def setUpClass(cls):
    require_disposable_native(database.DATABASE_URL,os.environ)
    avatar.AvatarWritesPostgresTest.setUpClass.__func__(cls)
    cls.db_error=cls.psycopg.Error
    with cls.connect(autocommit=True) as c:
      c.execute(CANDIDATE.read_text())
      cls.preexisting = uuid4()
      c.execute('select * from public.begin_private_media_owner_deletion(%s)', (cls.preexisting,))
      c.execute(CANDIDATE.with_name('20261224000100_account_deletion_option_b_settlement.sql').read_text())

      c.execute(CANDIDATE.with_name('20261228000100_private_media_auth_v2_200_0.sql').read_text())
      # Model client read grants absent from the minimal revocation fixture.
      c.execute("""
        alter table public.videos enable row level security;
        alter table public.analysis_results enable row level security;
        grant select on public.videos, public.analysis_results to authenticated;
        create policy fixture_video_owner on public.videos for select to authenticated using (user_id=auth.uid());
        create policy fixture_analysis_owner on public.analysis_results for select to authenticated
          using (exists (select 1 from public.videos v where v.id=video_id and v.user_id=auth.uid()));
      """)
      c.execute(CANDIDATE.with_name('20261228000200_account_access_lock.sql').read_text())

  def test_existing_client_identity_loses_direct_access_only_for_fenced_owner(self):
    for owner in (self.a, self.b):
      self.rows('insert into auth.users(id) values (%s)', (owner,))
      self.rows('insert into public.profiles(id) values (%s)', (owner,))
      self.rows("insert into storage.objects(bucket_id,name) values ('videos',%s)", (f'{owner}/clip.mp4',))
      video = database.VideoRevocationPostgresTest.video(self, owner)
      self.rows('insert into public.analysis_results(video_id) values (%s)', (video,))

    def visible(owner):
      with self.connect() as c:
        c.execute("set local role authenticated")
        c.execute("select set_config('request.jwt.claim.sub',%s,true)", (str(owner),))
        return [c.execute(f'select count(*) as n from {table}').fetchone()['n']
                for table in ('public.profiles', 'public.videos', 'public.analysis_results', 'storage.objects')]

    self.assertEqual(visible(self.a), [1, 1, 1, 1])
    self.accept()
    self.assertEqual(visible(self.a), [0, 0, 0, 0])
    self.assertEqual(visible(self.b), [1, 1, 1, 1])
    self.assertEqual(len(self.rows('select id from storage.objects where name=%s', (f'{self.a}/clip.mp4',), 'service_role')), 1)

  def test_fence_queues_each_bucket_before_storage_and_replays_without_duplicates(self):
    fence = 'select * from public.begin_private_media_owner_deletion(%s)'
    queue = """select reconciliation_id, bucket, status from public.account_deletion_reconciliation_queue
      where user_id=%s order by bucket"""
    self.assertEqual(len(self.rows(queue, (self.preexisting,), 'service_role')), 3)
    self.rows(fence, (self.a,), 'service_role')
    pending = self.rows(queue, (self.a,), 'service_role')
    self.assertEqual([row['bucket'] for row in pending], ['profile-avatars', 'saved-lift-exports', 'videos'])
    self.assertTrue(all(row['status'] == 'pending_orphan_reconciliation' for row in pending))
    self.assertEqual(self.rows(queue, (self.b,), 'service_role'), [])
    self.rows(fence, (self.a,), 'service_role')
    self.accept()
    self.assertEqual(self.rows(queue, (self.a,), 'service_role'), pending)
    retry = self.rows("select public.enqueue_account_deletion_reconciliation(%s, 'videos') as id",
                      (self.a,), 'service_role')
    self.assertEqual(retry[0]['id'], pending[-1]['reconciliation_id'])
    for role in ('anon', 'authenticated'):
      with self.assertRaises(self.db_error):
        self.rows(queue, (self.a,), role)

  def test_receipt_fence_queues_atomically(self):
    query = 'select bucket from public.account_deletion_reconciliation_queue where user_id=%s'
    with self.connect() as c:
      c.execute('set local role service_role')
      c.execute(ACCEPT, (self.a, self.request, self.proof))
      self.assertEqual(len(c.execute(query, (self.a,)).fetchall()), 3)
      c.rollback()
    self.assertEqual(self.rows(query, (self.a,)), [])
    self.assertIsNone(self.state(self.a)['deleting_at'])

  def test_settlement_requires_complete_immutable_evidence(self):
    self.seed_history(self.a, self.attempt)
    self.accept()
    for ledger in ('write_attempts', 'generated_writes', 'avatar_writes'):
      with self.subTest(ledger=ledger):
        update = f"""update public.private_media_{ledger} set settled_at=clock_timestamp(),
          settlement_kind=%s, provider_receipt_ref='fixture' where attempt_id=%s returning settlement_kind"""
        with self.assertRaises(self.db_error) as failure:
          self.rows(update, (None, self.attempt), 'service_role')
        self.assertEqual(failure.exception.sqlstate, '55000')
        result = self.rows(update, ('deleted_verified', self.attempt), 'service_role')
        self.assertEqual(result, [dict(settlement_kind='deleted_verified')])
        with self.assertRaises(self.db_error) as failure:
          self.rows(update, ('manual_disposition', self.attempt), 'service_role')
        self.assertEqual(failure.exception.sqlstate, '55000')

  def rows(self,query,args=(),role=None):
    with self.connect() as c:
      if role:
        self.assertIn(role,('service_role','anon','authenticated','unrelated_caller'))
        c.execute(self.psycopg.sql.SQL('set local role {}').format(self.psycopg.sql.Identifier(role)))
      c.execute("set local statement_timeout='6s'")
      result=c.execute(query,args)
      return result.fetchall() if result.description else []

  @contextmanager
  def isolated_transaction(self,level):
    self.assertIn(level,('REPEATABLE READ','SERIALIZABLE'))
    with self.connect() as c:
      c.execute('set transaction isolation level '+level)
      c.execute('set local role service_role')
      yield c.execute

  @contextmanager
  def history_transaction(self):
    with self.connect() as c:
      c.execute('set local session_replication_role=replica')
      yield c.execute

  def race(self, first, second):
    """Observe a real lock wait; never approximate a race with two serial connections."""
    with ThreadPoolExecutor(max_workers=1) as pool:
      with self.connect() as first_tx:
        first_tx.execute('set local role service_role')
        initial=first_tx.execute(*first).fetchone()
        ready=threading.Event(); waiter={}
        def wait_on_first():
          with self.connect() as c:
            c.execute("set local statement_timeout='8s'")
            c.execute('set local role service_role'); waiter['pid']=c.info.backend_pid; ready.set()
            return c.execute(*second).fetchone()
        future=pool.submit(wait_on_first)
        self.assertTrue(ready.wait(2)); self.wait_blocked(waiter['pid'],first_tx.info.backend_pid)
      return initial,future.result(timeout=8)

  def admission(self):
    # Synthetic reservation only: no Auth endpoint, storage bucket or provider call.
    self.rows('insert into auth.users(id) values(%s)',(self.a,))
    reservation=uuid4(); path=f'{self.a}/source/{reservation}.mp4'
    self.rows("""insert into public.upload_reservations(id,user_id,blob_path,file_name,content_type,requested_bytes,
      source_type,exercise_type,view_type,expires_at) values (%s,%s,%s,'fixture.mp4','video/mp4',100,
      'camera_roll','squat','side',now()+interval '5 minutes')""",(reservation,self.a,path),'service_role')
    return ('select * from public.admit_private_media_source_write(%s,%s,%s,%s,%s,%s,%s)',
      (self.attempt,self.a,reservation,'videos',path,'video/mp4',80))

  def test_two_connections_replay_same_owner_request_only_after_commit(self):
    call=(ACCEPT,(self.a,self.request,self.proof))
    original,replay=self.race(call,call)
    self.assertFalse(original['replayed']); self.assertTrue(replay['replayed'])
    self.assertEqual(replay['receipt_id'],original['receipt_id']); self.assertEqual(self.state(self.a)['receipts'],1)

  def test_committed_writer_before_fence_appears_in_waiting_receipt(self):
    unused,receipt=self.race(self.admission(),(ACCEPT,(self.a,self.request,self.proof)))
    self.assertEqual(self.rows('select ledger,attempt_id from public.account_deletion_manifest where receipt_id=%s',
      (receipt['receipt_id'],)),[{'ledger':'source','attempt_id':self.attempt}])

  def test_fence_before_waiting_writer_refuses_admission(self):
    writer=self.admission()
    with self.assertRaises(self.db_error) as failure:
      self.race((ACCEPT,(self.a,self.request,self.proof)),writer)
    self.assertEqual(failure.exception.sqlstate,'55000')
    self.assertEqual(self.state(self.a)['receipts'],1)
    self.assertEqual(self.rows('select attempt_id from public.private_media_write_attempts where user_id=%s',(self.a,)),[])
