"""Packaging boundary of the phase-four candidate; no app/provider service is started."""
from pathlib import Path
import subprocess
import sys
import unittest


BACKEND = Path(__file__).resolve().parents[1]
NAME = 'account_deletion_reauth_candidate'


class ReauthIsolationTest(unittest.TestCase):
  def test_no_running_backend_module_refers_to_candidate(self):
    for path in (BACKEND / 'app').rglob('*.py'):
      if path.name != NAME + '.py':
        self.assertNotIn(NAME, path.read_text(encoding='utf-8'), str(path.relative_to(BACKEND)))

  def test_clean_interpreter_can_load_validator_with_no_socket_or_provider(self):
    script = """
import sys
def offline(event, args):
  if event.startswith(('socket.', 'subprocess.')) or event == 'os.system':
    raise AssertionError('external operation')
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
from app.services.account_deletion_reauth_candidate import StepUpService
assert all(not n.startswith(('supabase', 'fastapi', 'psycopg', 'app.routes.', 'app.main'))
           for n in sys.modules)
"""
    subprocess.run([sys.executable,'-I','-S','-B','-c',script,str(BACKEND)],
                   check=True,capture_output=True,timeout=10)
