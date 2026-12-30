"""Environment and shipping boundaries, without opening even a local database."""
import ast
from pathlib import Path
import unittest
from unittest.mock import patch
import os
import sys

from option_b_disposable_adapter import DisposableDeletionRepository, FixtureUnavailable


ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = '20261223000200_disposable_option_b_adapter.sql'


class TestFixtureBoundary(unittest.TestCase):
  def test_missing_opt_in_or_ambient_libpq_configuration_cannot_connect(self):
    local = 'postgresql://127.0.0.1:54320/peso_revocation_test'
    for env in ({}, {'PESO_OPTION_B_PHASE3_NATIVE':'0'},
                {'PESO_OPTION_B_PHASE3_NATIVE':'1','PGSERVICE':'other'},
                {'PESO_OPTION_B_PHASE3_NATIVE':'1','PGHOSTADDR':'127.0.0.2'}):
      with self.subTest(env=list(env)),patch.dict(os.environ,env,clear=True),self.assertRaises(FixtureUnavailable):
        DisposableDeletionRepository(local)

  def test_only_an_explicit_dedicated_loopback_database_is_accepted(self):
    with patch.dict(os.environ,{'PESO_OPTION_B_PHASE3_NATIVE':'1'},clear=True):
      good = 'postgresql://127.0.0.1:54320/peso_revocation_test'
      DisposableDeletionRepository(good)  # no connection during construction
      for bad in (None,'',good.replace('127.0.0.1','localhost'),good.replace('127.0.0.1','192.0.2.1'),
                  good.replace(':54320',''),good.replace('peso_revocation_test','postgres'),good+'?x=1',good+'#x',
                  'postgresql://127.0.0.1:999999/peso_revocation_test'):
        with self.subTest(dsn=bad),self.assertRaises(FixtureUnavailable): DisposableDeletionRepository(bad)

  def test_adapter_error_does_not_include_driver_details_or_credentials(self):
    class BadDriver:
      @staticmethod
      def connect(**kwargs): raise RuntimeError('sensitive-internal-driver-text')
    class FakeRows: dict_row = None
    with patch.dict(os.environ,{'PESO_OPTION_B_PHASE3_NATIVE':'1'},clear=True),patch.dict(
        sys.modules,{'psycopg':BadDriver,'psycopg.rows':FakeRows}):
      repo=DisposableDeletionRepository('postgresql://fixture@127.0.0.1:54320/peso_revocation_test')
      with self.assertRaises(FixtureUnavailable) as raised: repo.find_receipt('synthetic-verifier')
    self.assertIsNone(raised.exception.__context__)
    self.assertEqual(str(raised.exception),'Local receipt operation unavailable.')

  def test_running_app_cannot_import_fixture_adapter_and_catalog_excludes_candidate(self):
    for path in (ROOT/'backend/app').rglob('*.py'):
      for n in ast.walk(ast.parse(path.read_text(encoding='utf8'))):
        if isinstance(n,(ast.Import,ast.ImportFrom)):
          names=[getattr(n,'module','') or ''] + [a.name for a in n.names]
          self.assertFalse(any('option_b_disposable_adapter' in name for name in names),path.name)
    self.assertTrue((ROOT/'supabase/candidates'/CANDIDATE).is_file())
    self.assertFalse((ROOT/'supabase/migrations'/CANDIDATE).exists())
