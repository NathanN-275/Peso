"""Release boundary: nothing in the running API may call this prototype yet."""
import ast
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = 'account_deletion_prototype'
CANDIDATE = ROOT / 'app/services' / (MODULE + '.py')


class TestPrototypeIsolation(unittest.TestCase):
  def test_no_api_module_or_route_imports_prototype(self):
    importers = []
    for path in sorted((ROOT / 'app').rglob('*.py')):
      if path == CANDIDATE:
        continue
      for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
          names = [alias.name for alias in node.names] + [getattr(node, 'module', '') or '']
          if any(MODULE in name.split('.') for name in names):
            importers.append(str(path.relative_to(ROOT)))
    self.assertEqual(importers, [])

  def test_import_needs_no_installed_provider_sdk_network_or_subprocess(self):
    # -I -S ignores environment/site packages; a fresh interpreter cannot inherit
    # an already imported app/ASGI router or provider client from the test runner.
    script = """
import sys
def offline(event, args):
  if event.startswith(('socket.', 'subprocess.')) or event == 'os.system':
    raise AssertionError('prototype must not open network/process resources')
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
from app.services.account_deletion_prototype import DeletionService
assert all(not (n == 'app.main' or n.startswith(('app.routes.', 'supabase', 'fastapi', 'psycopg')))
           for n in sys.modules)
"""
    subprocess.run([sys.executable, '-I', '-S', '-B', '-c', script, str(ROOT)],
                   check=True, capture_output=True, timeout=10)
