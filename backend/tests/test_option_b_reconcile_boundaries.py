"""Packaging guard for the fake-only, unregistered reconciliation slice."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SQL = ROOT / 'supabase/candidates/20261223000300_fake_reconciliation.sql'
WORKER = ROOT / 'backend/tests/option_b_reconcile_tick.py'


class ReconcileIsolation(unittest.TestCase):
  def test_candidate_outside_unchanged_active_catalog(self):
    self.assertTrue(SQL.is_file())
    shipped = list((ROOT / 'supabase/migrations').glob('*.sql'))
    self.assertEqual(len(shipped), 52)
    self.assertFalse(any(p.read_bytes() == SQL.read_bytes() for p in shipped))

  def test_no_dynamic_real_providers_or_network_modules_in_fixture(self):
    tree = ast.parse(WORKER.read_text())
    for n in ast.walk(tree):
      if isinstance(n, ast.ImportFrom):
        self.assertIn(n.module, {'__future__','dataclasses','typing','uuid'})
      elif isinstance(n, ast.Import):
        self.fail('Unexpected module dependency on fake-only tick')
      elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
        self.assertNotIn(n.func.id, {'eval','exec','__import__','open'})

  def test_no_production_import_schedule_or_route(self):
    folders = ('backend/app','.github/workflows','supabase/migrations')
    for folder in folders:
      for p in (ROOT / folder).rglob('*'):
        if p.suffix in {'.py','.yaml','.yml','.sql'}:
          text = p.read_text()
          self.assertNotIn('option_b_reconcile_tick', text, p)
          self.assertNotIn('peso_reconcile_fixture', text, p)
