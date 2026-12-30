"""Regression tests for the health-only recovery image. No Docker access required."""
import io
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest

from check_rehearsal_package import APP_FILES, check_files, check_image, check_recipe, command, write_context


class RehearsalPackage(unittest.TestCase):
    def test_recipe(self):
        check_recipe()

    def test_only_health_command_is_accepted(self):
        config = dict(User="10001:10001", WorkingDir="/app", Entrypoint=None, Cmd=command())
        check_image(config)
        for key, value in (("User", "root"), ("Entrypoint", ["sh"]), ("WorkingDir", "/"),
                           ("Cmd", ["python", "-m", "app.jobs.analysis_worker"]),
                           ("Cmd", ["python", "-m", "uvicorn", "app.main:app"]), ("Cmd", None)):
            with self.subTest(key=key, value=value), self.assertRaises(SystemExit):
                check_image({**config, key: value})

    def test_unexpected_or_missing_modules_are_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in APP_FILES:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).touch()
            check_files(root)
            for name in ("app/_product_api.py", "app/jobs/analysis_worker.py", ".env"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                with self.subTest(name=name), self.assertRaises(SystemExit):
                    check_files(root)
                path.unlink()
            (root / "app/staging_origin.py").unlink()
            with self.assertRaises(SystemExit):
                check_files(root)

    def test_build_context_is_reproducible_and_excludes_unrelated_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wanted = {"Dockerfile.rehearsal", "Dockerfile.rehearsal.dockerignore",
                      "backend/requirements-rehearsal.txt"} | {"backend/" + name for name in APP_FILES}
            for name in wanted | {".env", "backend/app/_product_api.py", "backend/app/services/.env"}:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            first = io.BytesIO()
            write_context(root, first)
            (root / ".env").write_text("changed")
            second = io.BytesIO()
            write_context(root, second)
            self.assertEqual(first.getvalue(), second.getvalue())
            first.seek(0)
            with tarfile.open(fileobj=first, mode="r:gz") as tar:
                self.assertEqual(tar.getnames(), sorted(wanted))
                for entry in tar:
                    self.assertTrue(entry.isfile())
                    self.assertEqual(tar.extractfile(entry).read(), entry.name.encode())

    def test_context_rejects_missing_files_and_symlinks_before_output(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in APP_FILES:
                path = root / "backend" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for name in ("Dockerfile.rehearsal", "Dockerfile.rehearsal.dockerignore"):
                (root / name).touch()
            requirements = root / "backend/requirements-rehearsal.txt"
            output = io.BytesIO()
            for case in ("missing", "linked file", "linked directory"):
                if case == "linked file":
                    requirements.symlink_to(root / "Dockerfile.rehearsal")
                if case == "linked directory":
                    requirements.unlink()
                    requirements.touch()
                    (root / "backend").rename(root / "moved")
                    (root / "backend").symlink_to(root / "moved", target_is_directory=True)
                with self.subTest(case=case), self.assertRaises(SystemExit):
                    write_context(root, output)
                self.assertEqual(output.getvalue(), b"")
