"""Offline single-connection contract test, not a PG17 race test.
Run: PESO_PGLITE_PACKAGE_ROOT=/absolute/path/to/@electric-sql/pglite python3 backend/tests/run_account_deletion_phase_one_pglite.py
Requires a separately supplied local @electric-sql/pglite v0.6.1, Node, and Python. Never installs a package.
"""
import sys,json,subprocess,re,unittest,contextlib,os
from pathlib import Path
from uuid import UUID,uuid4
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'backend/tests'))
import test_account_deletion_phase_one_postgres as test
m=root/'supabase/migrations'; f=root/'backend/tests/fixtures'
location=os.environ.get('PESO_PGLITE_PACKAGE_ROOT','')
if not location or not Path(location).is_absolute(): raise SystemExit('Supply absolute PESO_PGLITE_PACKAGE_ROOT for locally installed PGlite 0.6.1.')
metadata=Path(location)/'package.json'
package=json.loads(metadata.read_text())
if package.get('name')!='@electric-sql/pglite' or package.get('version')!='0.6.1': raise SystemExit('Expected @electric-sql/pglite 0.6.1.')
# Not linked to provider accounts or user databases. SQL/arguments travel over local stdin only.
bridge = r'''import { createRequire } from 'node:module';
import readline from 'node:readline';
const local=createRequire(process.argv[1]);
const {PGlite}=local('@electric-sql/pglite');
const {pgcrypto}=local('@electric-sql/pglite/contrib/pgcrypto');
const db=new PGlite({extensions:{pgcrypto}});
await db.waitReady;
for await(const line of readline.createInterface({input:process.stdin})) {
  try {
    const {script,sql,params}=JSON.parse(line);
    const result=script?await db.exec(script):await db.query(sql,params);
    console.log(JSON.stringify({rows:script?[]:result.rows}));
  } catch(e){ console.log(JSON.stringify({error:e.message,code:e.code,detail:e.detail,where:e.where})); }
}
await db.close();
'''
child=subprocess.Popen(['node','--input-type=module','-e',bridge,str(metadata)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
class Error(Exception):
  def __init__(self,d): self.sqlstate=d.get('code'); super().__init__(str(d))
def call(**kwargs):
  child.stdin.write(json.dumps(kwargs,default=str)+'\n');child.stdin.flush()
  answer=child.stdout.readline()
  if not answer: raise RuntimeError('in-memory engine exited')
  d=json.loads(answer)
  if 'error' in d: raise Error(d)
  return d['rows']
def query(q,a=()):
  i=iter(range(1,len(a)+1))
  rows=call(sql=re.sub('%s',lambda _:'$'+str(next(i)),q),params=a)
  return [{k:(UUID(v) if isinstance(v,str) and k in ('receipt_id','attempt_id') else v) for k,v in r.items()} for r in rows]
def script(s): return call(script=s)
pgver=query('show server_version')[0]['server_version']
print('PGlite in-memory engine version:',pgver,flush=True)
files=['security_database.sql','video_revocation_database.sql','private_media_grants_database.sql']
for name in files: script((f/name).read_text())
for name in ['20260713233319','20260805055143','202608170001','202609030001','202609210001','202609210002']:
 script(next(m.glob(name+'_*.sql')).read_text())
script('grant select, insert, update, delete on public.analysis_jobs to service_role')
for suffix in ['atomic_video_media_revocation','complete_video_media_deletion','queue_video_revocation_fence','archive_publication_fence','analysis_publication_fence','saved_lift_deletion_receipts','private_media_provider_session_decision','private_media_grants','private_media_logout_receipts','private_media_owner_deletion_fence','owner_upload_publication_fence','owner_analysis_admission','owner_archive_publication_fence','source_write_attempts','generated_media_write_attempts','analyzed_export_write_attempts','archive_write_attempts']:
 script(next(m.glob('*_'+suffix+'.sql')).read_text())
script((f/'profile_owner_database.sql').read_text())
for suffix in ['profile_infrastructure_repair','harden_video_upload_object_policy']:script(next(m.glob('*_'+suffix+'.sql')).read_text())
for verb in ('select','delete'):script(f"create policy fixture_video_{verb} on storage.objects for {verb} to authenticated using(bucket_id='videos' and (storage.foldername(name))[1]=auth.uid()::text)")
for suffix in ['owner_profile_storage_admission','avatar_write_attempts','intake_stop_reason']:script(next(m.glob('*_'+suffix+'.sql')).read_text())
class PGLiteContract(test.ReceiptContract,unittest.TestCase):
 db_error=Error
 def rows(self,q,a=(),role=None):
  script('begin')
  try:
   if role: script('set local role '+role)
   r=query(q,a);script('commit');return r
  except BaseException:script('rollback');raise
 @contextlib.contextmanager
 def isolated_transaction(self,level):
  assert level in ('REPEATABLE READ','SERIALIZABLE')
  script('begin isolation level '+level+'; set local role service_role')
  try:yield query
  except BaseException:script('rollback');raise
  else:script('commit')
 @contextlib.contextmanager
 def history_transaction(self):
  script('begin; set local session_replication_role=replica')
  try:yield query
  except BaseException:script('rollback');raise
  else:script('commit')
before=unittest.TestSuite([PGLiteContract('test_accept_and_exact_replay_atomically_close_only_this_account')])
baseline=unittest.TestResult();before.run(baseline)
assert len(baseline.errors)==1 and '42883' in baseline.errors[0][1],baseline.errors
print('RED on unchanged main: service-role receipt RPC missing (42883)',flush=True)
script(test.CANDIDATE.read_text())
result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(PGLiteContract))
child.stdin.close();child.wait();sys.exit(not result.wasSuccessful())
