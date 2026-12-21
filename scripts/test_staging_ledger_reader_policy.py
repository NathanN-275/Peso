"""Check the inactive policy specimen without a workflow runner or provider."""
import hashlib
import json
from pathlib import Path
import unittest

import staging_ledger_readback as reader
from staging_migration_preview import migration_identity, read_migration_catalog

ROOT = Path(__file__).resolve().parents[1]


class StagingLedgerReaderPolicy(unittest.TestCase):
    def setUp(self):
        specimen = ROOT / "scripts/fixtures/staging-ledger-reader-policy.json"
        self.policy = json.loads(specimen.read_text())

    def test_dedicated_binding_is_confined_to_reviewed_preview_source(self):
        self.assertIs(self.policy["live_settings_verified"], False)
        binding = self.policy["proposed_binding"]
        self.assertEqual(binding, {
            "environment": "staging-ledger-preview",
            "secret": "STAGING_LEDGER_READBACK_DB_URL",
            "psql_digest_variable": "STAGING_LEDGER_PSQL_SHA256",
            "pool_user": reader.POOL_USER,
        })
        self.assertEqual(binding["pool_user"],
                         "peso_staging_ledger_reader.iseqgaewjpjcxrndibep")
        workflow_dir = ROOT / ".github/workflows"
        # GitHub controls the disabled state separately. Pin the existing
        # dispatch-only source and forbid reuse in any other workflow.
        preview = workflow_dir / "staging-migration-preview.yml"
        self.assertEqual(hashlib.sha256(preview.read_bytes()).hexdigest(),
                         "5f740628f5d9d710419ce869fd968fb60f08ec09fb540eab6b87972aeda49ba2")
        self.assertNotIn(binding["pool_user"], preview.read_text())
        for path in workflow_dir.iterdir():
            if path != preview and path.suffix in {".yml", ".yaml"}:
                with self.subTest(workflow=path.name):
                    text = path.read_text()
                    for value in binding.values():
                        self.assertNotIn(value, text)

    def test_proposed_settings_are_requirements_not_provider_evidence(self):
        self.assertEqual(self.policy["required_before_separate_live_approval"], {
            "allowed_branches": ["main"],
            "allowed_tags": [],
            "require_independent_reviewer": True,
            "allow_self_review": False,
            "allow_admin_bypass": False,
            "verify_staging_role_grants": True,
            "verify_runner_psql_provenance": True,
        })

    def test_synthetic_result_only_asserts_ledger_match(self):
        report = reader.verify_observation(ROOT, json.dumps({
            "database": "postgres",
            "session_role": reader.ROLE,
            "effective_role": reader.ROLE,
            "default_read_only": "on",
            "transaction_read_only": "on",
            "role_guard": True,
            "history": [migration_identity(name) for name in read_migration_catalog(ROOT)],
        }))
        self.assertEqual(report, self.policy["expected_synthetic_result"])
        self.assertEqual(report, {
            "evidence": "synthetic_ledger_contract",
            "matched_rows": 52,
            "hosted_readback": False,
            "migration_dry_run": False,
            "approval_granted": False,
        })
