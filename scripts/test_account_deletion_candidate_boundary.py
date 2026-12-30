"""The reviewed chain excludes disposable SQL even under a renamed file."""
from pathlib import Path
import shutil
import tempfile
import unittest

import staging_migration_preview as preview


ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / "supabase/candidates/20261223000200_disposable_option_b_adapter.sql"


class CandidateBoundaryTest(unittest.TestCase):
    def test_only_reviewed_phase_three_sql_follows_staging_baseline(self):
        catalog = preview.migration_bytes(ROOT)
        self.assertEqual(list(catalog)[52:], [
            "20261223000100_account_deletion_phase_one.sql",
            "20261224000100_account_deletion_option_b_settlement.sql",
            "20261228000100_private_media_auth_v2_200_0.sql",
            "20261228000200_account_access_lock.sql",
        ])
        for candidate in CANDIDATE.parent.glob("*.sql"):
            self.assertNotIn(candidate.name, catalog)
            self.assertNotIn(candidate.read_bytes(), catalog.values())

    def test_moving_candidate_into_migrations_requires_separate_review(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config").mkdir()
            shutil.copyfile(ROOT / "config/web-mvp-migrations.json", root / "config/web-mvp-migrations.json")
            shutil.copytree(ROOT / "supabase/migrations", root / "supabase/migrations")
            shutil.copyfile(CANDIDATE, root / "supabase/migrations" / CANDIDATE.name)
            with self.assertRaisesRegex(preview.Blocked, "migration_directory_drift"):
                preview.migration_bytes(root)
