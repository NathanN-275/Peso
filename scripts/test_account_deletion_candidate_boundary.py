"""Local phase-one SQL must not enter the already-reviewed online migration path."""
from pathlib import Path
import shutil
import tempfile
import unittest

import staging_migration_preview as preview


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "supabase/candidates/20261223000100_account_deletion_phase_one.sql"


class CandidateBoundaryTest(unittest.TestCase):
    def test_candidate_is_not_in_the_byte_verified_staging_catalog(self):
        self.assertTrue(CANDIDATE.is_file())
        catalog = preview.migration_bytes(ROOT)
        self.assertNotIn(CANDIDATE.name, catalog)
        self.assertNotIn(CANDIDATE.read_bytes(), catalog.values())

    def test_moving_candidate_into_migrations_requires_separate_review(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir()
            shutil.copyfile(ROOT / "config/web-mvp-migrations.json", root / "config/web-mvp-migrations.json")
            shutil.copytree(ROOT / "supabase/migrations", root / "supabase/migrations")
            shutil.copyfile(CANDIDATE, root / "supabase/migrations" / CANDIDATE.name)
            with self.assertRaisesRegex(preview.Blocked, "migration_directory_drift"):
                preview.migration_bytes(root)
