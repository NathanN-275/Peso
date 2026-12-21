"""Invented receipts exercise the parser contract, not actual Storage behavior."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from check_staging_drain_matrix import EvidenceError, MAX_BYTES, validate


# Independently spell out required paths and claims: a shortened validator must
# not silently lower test coverage. None of these values is a hosted observation.
EXPECTED = ("sdk_create", "sdk_update", "sdk_upsert_create", "sdk_upsert_replace",
            "signed_standard_grant", "tus_unsigned_session", "tus_signed_grant",
            "s3_single_part", "s3_multipart_complete", "privileged_writer", "legacy_finalizer")


def example():
    rows = {}
    for i, route in enumerate(EXPECTED, 1):
        rows[route] = {
            "source": "observed_hosted_staging",
            "accepted_before": {
                "case": 2*i, "readback_case": 2*i, "start": 1, "completed": 5, "readback": 6,
                "receipt": "accepted", "completion_receipt": "completed",
                "independent_readback": "durable_effect_confirmed",
            },
            "new_after": {
                "case": 2*i+1, "readback_case": 2*i+1, "start": 4, "readback": 7,
                "receipt": "denied_by_cutoff", "independent_readback": "no_new_work_or_change",
            },
        }
    return {
        "schema": "staging-drain-v1", "target": "isolated_staging", "fixtures": "synthetic_only",
        "cutoff_control": "held_through_observations", "cutoff": 3, "restore": 9, "rows": rows,
        "cleanup": {"fixture_inventory": "fully_enumerated_baseline_restored",
                    "policy_readback": "exact_baseline_restored", "remaining_transfers": 0,
                    "remaining_finalizers": 0, "fixture_leftovers": 0},
    }


def example_v2():
    doc = example()
    doc.update({
        "schema": "staging-drain-v2",
        "legacy_registrations": {
            "paused_upload": {
                "case": 2, "registration_case": 2, "readback_case": 2,
                "registered": 6, "readback": 8, "durable_registrations": 1,
            },
            "already_stored": {
                "case": 24, "registration_case": 24, "readback_case": 24,
                "stored": 2, "stored_receipt": "durable_effect_confirmed", "registered": 6, "readback": 8, "durable_registrations": 1,
            },
        },
        "restored_write": {
            "route": "sdk_create", "case": 25, "readback_case": 25, "start": 10, "completed": 11, "readback": 12,
            "receipt": "accepted", "completion_receipt": "completed",
            "independent_readback": "durable_effect_confirmed",
        },
        "cleanup_at": 13,
    })
    return doc


def encoded(doc):
    return json.dumps(doc).encode()


class MatrixTests(unittest.TestCase):
    def bad(self, doc):
        with self.assertRaises(EvidenceError):
            validate(encoded(doc))

    def test_v2_cli_accepts_linked_legacy_registrations_and_fresh_restored_write(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("check_staging_drain_matrix.py"))]
        result = subprocess.run(cmd, input=encoded(example_v2()), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"No hosted state verified; no action authorized", result.stdout)

    def test_v2_rejects_crossed_or_reused_legacy_fixture_aliases(self):
        for phase, change in (
            ("paused_upload", {"case": 24, "registration_case": 24, "readback_case": 24}),
            ("paused_upload", {"registration_case": 24}),
            ("already_stored", {"readback_case": 2}),
            ("already_stored", {"case": 2, "registration_case": 2, "readback_case": 2}),
        ):
            with self.subTest(phase=phase, change=change):
                doc = example_v2()
                doc["legacy_registrations"][phase].update(change)
                self.bad(doc)

    def test_v2_rejects_unconfirmed_or_nonunique_legacy_registration(self):
        for phase in ("paused_upload", "already_stored"):
            for count in (0, 2, True, "1"):
                with self.subTest(phase=phase, count=count):
                    doc = example_v2()
                    doc["legacy_registrations"][phase]["durable_registrations"] = count
                    self.bad(doc)

    def test_v2_requires_each_legacy_registration_after_its_object_and_before_restore(self):
        for phase, change in (
            ("paused_upload", {"registered": 5}),
            ("paused_upload", {"readback": 6}),
            ("already_stored", {"stored": 3}),
            ("already_stored", {"stored_receipt": "transport_only"}),
            ("already_stored", {"registered": 3}),
            ("already_stored", {"readback": 9}),
        ):
            with self.subTest(phase=phase, change=change):
                doc = example_v2()
                doc["legacy_registrations"][phase].update(change)
                self.bad(doc)

    def test_v2_requires_new_restored_write_and_cleanup_after_its_readback(self):
        for change in (
            {"case": 2, "readback_case": 2},
            {"case": 24, "readback_case": 24},
            {"readback_case": 26},
            {"start": 9},
            {"completed": 10},
            {"independent_readback": "transport_only"},
            {"route": "unrelated"},
            {"readback": 13},
        ):
            with self.subTest(change=change):
                doc = example_v2()
                doc["restored_write"].update(change)
                self.bad(doc)
        doc = example_v2()
        doc["cleanup_at"] = 12
        self.bad(doc)

    def test_v2_requires_both_legacy_cases_and_refuses_downgrade_or_unknown_schema(self):
        for field in ("legacy_registrations", "restored_write", "cleanup_at"):
            doc = example_v2()
            del doc[field]
            self.bad(doc)
        for phase in ("paused_upload", "already_stored"):
            doc = example_v2()
            del doc["legacy_registrations"][phase]
            self.bad(doc)
        for schema in ("staging-drain-v1", "staging-drain-v3"):
            doc = example_v2()
            doc["schema"] = schema
            self.bad(doc)

    def test_consistent_invented_claims(self):
        validate(encoded(example()))

    def test_every_missing_route_or_half_pair_fails(self):
        for route in EXPECTED:
            for missing in (route, "accepted_before", "new_after"):
                with self.subTest(route=route, missing=missing):
                    doc = example()
                    del (doc["rows"] if missing == route else doc["rows"][route])[missing]
                    self.bad(doc)

    def test_every_route_rejects_model_sql_unknown_and_na(self):
        for route in EXPECTED:
            for source in ("model_only", "sql_only", "unknown", "not_applicable"):
                with self.subTest(route=route, source=source):
                    doc = example()
                    doc["rows"][route]["source"] = source
                    self.bad(doc)

    def test_stranded_or_unverified_accepted_and_conflicting_denial(self):
        for route in EXPECTED:
            for side, change in (
                ("accepted_before", {"receipt": "not_accepted"}),
                ("accepted_before", {"completion_receipt": "stranded"}),
                ("accepted_before", {"completion_receipt": "aborted"}),
                ("accepted_before", {"independent_readback": "unknown"}),
                ("new_after", {"receipt": "transport_error"}),
                ("new_after", {"receipt": "accepted"}),
                ("new_after", {"independent_readback": "effect_found"}),
            ):
                with self.subTest(route=route, change=change):
                    doc = example()
                    doc["rows"][route][side].update(change)
                    self.bad(doc)

    def test_cutoff_order_restoration_and_boolean_integer_confusion(self):
        for side, change in (
            ("accepted_before", {"start": 3}), ("accepted_before", {"completed": 2}),
            ("accepted_before", {"readback": 5}), ("new_after", {"start": 2}),
            ("new_after", {"readback": 4}), ("new_after", {"readback": 9}),
            ("accepted_before", {"start": True}), ("accepted_before", {"case": True, "readback_case": 1}),
        ):
            with self.subTest(change=change):
                doc = example()
                doc["rows"]["sdk_create"][side].update(change)
                self.bad(doc)

    def test_conflicting_unrelated_or_reused_fixture_alias_in_any_leg(self):
        for route in ("sdk_create", "legacy_finalizer"):
            for change in ({"readback_case": 199}, {"case": 2, "readback_case": 2}):
                with self.subTest(route=route, change=change):
                    doc = example()
                    doc["rows"][route]["new_after"].update(change)
                    self.bad(doc)

    def test_restoration_and_all_inventories_fail_closed(self):
        for field, value in (
            ("fixture_leftovers", 1), ("fixture_leftovers", False),
            ("remaining_transfers", "0"), ("remaining_finalizers", 1),
            ("fixture_inventory", "first_page_empty"), ("policy_readback", "not_restored"),
        ):
            with self.subTest(field=field):
                doc = example()
                doc["cleanup"][field] = value
                self.bad(doc)

    def test_wrong_target_or_scope_incomplete_monitoring_and_extra_route(self):
        for field, value in (("target", "production"), ("fixtures", "user_data"),
                             ("cutoff_control", "not_monitored"), ("restore", 3)):
            doc = example()
            doc[field] = value
            self.bad(doc)
        doc = example()
        doc["rows"]["unreviewed_path"] = {}
        self.bad(doc)

    def test_bad_wire_format_duplicates_and_oversized_input(self):
        for raw in (b"", b"[]", b"\xff", b"["*3000, b" "* (MAX_BYTES+1),
                    encoded(example()).replace(b'"start": 1', b'"start": 1, "start": 1', 1)):
            with self.subTest(length=len(raw)), self.assertRaises(EvidenceError):
                validate(raw)

    def test_cli_never_echoes_input_or_grants_authority(self):
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("check_staging_drain_matrix.py"))]
        good = subprocess.run(cmd, input=encoded(example()), capture_output=True)
        self.assertEqual(good.returncode, 0)
        self.assertIn(b"No hosted state verified; no action authorized", good.stdout)
        bad = example()
        bad["rows"]["sdk_update"]["source"] = "do-not-echo-me"
        outcome = subprocess.run(cmd, input=encoded(bad), capture_output=True)
        self.assertEqual(outcome.returncode, 1)
        self.assertNotIn(b"do-not-echo-me", outcome.stdout + outcome.stderr)


if __name__ == "__main__":
    unittest.main()
