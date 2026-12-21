"""Offline contract tests for a dedicated staging preview environment."""
import unittest
from copy import deepcopy

from staging_environment_evidence import assess_staging_environment


READY = {
    "environment": "staging-ledger-preview",
    "branches": ["main"],
    "tags": [],
    "main_is_protected": True,
    "requires_review": True,
    "prevent_self_review": True,
    "allow_admin_bypass": False,
    "independent_reviewer_count": 1,
}


class StagingEnvironmentEvidence(unittest.TestCase):
    def test_exact_shape_only_qualifies_synthetic_policy(self):
        result = assess_staging_environment(READY)
        self.assertEqual(result, {
            "policy_matches": True,
            "blockers": [],
            "hosted_settings_verified": False,
            "workflow_authorized": False,
        })

    def test_shared_environment_stops_even_when_other_controls_match(self):
        sample = dict(READY, environment="student")
        self.assertEqual(assess_staging_environment(sample)["blockers"], ["wrong_environment"])

    def test_extra_branch_or_tag_is_denied(self):
        for key, value in (
            ("branches", ["main", "feat/combined-public-beta"]),
            ("branches", ["m*"]),
            ("tags", ["main"]),
            ("branches", ["main", "main"]),
        ):
            with self.subTest(key=key, value=value):
                self.assertIn("branch_or_tag_scope", assess_staging_environment(dict(READY, **{key: value}))["blockers"])

    def test_review_and_bypass_controls_must_be_explicit(self):
        for key, value, expected in (
            ("main_is_protected", False, "main_not_verified_protected"),
            ("requires_review", False, "review_not_required"),
            ("prevent_self_review", False, "self_review_not_blocked"),
            ("allow_admin_bypass", True, "admin_bypass_not_blocked"),
            ("allow_admin_bypass", None, "admin_bypass_not_blocked"),
            ("independent_reviewer_count", 0, "no_independent_reviewer"),
            ("independent_reviewer_count", True, "no_independent_reviewer"),
        ):
            with self.subTest(key=key, value=value):
                result = assess_staging_environment(dict(READY, **{key: value}))
                self.assertFalse(result["policy_matches"])
                self.assertIn(expected, result["blockers"])

    def test_input_missing_or_contains_unrecognized_fields(self):
        incomplete = deepcopy(READY)
        del incomplete["allow_admin_bypass"]
        for sample in (None, {}, incomplete, dict(READY, raw_provider_data="not an allowed field")):
            with self.subTest(sample=sample):
                self.assertEqual(assess_staging_environment(sample)["blockers"], ["incomplete_observation"])
