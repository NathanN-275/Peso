"""Offline consistency check for sanitized claims about one isolated staging rehearsal.

Never send credentials, URLs, provider IDs, policy text, or raw receipts. Use only
throwaway integer case aliases and event order numbers local to the rehearsal.
A success does not authenticate the evidence, authorize a test, verify a cutoff or
prove a production freeze. Consult the original observations in private review.
"""
import argparse
import json
import sys


ROUTES = (
    "sdk_create", "sdk_update", "sdk_upsert_create", "sdk_upsert_replace",
    "signed_standard_grant", "tus_unsigned_session", "tus_signed_grant",
    "s3_single_part", "s3_multipart_complete", "privileged_writer", "legacy_finalizer",
)
# For a grant/session, acceptance is issuance, not first use. For a finalizer,
# new means unrelated new work, not a callback completing the accepted fixture.
# A dormant/untested route stays unproven; do not enable it to fill this matrix.
MAX_BYTES = 32768
HEADER = {
    "schema": "staging-drain-v1", "target": "isolated_staging",
    "fixtures": "synthetic_only", "cutoff_control": "held_through_observations",
}
CLEANUP = {
    "fixture_inventory": "fully_enumerated_baseline_restored",
    "policy_readback": "exact_baseline_restored",
    "remaining_transfers": 0, "remaining_finalizers": 0, "fixture_leftovers": 0,
}
ACCEPTED = {
    "receipt": "accepted", "completion_receipt": "completed",
    "independent_readback": "durable_effect_confirmed",
}
NEW = {"receipt": "denied_by_cutoff", "independent_readback": "no_new_work_or_change"}


class EvidenceError(ValueError):
    """Messages never include unchecked input."""


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def unique_keys(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, "Duplicate JSON key.")
        obj[k] = v
    return obj


def shape(obj, keys, label):
    require(isinstance(obj, dict) and obj.keys() == set(keys), label + ": missing or unexpected fields.")


def match(obj, values, label):
    for key, value in values.items():
        require(type(obj[key]) is type(value) and obj[key] == value, label + ": invalid " + key + ".")


def integer(value):
    return type(value) is int and 0 < value <= 2147483647


def validate_v2(data, cutoff, restore, seen):
    legacy = data["legacy_registrations"]
    shape(legacy, ("paused_upload", "already_stored"), "Legacy registrations")
    paused = data["rows"]["sdk_create"]["accepted_before"]
    fields = ("case", "registration_case", "readback_case", "registered", "readback",
              "durable_registrations")
    for name in ("paused_upload", "already_stored"):
        label = "Legacy/" + name
        fixture = legacy[name]
        is_paused = name == "paused_upload"
        shape(fixture, fields if is_paused else (*fields, "stored", "stored_receipt"), label)
        match(fixture, {"durable_registrations": 1}, label)
        case = fixture["case"]
        require(all(integer(fixture[k]) and fixture[k] == case
                    for k in ("case", "registration_case", "readback_case")),
                label + ": conflicting case binding.")
        if is_paused:
            require(case == paused["case"], label + ": must match the accepted SDK create.")
        else:
            require(case not in seen, label + ": reused case.")
            seen.add(case)
            match(fixture, {"stored_receipt": "durable_effect_confirmed"}, label)
            stored = fixture["stored"]
            require(integer(stored) and stored < cutoff, label + ": object was not stored before cutoff.")
        registered, readback = fixture["registered"], fixture["readback"]
        first = paused["completed"] if is_paused else cutoff
        require(integer(registered) and integer(readback) and first < registered < readback < restore,
                label + ": registration or readback outside its required interval.")

    fresh = data["restored_write"]
    shape(fresh, (*ACCEPTED, "route", "case", "readback_case", "start", "completed", "readback"),
          "Restored write")
    match(fresh, {**ACCEPTED, "route": "sdk_create"}, "Restored write")
    case, readback_case = fresh["case"], fresh["readback_case"]
    require(integer(case) and integer(readback_case) and case == readback_case and case not in seen,
            "Restored write: expected a new independently confirmed fixture.")
    start, completed, readback, cleanup = fresh["start"], fresh["completed"], fresh["readback"], data["cleanup_at"]
    require(all(integer(v) for v in (start, completed, readback, cleanup))
            and restore < start < completed < readback < cleanup,
            "Restored write: expected start, completion and readback after restore and before cleanup.")


def validate(raw):
    require(0 < len(raw) <= MAX_BYTES, "Invalid input length.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    except EvidenceError:
        raise
    except (ValueError, RecursionError):
        raise EvidenceError("Invalid UTF-8 JSON.") from None

    is_v2 = isinstance(data, dict) and data.get("schema") == "staging-drain-v2"
    base = (*HEADER, "cutoff", "restore", "cleanup", "rows")
    v2 = ("legacy_registrations", "restored_write", "cleanup_at")
    shape(data, (*base, *v2) if is_v2 else base, "Matrix")
    match(data, {**HEADER, "schema": "staging-drain-v2"} if is_v2 else HEADER, "Matrix")
    cutoff, restore = data["cutoff"], data["restore"]
    require(integer(cutoff) and integer(restore) and cutoff < restore, "Invalid cutoff/restoration order.")
    shape(data["cleanup"], CLEANUP, "Cleanup")
    match(data["cleanup"], CLEANUP, "Cleanup")
    shape(data["rows"], ROUTES, "Routes")

    seen = set()
    for route in ROUTES:
        row = data["rows"][route]
        shape(row, ("source", "accepted_before", "new_after"), route)
        match(row, {"source": "observed_hosted_staging"}, route)
        for side, outcomes in (("accepted_before", ACCEPTED), ("new_after", NEW)):
            leg = row[side]
            label = route + "/" + side
            accepted = side == "accepted_before"
            fields = (*outcomes, "case", "readback_case", "start", "readback")
            shape(leg, (*fields, "completed") if accepted else fields, label)
            match(leg, outcomes, label)
            # Cases must be distinct across the entire matrix. The independent
            # observation must refer to the same fixture as the request.
            case = leg["case"]
            require(integer(case) and integer(leg["readback_case"]) and case == leg["readback_case"]
                    and case not in seen, label + ": conflicting case binding.")
            seen.add(case)
            begin, end = leg["start"], leg["readback"]
            require(integer(begin) and integer(end), label + ": invalid event order.")
            if accepted:
                completed = leg["completed"]
                ordered = integer(completed) and begin < cutoff < completed < end < restore
            else:
                ordered = cutoff < begin < end < restore
            require(ordered, label + ": evidence outside its required cutoff interval.")
    if is_v2:
        validate_v2(data, cutoff, restore, seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        validate(sys.stdin.buffer.read(MAX_BYTES + 1))
    except EvidenceError as exc:
        print("Incomplete matrix:", exc, file=sys.stderr)
        return 1
    except OSError:
        print("Could not read matrix.", file=sys.stderr)
        return 1
    print("Assertions consistent only. No hosted state verified; no action authorized.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
