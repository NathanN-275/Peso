import base64
import json
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import verify_student_isolation


def _fake_jwt(role: str, ref: str = verify_student_isolation.PROJECT) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(json.dumps({"ref": ref, "role": role}).encode()).decode().rstrip("=")
    return f"{header}.{payload}.signature-{role}"


class _FakeHeaders:
    def __init__(self, content_type: str):
        self._content_type = content_type

    def get(self, name: str, default: str = "") -> str:
        if name.lower() == "content-type":
            return self._content_type
        return default


class _FakeResponse:
    def __init__(self, status: int, body: bytes, content_type: str = "application/json"):
        self.status = status
        self._body = body
        self.headers = _FakeHeaders(content_type)

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeSupabaseServer:
    def __init__(self, *, fail_cleanup_for=None, fail_delete_check_for=None, fail_body_check=False):
        self.fail_cleanup_for = fail_cleanup_for
        self.fail_delete_check_for = fail_delete_check_for
        self.fail_body_check = fail_body_check
        self.users = {}
        self.videos = {}
        self.objects = {}
        self.deleted_users = []
        self.logged_out_tokens = []
        self.cleanup_list_calls = []

    def _user_id_from_token(self, auth_header: str) -> str | None:
        token = auth_header.removeprefix("Bearer ")
        for uid, record in self.users.items():
            if record["token"] == token:
                return uid
        return None

    def _json_response(self, status: int, payload) -> _FakeResponse:
        return _FakeResponse(status, json.dumps(payload).encode(), "application/json")

    def urlopen(self, req, timeout=25):
        parsed = urlparse(req.full_url)
        path = parsed.path
        query = parse_qs(parsed.query)
        method = req.get_method()
        auth = req.get_header("Authorization") or ""
        body = json.loads(req.data.decode()) if req.data and req.get_header("Content-type") == "application/json" else req.data

        if path == "/auth/v1/admin/users" and method == "POST":
            uid = f"user-{len(self.users)}"
            self.users[uid] = {
                "id": uid,
                "email": body["email"],
                "password": body["password"],
                "token": f"secret-token-{uid}-value",
            }
            return self._json_response(200, {"id": uid})

        if path == "/auth/v1/token" and method == "POST":
            for uid, record in self.users.items():
                if record["email"] == body["email"]:
                    return self._json_response(200, {"access_token": record["token"]})
            raise AssertionError("Unknown user login")

        if path == "/auth/v1/logout" and method == "POST":
            self.logged_out_tokens.append(auth.removeprefix("Bearer "))
            return self._json_response(200, {})

        if path.startswith("/auth/v1/admin/users/"):
            uid = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.deleted_users.append(uid)
                if self.fail_delete_check_for != uid:
                    self.users.pop(uid, None)
                return self._json_response(200, {})
            if method == "GET":
                if uid in self.users:
                    return self._json_response(200, {"id": uid})
                raise verify_student_isolation.urllib.error.HTTPError(
                    req.full_url, 404, "Not Found", {}, None,
                )

        if path == "/rest/v1/videos" and method == "POST":
            self.videos[body["id"]] = dict(body)
            return self._json_response(201, [body])

        if path == "/rest/v1/videos" and method == "GET":
            if "id" in query:
                vid = query["id"][0].removeprefix("eq.")
                requester = self._user_id_from_token(auth)
                video = self.videos.get(vid)
                if video and video["user_id"] == requester:
                    if self.fail_body_check:
                        return self._json_response(200, [])
                    return self._json_response(200, [video])
                return self._json_response(200, [])
            if "user_id" in query:
                return self._json_response(200, [])

        if path == "/rest/v1/videos" and method in ("PATCH", "DELETE"):
            return _FakeResponse(204, b"")

        if path in (
            "/rest/v1/upload_reservations",
            "/rest/v1/analysis_jobs",
            "/rest/v1/analysis_results",
            "/rest/v1/saved_lift_export_jobs",
        ) and method == "GET":
            return self._json_response(200, [])

        if path.startswith("/storage/v1/object/list/") and method == "POST":
            bucket = path.rsplit("/", 1)[1]
            prefix = body["prefix"]
            if self.fail_cleanup_for is not None and prefix == self.fail_cleanup_for:
                self.cleanup_list_calls.append((bucket, prefix))
                user = self.users[prefix]
                raise RuntimeError(
                    f"storage outage for token={user['token']} password={user['password']} "
                    f"email={user['email']} key={auth.removeprefix('Bearer ')}"
                )
            self.cleanup_list_calls.append((bucket, prefix))
            items = []
            for (obj_bucket, obj_path) in list(self.objects):
                if obj_bucket == bucket and obj_path.startswith(prefix + "/"):
                    name = obj_path.removeprefix(prefix + "/")
                    items.append({"name": name, "id": obj_path, "metadata": {"size": 10}})
            return self._json_response(200, items)

        if path.startswith("/storage/v1/object/authenticated/") and method == "GET":
            rest = path.removeprefix("/storage/v1/object/authenticated/")
            bucket, obj_path = rest.split("/", 1)
            requester = self._user_id_from_token(auth)
            owner_id = obj_path.split("/", 1)[0]
            if requester == owner_id and (bucket, obj_path) in self.objects:
                return _FakeResponse(200, self.objects[(bucket, obj_path)], "video/mp4")
            raise verify_student_isolation.urllib.error.HTTPError(
                req.full_url, 403, "Forbidden", {}, None,
            )

        if path.startswith("/storage/v1/object/") and method == "POST":
            rest = path.removeprefix("/storage/v1/object/")
            bucket, obj_path = rest.split("/", 1)
            self.objects[(bucket, obj_path)] = body
            return self._json_response(200, {"Key": obj_path})

        if path.startswith("/storage/v1/object/") and method == "DELETE":
            bucket = path.rsplit("/", 1)[1]
            requester = self._user_id_from_token(auth)
            is_owner_key = auth.startswith("Bearer ") and requester is None
            for obj_path in body.get("prefixes", []):
                if is_owner_key or obj_path.split("/", 1)[0] == requester:
                    self.objects.pop((bucket, obj_path), None)
            return self._json_response(200, [])

        raise AssertionError(f"Unhandled fake request: {method} {path} {query}")


class VerifyStudentIsolationTests(unittest.TestCase):
    def _write_keys(self, directory: Path) -> tuple[Path, str, str]:
        owner = _fake_jwt("service_role")
        anon = _fake_jwt("anon")
        keys_path = directory / "keys.json"
        keys_path.write_text(json.dumps([
            {"name": "service_role", "api_key": owner},
            {"name": "anon", "api_key": anon},
        ]))
        return keys_path, owner, anon

    def test_rejects_abbreviated_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys_path, _, _ = self._write_keys(Path(tmp))
            report_path = Path(tmp) / "report.json"
            with (
                patch.object(sys, "argv", ["verify_student_isolation.py", "--keys", str(keys_path), "--rep", str(report_path)]),
                patch.object(verify_student_isolation.urllib.request, "urlopen") as urlopen,
                redirect_stderr(StringIO()),
            ):
                with self.assertRaises(SystemExit) as ctx:
                    verify_student_isolation.main()
            self.assertEqual(ctx.exception.code, 2)
            urlopen.assert_not_called()
            self.assertFalse(report_path.exists())

    def test_happy_path_cleans_both_users_and_writes_private_report(self):
        server = _FakeSupabaseServer()
        with tempfile.TemporaryDirectory() as tmp:
            keys_path, _, _ = self._write_keys(Path(tmp))
            report_path = Path(tmp) / "report.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py",
                    "--keys-file", str(keys_path),
                    "--report", str(report_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                redirect_stdout(StringIO()),
            ):
                verify_student_isolation.main()

            self.assertEqual(stat.S_IMODE(report_path.stat().st_mode), 0o600)
            report = json.loads(report_path.read_text())
            self.assertEqual(server.deleted_users, ["user-0", "user-1"])
            self.assertEqual(server.objects, {})
            self.assertNotIn("cleanup_errors", report)
            self.assertEqual(len(report["cleanup"]), 2)
            for item in report["cleanup"]:
                self.assertTrue(item["storage_removed"])
                self.assertTrue(item["sessions_revoked"])
                self.assertTrue(item["user_deleted"])
                self.assertTrue(item["reservations_removed"])
                self.assertTrue(item["rows_removed"])

    def test_report_failure_still_removes_held_session_file(self):
        server = _FakeSupabaseServer()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys_path, _, _ = self._write_keys(root)
            # A directory is not a writable receipt file.
            report_path = root / "report.json"
            report_path.mkdir()
            hold_path = root / "hold.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py", "--keys-file", str(keys_path),
                    "--report", str(report_path), "--hold-file", str(hold_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                patch("builtins.input", return_value=""),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaises(IsADirectoryError):
                    verify_student_isolation.main()
            self.assertFalse(hold_path.exists())
            self.assertEqual(server.deleted_users, ["user-0", "user-1"])

    def test_partial_hold_write_is_removed_and_failure_is_reported(self):
        server = _FakeSupabaseServer()

        def interrupted_write(payload, stream):
            stream.write("{")
            raise OSError("fixture session write failed")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys_path, _, _ = self._write_keys(root)
            hold_path, report_path = root / "hold.json", root / "report.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py", "--keys-file", str(keys_path),
                    "--report", str(report_path), "--hold-file", str(hold_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                patch.object(verify_student_isolation.json, "dump", side_effect=interrupted_write),
            ):
                with self.assertRaisesRegex(OSError, "fixture session write failed"):
                    verify_student_isolation.main()
            self.assertFalse(hold_path.exists())
            self.assertEqual(server.deleted_users, ["user-0", "user-1"])
            self.assertEqual(len(json.loads(report_path.read_text())["cleanup"]), 2)

    def test_existing_hold_file_is_not_owned_or_removed(self):
        server = _FakeSupabaseServer()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys_path, _, _ = self._write_keys(root)
            hold_path, report_path = root / "hold.json", root / "report.json"
            hold_path.write_text("existing fixture")
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py", "--keys-file", str(keys_path),
                    "--report", str(report_path), "--hold-file", str(hold_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
            ):
                with self.assertRaises(FileExistsError):
                    verify_student_isolation.main()
            self.assertEqual(hold_path.read_text(), "existing fixture")
            self.assertEqual(len(json.loads(report_path.read_text())["cleanup"]), 2)

    def test_cleanup_failure_for_first_user_still_cleans_second_writes_sanitized_report_and_raises(self):
        server = _FakeSupabaseServer(fail_cleanup_for="user-0")
        with tempfile.TemporaryDirectory() as tmp:
            keys_path, owner, anon = self._write_keys(Path(tmp))
            report_path = Path(tmp) / "report.json"
            hold_path = Path(tmp) / "hold.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py",
                    "--keys-file", str(keys_path),
                    "--report", str(report_path),
                    "--hold-file", str(hold_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                patch("builtins.input", return_value=""),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(RuntimeError, "cleanup failed for 1 user"):
                    verify_student_isolation.main()

            self.assertFalse(hold_path.exists())
            self.assertEqual(stat.S_IMODE(report_path.stat().st_mode), 0o600)
            self.assertEqual(server.deleted_users, ["user-1"])
            raw_report = report_path.read_text()
            self.assertNotIn("secret-token-user-0-value", raw_report)
            self.assertNotIn("secret-token-user-1-value", raw_report)
            self.assertNotIn(owner, raw_report)
            self.assertNotIn(anon, raw_report)
            self.assertNotIn("@example.test", raw_report)
            report = json.loads(raw_report)
            self.assertEqual(len(report["cleanup"]), 2)
            first, second = report["cleanup"]
            self.assertEqual(first["user"], "user-0")
            self.assertFalse(first["storage_removed"])
            self.assertFalse(first["user_deleted"])
            self.assertIn("[redacted]", first["error"])
            self.assertEqual(second, {
                "user": "user-1",
                "sessions_revoked": True,
                "user_deleted": True,
                "rows_removed": True,
                "reservations_removed": True,
                "storage_removed": True,
            })
            self.assertEqual(len(report["cleanup_errors"]), 1)
            self.assertEqual(report["cleanup_errors"][0]["user"], "user-0")

    def test_delete_assertion_failure_tracks_partial_progress_and_cleans_second_user(self):
        server = _FakeSupabaseServer(fail_delete_check_for="user-0")
        with tempfile.TemporaryDirectory() as tmp:
            keys_path, _, _ = self._write_keys(Path(tmp))
            report_path = Path(tmp) / "report.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py",
                    "--keys-file", str(keys_path),
                    "--report", str(report_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(RuntimeError, "cleanup failed for 1 user"):
                    verify_student_isolation.main()

            report = json.loads(report_path.read_text())
            first, second = report["cleanup"]
            self.assertTrue(first["storage_removed"])
            self.assertTrue(first["sessions_revoked"])
            self.assertFalse(first["user_deleted"])
            self.assertFalse(first["reservations_removed"])
            self.assertFalse(first["rows_removed"])
            self.assertIn("Test Auth user was not deleted", first["error"])
            self.assertTrue(second["user_deleted"])
            self.assertEqual(server.deleted_users, ["user-0", "user-1"])

    def test_body_failure_plus_cleanup_failure_preserves_original_error_and_writes_report(self):
        server = _FakeSupabaseServer(fail_cleanup_for="user-0", fail_body_check=True)
        with tempfile.TemporaryDirectory() as tmp:
            keys_path, _, _ = self._write_keys(Path(tmp))
            report_path = Path(tmp) / "report.json"
            with (
                patch.object(sys, "argv", [
                    "verify_student_isolation.py",
                    "--keys-file", str(keys_path),
                    "--report", str(report_path),
                ]),
                patch.object(verify_student_isolation.urllib.request, "urlopen", side_effect=server.urlopen),
                redirect_stdout(StringIO()),
            ):
                with self.assertRaisesRegex(AssertionError, "Cross-owner database read was not isolated"):
                    verify_student_isolation.main()

            self.assertEqual(server.deleted_users, ["user-1"])
            report = json.loads(report_path.read_text())
            self.assertEqual(len(report["cleanup_errors"]), 1)
            self.assertEqual(report["cleanup"][0]["user"], "user-0")
            self.assertTrue(report["cleanup"][1]["user_deleted"])


if __name__ == "__main__":
    unittest.main()
