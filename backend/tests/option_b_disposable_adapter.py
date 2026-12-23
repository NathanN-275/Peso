"""Opt-in adapter for brand-new disposable local PG17 tests. Never import from app code."""
from __future__ import annotations

import os
from urllib.parse import unquote, urlsplit

from app.services.account_deletion_prototype import Binding, Receipt


class FixtureUnavailable(Exception):
  """Fixed message only: never return a DSN, raw SQL error, row, or verifier."""


def _settings(dsn):
  if os.environ.get('PESO_OPTION_B_PHASE3_NATIVE') != '1' or any(k.startswith('PG') for k in os.environ):
    raise FixtureUnavailable('Dedicated local fixture required.')
  if type(dsn) is not str or any(ch.isspace() or ord(ch) < 32 for ch in dsn) or '?' in dsn or '#' in dsn:
    raise FixtureUnavailable('Dedicated local fixture required.')
  try:
    p = urlsplit(dsn)
    if (p.scheme == 'postgresql' and p.hostname == '127.0.0.1' and p.port and
        p.path == '/peso_revocation_test'):
      # Reconstruct connection fields, never reinterpret the raw URI with libpq.
      settings = dict(host='127.0.0.1', hostaddr='127.0.0.1', port=p.port,
                      dbname='peso_revocation_test', sslmode='disable', connect_timeout=3,
                      application_name='peso_option_b_disposable')
      if p.username is not None:
        settings['user'] = unquote(p.username)
      if p.password is not None:
        settings['password'] = unquote(p.password)
      return settings
  except (ValueError, TypeError, UnicodeError):
    pass
  raise FixtureUnavailable('Dedicated local fixture required.')


class DisposableDeletionRepository:
  """Test double backed by actual disposable Postgres. No default DSN or connection pool."""
  def __init__(self, dsn):
    _settings(dsn)
    self._dsn = dsn

  def _execute(self, sql, args, *, readonly=False):
    settings = _settings(self._dsn)
    try:
      import psycopg
      from psycopg.rows import dict_row
      # Each call is its OWN connection/transaction, including readback after
      # an uncertain result. Never read an uncommitted receipt from a shared txn.
      with psycopg.connect(**settings, row_factory=dict_row) as c:
        if readonly:
          c.execute('set transaction isolation level read committed read only')
        else:
          c.execute('set transaction isolation level read committed read write')
        c.execute('set local role peso_deletion_adapter_caller')
        c.execute("set local statement_timeout = '5s'")
        identity = c.execute("""select current_database() as db, current_user as role,
          current_setting('server_version_num')::integer as version, pg_is_in_recovery() as standby""").fetchone()
        if (identity['db'] != 'peso_revocation_test' or identity['role'] != 'peso_deletion_adapter_caller'
            or not 170000 <= identity['version'] < 180000 or identity['standby']):
          raise FixtureUnavailable('Dedicated local fixture required.')
        rows = c.execute(sql, args).fetchall()
      return rows  # context manager has committed or raised before this line
    except Exception:
      # Exit except before raising so the original database exception/DSN
      # is not retained in a user-visible exception chain.
      pass
    raise FixtureUnavailable('Local receipt operation unavailable.')

  def save_preparation(self, binding: Binding) -> None:
    self._execute('select peso_deletion_fixture.prepare_binding(%s,%s,%s,%s)',
                  (binding.owner_id, binding.request_id, binding.verifier, binding.issued_at))

  def find_preparation(self, verifier: str) -> Binding | None:
    rows = self._execute('select * from peso_deletion_fixture.read_binding(%s)', (verifier,), readonly=True)
    if not rows:
      return None
    if len(rows) != 1:
      raise FixtureUnavailable('Local receipt operation unavailable.')
    r = rows[0]
    return Binding(r['user_id'], r['request_id'], r['status_verifier'], r['issued_at'])

  def accept_receipt(self, owner_id, request_id, verifier, *, not_after) -> None:
    self._execute('select peso_deletion_fixture.accept_binding(%s,%s,%s,%s)',
                  (owner_id, request_id, verifier, not_after))

  def find_receipt(self, verifier: str) -> Receipt | None:
    rows = self._execute('select * from peso_deletion_fixture.read_receipt(%s)', (verifier,), readonly=True)
    if not rows:
      return None
    if len(rows) != 1:
      raise FixtureUnavailable('Local receipt operation unavailable.')
    r = rows[0]
    return Receipt(r['user_id'],r['request_id'],r['status_verifier'],r['receipt_id'],r['accepted_at'])
