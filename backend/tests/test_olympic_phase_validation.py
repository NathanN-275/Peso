"""Synthetic contracts for the independent phase evidence gate, not real-video results."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.analysis.evaluation.lift_validation import InvalidEvidence, digest
from app.analysis.evaluation.olympic_phase_validation import PHASES, SCHEMA, score_phase_evidence
from test_lift_validation import bundle


def fixture(lift="clean_and_jerk"):
    labels, outputs = bundle()
    labels.update(lift=lift, equipment="barbell")
    for clip in labels["clips"][90:]:
        clip["conditions"].append("equipment_occluded")
    phase_labels = {"schema": SCHEMA, "phase_rule_version": "1", "clips": {}}
    phase_outputs = {"schema": SCHEMA, "phase_rule_version": "1", "analyzer_version": "test-v1", "results": {}}
    for i, clip in enumerate(labels["clips"]):
        ident = clip["id"]
        predefined = {
            name: {"state": "present" if i < 60 else "absent" if i < 80 else "unjudgeable",
                   "interval_ms": [j * 1000 + 300, j * 1000 + 800] if i < 60 else None}
            for j, name in enumerate(PHASES[lift])
        }
        phase_labels["clips"][ident] = {
            "attempt_ms": [0, 9000], "adjudication": None,
            "reviews": [{"reviewer": r["reviewer"], "phases": copy.deepcopy(predefined)} for r in clip["reviews"]],
        }
        phase_outputs["results"][ident] = {
            name: {**v, "state": "withhold" if v["state"] == "unjudgeable" else v["state"]}
            for name, v in predefined.items()
        }
    return [labels, outputs, phase_labels, phase_outputs]


def freeze(files):
    labels, out, p, po = files
    p["count_manifest_sha256"] = out["manifest_sha256"] = digest(labels)
    po["phase_manifest_sha256"] = digest(p)
    return files


def score(files):
    return score_phase_evidence(*freeze(files))


EXPECTED = {
    "clean": ("pull", "turnover", "catch", "recovery"),
    "power_clean": ("pull", "turnover", "catch", "recovery"),
    "hang_clean": ("pull", "turnover", "catch", "recovery"),
    "squat_clean": ("pull", "turnover", "catch", "recovery"),
    "jerk": ("dip", "drive", "catch", "recovery"),
    "clean_and_jerk": ("clean_pull", "clean_turnover", "clean_catch", "clean_recovery",
                       "jerk_dip", "jerk_drive", "jerk_catch", "jerk_recovery"),
    "snatch": ("floor_setup", "pull", "turnover", "overhead_catch", "recovery"),
    "power_snatch": ("floor_setup", "pull", "turnover", "high_overhead_catch", "recovery"),
    "hang_snatch": ("hang_setup", "pull", "turnover", "overhead_catch", "recovery"),
}


@pytest.mark.parametrize("lift,order", EXPECTED.items())
def test_each_real_olympic_phase_vocabulary(lift, order):
    result = score(fixture(lift))
    assert result["phase_order"] == order
    assert result["pass"] and result["phase_gate_pass"] and result["count_and_technique_gate_pass"]
    assert result["release_authorized"] is False


def test_both_gates_required_to_report_a_pass():
    f = fixture()
    for i in range(4):
        f[1]["results"][f"synthetic-{i}"]["count"] = 999
    report = score(f)
    assert report["phase_gate_pass"] and not report["count_and_technique_gate_pass"] and not report["pass"]


def test_samples_and_late_anchors_cannot_be_pooled_across_phases():
    f = fixture()
    for i in range(7):
        f[3]["results"][f"synthetic-{i}"]["clean_pull"]["interval_ms"] = [551, 900]
    report = score(f)
    side = report["views"]["side"]
    assert report["count_and_technique_gate_pass"] and not report["phase_gate_pass"]
    assert not side["clean_pull"]["metrics"]["present"]["pass"]
    assert side["jerk_drive"]["pass"]
    for i in range(31):
        for rev in f[2]["clips"][f"synthetic-{i}"]["reviews"]:
            rev["phases"]["clean_pull"] = {"state": "absent", "interval_ms": None}
    assert score(f)["views"]["side"]["clean_pull"]["metrics"]["present"]["n"] == 29


def test_withholding_and_absence_are_different_outcomes():
    f = fixture()
    f[3]["results"]["synthetic-80"]["clean_pull"] = {"state": "absent", "interval_ms": None}
    for i in range(60, 63):
        f[3]["results"][f"synthetic-{i}"]["clean_pull"] = {"state": "withhold", "interval_ms": None}
    result = score(f)["views"]["side"]["clean_pull"]["metrics"]
    assert not result["absent"]["pass"] and not result["unjudgeable"]["pass"]
    assert result["present"]["pass"]


def test_inside_tolerance_but_disjoint_or_low_overlap_still_misses():
    f = fixture()
    for i in range(7):
        # Differences are <= 250 ms, but overlap is just 1/3.
        f[3]["results"][f"synthetic-{i}"]["clean_pull"]["interval_ms"] = [550, 1050]
    assert not score(f)["views"]["side"]["clean_pull"]["metrics"]["present"]["pass"]


def test_phase_evidence_does_not_transfer_between_camera_views():
    f = fixture()
    f[0]["views"]["front"] = {"depth": "v1"}
    result = score(f)
    assert result["views"]["side"]["clean_pull"]["pass"]
    assert not result["views"]["front"]["clean_pull"]["pass"]
    assert not result["phase_gate_pass"]


def test_exact_anchor_boundary_and_half_overlap_are_inclusive():
    f = fixture()
    for i in range(60):
        # End is exactly +250 ms. Intersection 500 / union 750 is sufficient.
        f[3]["results"][f"synthetic-{i}"]["clean_pull"]["interval_ms"] = [300, 1050]
    assert score(f)["pass"]
    for i in range(60):
        # Exact half overlap, with both anchor errors inside 250 ms.
        for r in f[2]["clips"][f"synthetic-{i}"]["reviews"]:
            r["phases"]["clean_pull"]["interval_ms"] = [300, 600]
        f[3]["results"][f"synthetic-{i}"]["clean_pull"]["interval_ms"] = [400, 700]
    assert score(f)["pass"]


def test_third_reviewer_must_resolve_disagreement():
    f = fixture()
    c = f[2]["clips"]["synthetic-0"]
    c["reviews"][1]["phases"]["clean_pull"] = {"state": "absent", "interval_ms": None}
    with pytest.raises(InvalidEvidence):
        score(f)
    c["adjudication"] = dict(copy.deepcopy(c["reviews"][0]), reviewer="C")
    assert score(f)["pass"]


@pytest.mark.parametrize("reason", ["unknown_lift", "bad_phase", "extra_clip", "missing_clip",
                                    "overlap", "wrong_version", "wrong_binding", "wrong_view"])
def test_invalid_or_mismatched_phase_evidence_rejected(reason):
    f = freeze(fixture())
    res = f[3]["results"]["synthetic-0"]
    if reason == "unknown_lift":
        f[0]["lift"] = "back_squat"
    elif reason == "bad_phase":
        res["all_done"] = res.pop("clean_pull")
    elif reason == "extra_clip":
        f[3]["results"]["unexpected"] = res
    elif reason == "missing_clip":
        del f[2]["clips"]["synthetic-0"]
    elif reason == "overlap":
        res["clean_turnover"]["interval_ms"][0] = 700
    elif reason == "wrong_version":
        f[3]["phase_rule_version"] = "changed"
    elif reason == "wrong_view":
        f[0]["clips"][0]["view"] = "rear"
    else:
        f[2]["count_manifest_sha256"] = "wrong"
        f[3]["phase_manifest_sha256"] = digest(f[2])
        with pytest.raises(InvalidEvidence):
            score_phase_evidence(*f)
        return
    with pytest.raises(InvalidEvidence):
        score(f)


def test_cli_implementation_keeps_metadata_private_and_uses_exit_codes(tmp_path):
    files = freeze(fixture())
    paths = [tmp_path / f"private-{i}.json" for i in range(4)]
    command = [sys.executable, "-B", "-m", "app.analysis.evaluation.olympic_phase_validation", *map(str, paths)]
    for p, data in zip(paths, files):
        p.write_text(json.dumps(data))
    backend = Path(__file__).resolve().parents[1]
    def invoke():
        return subprocess.run(command, cwd=backend, capture_output=True, text=True, check=False)
    response = invoke()
    assert response.returncode == 0 and json.loads(response.stdout)["pass"]
    assert "synthetic-42" not in response.stdout and "test-ref" not in response.stdout
    files[3]["results"]["synthetic-80"]["clean_pull"] = {"state": "absent", "interval_ms": None}
    paths[3].write_text(json.dumps(files[3]))
    response = invoke()
    assert response.returncode == 1 and not json.loads(response.stdout)["phase_gate_pass"]
    paths[3].write_text('{"secret":"1","secret":"2"}')
    response = invoke()
    assert response.returncode == 2 and not response.stdout and "private" not in response.stderr
