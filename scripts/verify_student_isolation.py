"""Exercise two-user database/storage ownership only on permanent peso-staging.

The owner credential is read from a protected local JSON file produced by
`supabase projects api-keys --project-ref iseqgaewjpjcxrndibep --output json`.
No credential or password is printed. Created users/objects are tracked and
cleaned in finally; unrelated staging data is never selected or changed.
"""
import argparse
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import urllib.error
import urllib.request
import uuid

PROJECT = 'iseqgaewjpjcxrndibep'
BASE = f'https://{PROJECT}.supabase.co'


def _sanitize_error(error: BaseException, secrets_to_redact: tuple[str, ...] = ()) -> str:
  message = str(error)
  for value in secrets_to_redact:
    if value:
      message = message.replace(value, '[redacted]')
  return f'{type(error).__name__}: {message}' if message else type(error).__name__


def main():
  with ExitStack() as local_files:
    report = run_verification(local_files)
  print(json.dumps(report))


def run_verification(local_files):
  parser = argparse.ArgumentParser(allow_abbrev=False)
  parser.add_argument('--keys-file', type=Path, required=True)
  parser.add_argument('--report', type=Path, required=True)
  parser.add_argument('--hold-file', type=Path,
                      help='Private 0600 session file; pause after creating users until stdin resumes cleanup.')
  args = parser.parse_args()
  keys = json.loads(args.keys_file.read_text())
  owner = next(k['api_key'] for k in keys if k.get('name') == 'service_role')
  anon = next(k['api_key'] for k in keys if k.get('name') == 'anon')
  for key, role in [(owner, 'service_role'), (anon, 'anon')]:
    claims = json.loads(base64.urlsafe_b64decode(key.split('.')[1] + '=='))
    if claims.get('ref') != PROJECT or claims.get('role') != role:
      raise RuntimeError('Refusing credentials outside the Student boundary.')

  def request(path, *, method='GET', token=None, body=None, binary=False, allow_error=False):
    key = anon if token else owner
    headers = {'apikey': key, 'Authorization': 'Bearer ' + (token or owner)}
    if body is not None:
      headers['Content-Type'] = 'video/mp4' if binary else 'application/json'
      data = body if binary else json.dumps(body).encode()
    else:
      data = None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
      with urllib.request.urlopen(req, timeout=25) as response:
        data = response.read()
        return response.status, json.loads(data) if data and response.headers.get('Content-Type','').startswith('application/json') else data
    except urllib.error.HTTPError as error:
      if allow_error:
        return error.code, None
      raise RuntimeError(f'Student isolation request failed: {method} {path.split("?")[0]} ({error.code})') from None

  def owned_storage_paths(bucket, user_id):
    paths = []

    def walk(prefix, depth):
      if depth > 8:
        raise RuntimeError('Test-user storage tree exceeded the cleanup depth limit.')
      _, items = request(f'/storage/v1/object/list/{bucket}', method='POST', body={
        'prefix': prefix, 'limit': 100, 'offset': 0,
      })
      if len(items) == 100:
        raise RuntimeError('Test-user storage tree exceeded the cleanup page limit.')
      for item in items:
        name = item.get('name')
        if not isinstance(name, str) or not name:
          continue
        path = f'{prefix}/{name}'
        metadata = item.get('metadata')
        is_folder = (not item.get('id') and
                     not (isinstance(metadata, dict) and any(
                       key in metadata for key in ('size', 'mimetype', 'mimeType', 'contentType', 'content_length')
                     )) and not Path(name).suffix)
        if is_folder:
          walk(path, depth + 1)
        else:
          paths.append(path)

    walk(user_id, 0)
    return paths

  users = []
  body_failed = False
  cleanup_errors = []
  run = uuid.uuid4().hex
  report = {'project': PROJECT, 'run': run, 'checks': [], 'cleanup': []}
  try:
    for suffix in ['a', 'b']:
      email = f'peso-student-{run}-{suffix}@example.test'
      password = secrets.token_urlsafe(32)
      _, user = request('/auth/v1/admin/users', method='POST', body={
        'email': email, 'password': password, 'email_confirm': True,
        'app_metadata': {'student_isolation_test': run},
      })
      record = {'id': user['id']}
      users.append(record)
      _, session = request('/auth/v1/token?grant_type=password', method='POST', body={'email': email, 'password': password})
      record['token'] = session['access_token']
      record['email'] = email
      record['password'] = password
    report['user_ids'] = [u['id'] for u in users]
    if args.hold_file:
      args.hold_file.parent.mkdir(parents=True, exist_ok=True)
      descriptor = os.open(args.hold_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
      # Register only after exclusive creation, before any private data is written.
      local_files.callback(args.hold_file.unlink, missing_ok=True)
      with os.fdopen(descriptor, 'w') as session_file:
        json.dump({'project': PROJECT, 'run': run, 'users': users}, session_file)
      print(json.dumps({'project': PROJECT, 'user_ids': report['user_ids'],
                        'hold_file': str(args.hold_file)}), flush=True)
      input('Press Enter after beta acceptance to run isolation checks and delete both users: ')
    for user, other in [(users[0], users[1]), (users[1], users[0])]:
      video_id = str(uuid.uuid4())
      object_path = f"{user['id']}/student-isolation-{run}.mp4"
      request('/rest/v1/videos', method='POST', body={
        'id': video_id, 'user_id': user['id'], 'storage_path': object_path,
        'source_type': 'camera_roll', 'exercise_type': 'squat', 'view_type': 'side', 'status': 'uploaded',
      })
      _, own = request(f'/rest/v1/videos?id=eq.{video_id}&select=id', token=user['token'])
      _, foreign = request(f'/rest/v1/videos?id=eq.{video_id}&select=id', token=other['token'])
      assert len(own) == 1 and foreign == [], 'Cross-owner database read was not isolated'
      status, _ = request(f'/rest/v1/videos?id=eq.{video_id}', method='PATCH', token=other['token'], body={'exercise_type': 'forbidden'}, allow_error=True)
      assert status in (200, 204, 401, 403), 'Unexpected database update response'
      _, saved = request(f'/rest/v1/videos?id=eq.{video_id}&select=exercise_type', token=user['token'])
      assert saved[0]['exercise_type'] == 'squat', 'Cross-owner database update succeeded'
      status, _ = request(f'/rest/v1/videos?id=eq.{video_id}', method='DELETE', token=other['token'], allow_error=True)
      assert status in (200, 204, 401, 403), 'Unexpected database delete response'
      _, saved = request(f'/rest/v1/videos?id=eq.{video_id}&select=id', token=user['token'])
      assert len(saved) == 1, 'Cross-owner database deletion succeeded'
      # Service seeds an owned opaque object; this is an RLS check, not media admission.
      request('/storage/v1/object/videos/' + object_path, method='POST', body=b'student-isolation-fixture', binary=True)
      status, data = request('/storage/v1/object/authenticated/videos/' + object_path, token=user['token'])
      assert status == 200 and data == b'student-isolation-fixture'
      status, _ = request('/storage/v1/object/authenticated/videos/' + object_path, token=other['token'], allow_error=True)
      assert status in (400, 401, 403, 404), 'Cross-owner storage read succeeded'
      status, _ = request('/storage/v1/object/videos', method='DELETE', token=other['token'], body={'prefixes': [object_path]}, allow_error=True)
      assert status in (200, 204, 401, 403), 'Unexpected storage delete response'
      status, _ = request('/storage/v1/object/authenticated/videos/' + object_path, token=user['token'])
      assert status == 200, 'Cross-owner storage deletion succeeded'
      report['checks'].append({'owner': user['id'], 'database_read_update_delete': 'isolated', 'storage_read_delete': 'isolated'})
  except BaseException:
    body_failed = True
    raise
  finally:
    redacted_values = tuple(
      value
      for value in (
        owner,
        anon,
        *(u.get('token', '') for u in users),
        *(u.get('password', '') for u in users),
        *(u.get('email', '') for u in users),
      )
      if value
    )
    # Storage objects do not cascade when auth users are deleted. The held
    # beta run may create source, playback, thumbnail, and export objects.
    for user in users:
      storage_removed = False
      sessions_revoked = False
      user_deleted = False
      reservations_removed = False
      rows_removed = False
      try:
        _, reservations = request(f"/rest/v1/upload_reservations?user_id=eq.{user['id']}&select=id")
        _, videos = request(f"/rest/v1/videos?user_id=eq.{user['id']}&select=id")
        for bucket in ['videos', 'saved-lift-exports', 'profile-avatars']:
          paths = owned_storage_paths(bucket, user['id'])
          if paths:
            request(f'/storage/v1/object/{bucket}', method='DELETE', body={'prefixes': paths})
          assert owned_storage_paths(bucket, user['id']) == [], 'Test user storage objects were not cleaned up'
        storage_removed = True
        if user.get('token'):
          request('/auth/v1/logout?scope=global', method='POST', token=user['token'])
        sessions_revoked = True
        request('/auth/v1/admin/users/' + user['id'], method='DELETE')
        status, _ = request('/auth/v1/admin/users/' + user['id'], allow_error=True)
        assert status == 404, 'Test Auth user was not deleted'
        user_deleted = True
        for reservation in reservations:
          request(f"/rest/v1/upload_reservations?id=eq.{reservation['id']}", method='DELETE')
        _, rows = request(f"/rest/v1/videos?user_id=eq.{user['id']}&select=id")
        assert rows == [], 'Test user rows were not cleaned up'
        for video in videos:
          for table in ['analysis_jobs', 'analysis_results']:
            _, related = request(f"/rest/v1/{table}?video_id=eq.{video['id']}&select=id")
            assert related == [], f'Test user {table} rows were not cleaned up'
        _, exports = request(f"/rest/v1/saved_lift_export_jobs?user_id=eq.{user['id']}&select=id")
        assert exports == [], 'Test user export jobs were not cleaned up'
        _, remaining_reservations = request(
          f"/rest/v1/upload_reservations?blob_path=like.{user['id']}/*&select=id"
        )
        assert remaining_reservations == [], 'Test user reservation rows were not cleaned up'
        reservations_removed = True
        rows_removed = True
        report['cleanup'].append({'user': user['id'], 'sessions_revoked': True,
                                  'user_deleted': True, 'rows_removed': True,
                                  'reservations_removed': True, 'storage_removed': True})
      except Exception as error:
        sanitized = _sanitize_error(error, redacted_values)
        cleanup_errors.append({'user': user['id'], 'error': sanitized})
        report['cleanup'].append({'user': user['id'], 'sessions_revoked': sessions_revoked,
                                  'user_deleted': user_deleted, 'rows_removed': rows_removed,
                                  'reservations_removed': reservations_removed,
                                  'storage_removed': storage_removed,
                                  'error': sanitized})
    if cleanup_errors:
      report['cleanup_errors'] = cleanup_errors
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2))
    args.report.chmod(0o600)
    if cleanup_errors and not body_failed:
      raise RuntimeError(f'Student isolation cleanup failed for {len(cleanup_errors)} user(s).')
  return report


if __name__ == '__main__':
  main()
