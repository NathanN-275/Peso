"""Offline companion gate for Olympic phase intervals. Does not authorize release."""
import json
import sys
from collections import Counter
from pathlib import Path

from .lift_validation import _unique, digest, integer, keys, metric, require, score, token

SCHEMA = "peso.olympic-phase-validation.v1"
ANCHOR_TOLERANCE_MS = 250
CLEAN = ("pull", "turnover", "catch", "recovery")
JERK = ("dip", "drive", "catch", "recovery")
FLOOR_SNATCH = ("floor_setup", "pull", "turnover", "overhead_catch", "recovery")
PHASES = {
    "clean": CLEAN,
    "power_clean": CLEAN,
    "hang_clean": CLEAN,
    "squat_clean": CLEAN,
    "jerk": JERK,
    "clean_and_jerk": tuple(f"{name}_{phase}" for name, order in
                            (("clean", CLEAN), ("jerk", JERK)) for phase in order),
    "snatch": FLOOR_SNATCH,
    "power_snatch": (*FLOOR_SNATCH[:3], "high_overhead_catch", "recovery"),
    "hang_snatch": ("hang_setup", *FLOOR_SNATCH[1:]),
}


def _interval(value):
    require(isinstance(value, list) and len(value) == 2 and
            all(integer(t) for t in value) and value[0] <= value[1])
    return value


def _observations(phases, order, window, *, prediction=False):
    require(isinstance(phases, dict) and set(phases) == set(order))
    states = ("present", "absent", "withhold") if prediction else ("present", "absent", "unjudgeable")
    last = window[0]
    for name in order:
        obs = phases[name]
        keys(obs, "state interval_ms")
        require(obs["state"] in states)
        if obs["state"] == "present":
            start, end = _interval(obs["interval_ms"])
            require(last <= start <= end <= window[1])
            last = end
        else:
            require(obs["interval_ms"] is None)


def _agree(a, b):
    if a["state"] != b["state"]:
        return False
    if a["state"] != "present":
        return True
    x, y = a["interval_ms"], b["interval_ms"]
    if max(abs(x[0] - y[0]), abs(x[1] - y[1])) > ANCHOR_TOLERANCE_MS:
        return False
    if x[0] == x[1] or y[0] == y[1]:
        # Frame-anchored instantaneous transitions are allowed; both endpoints must match.
        return True
    intersection = max(0, min(x[1], y[1]) - max(x[0], y[0]))
    union = max(x[1], y[1]) - min(x[0], y[0])
    return 2 * intersection >= union


def score_phase_evidence(count_manifest, count_outputs, phase_manifest, phase_outputs):
    """Require both independent metric suites against one frozen clip roster and build."""
    count_report = score(count_manifest, count_outputs)
    order = PHASES.get(count_manifest["lift"])
    require(order is not None and count_manifest["equipment"] == "barbell")
    keys(phase_manifest, "schema count_manifest_sha256 phase_rule_version clips")
    require(phase_manifest["schema"] == SCHEMA)
    require(phase_manifest["count_manifest_sha256"] == count_report["manifest_sha256"])
    token(phase_manifest["phase_rule_version"])
    keys(phase_outputs, "schema phase_manifest_sha256 analyzer_version phase_rule_version results")
    phase_hash = digest(phase_manifest)
    require(phase_outputs["schema"] == SCHEMA and phase_outputs["phase_manifest_sha256"] == phase_hash)
    require(phase_outputs["analyzer_version"] == count_manifest["analyzer_version"]
            and phase_outputs["phase_rule_version"] == phase_manifest["phase_rule_version"])
    clips = {c["id"]: c for c in count_manifest["clips"]}
    labels, outputs = phase_manifest["clips"], phase_outputs["results"]
    require(isinstance(labels, dict) and isinstance(outputs, dict) and set(labels) == set(outputs) == set(clips))
    counts = {view: {name: Counter() for name in order} for view in count_manifest["views"]}

    for cid, source in clips.items():
        clip = labels[cid]
        keys(clip, "attempt_ms reviews adjudication")
        window = _interval(clip["attempt_ms"])
        require(window[0] < window[1])
        reviews = clip["reviews"]
        require(isinstance(reviews, list) and len(reviews) == 2)
        third = clip["adjudication"]
        for i, rev in enumerate(reviews + ([] if third is None else [third])):
            keys(rev, "reviewer phases")
            if i < 2:
                require(rev["reviewer"] == source["reviews"][i]["reviewer"])
            else:
                require(rev["reviewer"] in count_manifest["reviewers"]
                        and rev["reviewer"] not in {r["reviewer"] for r in reviews})
            _observations(rev["phases"], order, window)
        _observations(outputs[cid], order, window, prediction=True)
        matching = {n: _agree(reviews[0]["phases"][n], reviews[1]["phases"][n]) for n in order}
        require((third is None) == all(matching.values()))
        ref = {n: (reviews[0] if matching[n] else third)["phases"][n] for n in order}
        # Mixing independently adjudicated values must not produce overlapping intervals.
        _observations(ref, order, window)
        for name, expected in ref.items():
            pred = outputs[cid][name]
            c = counts[source["view"]][name]
            state = expected["state"]
            correct = (pred["state"] == "withhold" if state == "unjudgeable"
                       else _agree(expected, pred))
            c[state] += 1
            c[state + "_ok"] += correct
            c["review_pairs"] += 1
            c["review_pairs_ok"] += matching[name]
            if state != "unjudgeable":
                c["coverage"] += 1
                c["coverage_ok"] += pred["state"] != "withhold"
            for condition in source["conditions"]:
                c[condition] += 1
                c[condition + "_ok"] += correct

    view_reports = {}
    for view, phases in counts.items():
        view_reports[view] = {}
        for name, c in phases.items():
            gates = {state: metric(c, state, minimum, percent, 100)
                     for state, minimum, percent in (
                         ("present", 30, 90), ("absent", 20, 90), ("unjudgeable", 20, 100),
                         ("review_pairs", 100, 90), ("coverage", 50, 90),
                         ("clear", 20, 90), ("pose_occluded", 10, 90),
                         ("equipment_occluded", 10, 90))}
            view_reports[view][name] = {"metrics": gates, "pass": all(g["pass"] for g in gates.values())}
    phase_pass = all(g["pass"] for v in view_reports.values() for g in v.values())
    return {"schema": SCHEMA, "lift": count_report["lift"], "analyzer_version": count_report["analyzer_version"],
            "dataset_version": count_report["dataset_version"], "phase_rule_version": phase_manifest["phase_rule_version"],
            "count_manifest_sha256": count_report["manifest_sha256"], "phase_manifest_sha256": phase_hash,
            "anchor_tolerance_ms": ANCHOR_TOLERANCE_MS, "phase_order": order, "views": view_reports,
            "count_and_technique_gate_pass": count_report["pass"], "phase_gate_pass": phase_pass,
            "pass": count_report["pass"] and phase_pass, "release_authorized": False}


def cli(argv):
    if len(argv) != 4:
        print("usage: python -m app.analysis.evaluation.olympic_phase_validation "
              "LABELS.json OUTPUTS.json PHASE_LABELS.json PHASE_OUTPUTS.json", file=sys.stderr)
        return 2
    try:
        report = score_phase_evidence(*(json.loads(Path(p).read_text(encoding="utf-8"),
                                                  object_pairs_hook=_unique) for p in argv))
    except (OSError, TypeError, ValueError, RecursionError):
        print("Invalid or unreadable evidence; no release decision.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:]))
