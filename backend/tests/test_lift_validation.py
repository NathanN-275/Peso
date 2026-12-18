"""Synthetic contract tests, never product-accuracy evidence."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.analysis.evaluation.lift_validation import SCHEMA, InvalidEvidence, digest, score


def bundle(n=100):
    manifest = {"schema": SCHEMA, "lift": "test-lift", "analyzer_version": "test-v1",
                "dataset_version": "synthetic-test", "views": {"side": {"depth": "v1"}},
                "equipment": "none", "development_lifters": ["dev"],
                "reviewers": ["A", "B", "C"], "evidence_kind": "heldout_real_video",
                "review_protocol": "blinded_independent_qualified_v1", "clips": []}
    out = {"analyzer_version": "test-v1", "schema": SCHEMA, "results": {}}
    for i in range(n):
        cid = f"synthetic-{i}"
        count = (i % 4 + 1) if i < 60 else (0 if i < 80 else None)
        state = "cue" if i < 30 else ("meets" if i < 60 else "unjudgeable")
        obs = {"state": state, "at_ms": 1200 if state == "cue" else None}
        reviews = [{"reviewer": x, "count": count, "checks": {"depth": dict(obs)}} for x in ["A", "B"]]
        manifest["clips"].append({"id": cid, "lifter": f"test-{i}", "consent_ref": "test-ref",
                                  "view": "side", "conditions": ["clear" if i < 80 else "pose_occluded"],
                                  "window_ms": [0, 2000], "reviews": reviews, "adjudication": None})
        prediction = dict(obs, confidence="Reliable")
        if state == "unjudgeable":
            prediction.update(state="withhold", confidence="Unreliable")
        out["results"][cid] = {"count": count, "checks": {"depth": prediction}}
    return manifest, out


def run(m, p):
    p["manifest_sha256"] = digest(m)
    return score(m, p)


def output(p, i):
    return p["results"][f"synthetic-{i}"]


def test_count_exact_per_video_no_cancellation_and_no_free_abstentions():
    m, p = bundle()
    for i, delta in [(0, 1), (1, -1), (2, 1)]:
        output(p, i)["count"] += delta
    assert run(m, p)["pass"]   # 57/60 is exactly 95%
    output(p, 3)["count"] = None
    v = run(m, p)["views"]["side"]
    assert not v["pass"]
    assert v["counts_and_conditions"]["positive"] == {"n": 60, "ok": 56, "pass": False}


@pytest.mark.parametrize("idx,count", [(80, 1), (70, 1)])
def test_negative_and_uncountable_are_not_positive_reps(idx, count):
    m, p = bundle()
    output(p, idx)["count"] = count
    output(p, idx + 1)["count"] = count
    v = run(m, p)["views"]["side"]
    assert v["counts_and_conditions"]["positive"]["pass"]
    assert not v["pass"]


def test_window_agreement_boundary_and_empty_coverage():
    m, p = bundle()
    for i in range(30):
        output(p, i)["checks"]["depth"]["at_ms"] = 1700
    assert run(m, p)["pass"]
    for i in range(4):
        output(p, i)["checks"]["depth"]["at_ms"] = 1701
    assert not run(m, p)["views"]["side"]["checks"]["depth"]["cue"]["pass"]
    for i in range(60):
        output(p, i)["checks"]["depth"] = dict(state="withhold", at_ms=None, confidence="Limited")
    check = run(m, p)["views"]["side"]["checks"]["depth"]
    assert not check["coverage"]["pass"] and not check["agreement_given_answer"]["pass"]


def test_claim_in_one_unobservable_window_blocks_release():
    m, p = bundle()
    output(p, 80)["checks"]["depth"].update(state="meets", confidence="Reliable")
    assert not run(m, p)["views"]["side"]["checks"]["depth"]["withholding"]["pass"]


def test_rare_faults_cannot_be_hidden_or_spammed():
    m, p = bundle()
    for i in range(4):
        output(p, i)["checks"]["depth"].update(state="conflicting", at_ms=None)
    check = run(m, p)["views"]["side"]["checks"]["depth"]
    assert check["agreement_given_answer"]["pass"] and not check["cue"]["pass"]


@pytest.mark.parametrize("mutation", ["split", "repeat", "same_reviewer", "consent", "unresolved",
                                      "no_window", "unreliable_cue", "unexpected_result", "missing_result",
                                      "pii_field", "evidence_kind", "protocol", "bool_count"])
def test_invalid_metadata_fails_closed(mutation):
    m, p = bundle(2)
    clip = m["clips"][0]
    if mutation == "split": m["development_lifters"].append(clip["lifter"])
    elif mutation == "repeat": m["clips"][1]["lifter"] = clip["lifter"]
    elif mutation == "same_reviewer": clip["reviews"][1]["reviewer"] = "A"
    elif mutation == "consent": clip["consent_ref"] = ""
    elif mutation == "unresolved": clip["reviews"][0]["count"] = 999
    elif mutation == "no_window": clip["window_ms"] = [10, 0]
    elif mutation == "unreliable_cue": output(p, 0)["checks"]["depth"]["confidence"] = "Limited"
    elif mutation == "unexpected_result": p["results"]["extra"] = output(p, 0)
    elif mutation == "missing_result": del p["results"]["synthetic-0"]
    elif mutation == "pii_field": clip["video_path"] = "/private/example"
    elif mutation == "evidence_kind": m["evidence_kind"] = "synthetic"
    elif mutation == "protocol": m["review_protocol"] = "self_review"
    else: output(p, 0)["count"] = False
    with pytest.raises(InvalidEvidence):
        run(m, p)


def test_third_reviewer_resolves_only_disputed_fields():
    m, p = bundle()
    clip = m["clips"][0]
    clip["reviews"][1]["count"] = 77
    third = copy.deepcopy(clip["reviews"][0])
    third["reviewer"] = "C"
    third["checks"]["depth"].update(state="meets", at_ms=None)
    clip["adjudication"] = third
    check = run(m, p)["views"]["side"]["checks"]["depth"]
    assert check["cue"]["ok"] == 30
    third["reviewer"] = "B"
    with pytest.raises(InvalidEvidence):
        run(m, p)


def test_frozen_digest_and_encoder_version_required():
    m, p = bundle(1)
    p["manifest_sha256"] = digest(m)
    m["dataset_version"] = "changed"
    with pytest.raises(InvalidEvidence):
        score(m, p)
    p["analyzer_version"] = "changed"
    with pytest.raises(InvalidEvidence):
        run(m, p)


def test_sample_floors_and_gate_scope_cannot_be_pooled():
    m, p = bundle()
    m["views"]["diagonal"] = {}
    report = run(m, p)
    assert report["views"]["side"]["pass"]
    assert not report["views"]["diagonal"]["pass"] and not report["pass"]
    m["views"].pop("diagonal")
    m["equipment"] = "paired_dumbbells"
    assert not run(m, p)["pass"]
    for i in range(20):
        m["clips"][80 + i]["conditions"] += [
            "equipment_occluded", "left_dumbbell_hidden" if i % 2 else "right_dumbbell_hidden"]
    assert run(m, p)["pass"]
    m["clips"][80]["conditions"].append("left_dumbbell_hidden")
    with pytest.raises(InvalidEvidence):
        run(m, p)


def test_partial_coaching_rollout_requires_explicit_views_and_checks():
    m, p = bundle()
    m["views"]["side"] = {}
    for clip in m["clips"]:
        for r in clip["reviews"]:
            r["checks"] = {}
        p["results"][clip["id"]]["checks"] = {}
    assert run(m, p)["views"]["side"]["checks"] == {}


def test_cli_roundtrip_exit_codes_and_private_output(tmp_path):
    m, p = bundle()
    p["manifest_sha256"] = digest(m)
    a, b = tmp_path / "private-labels.json", tmp_path / "private-outputs.json"
    def invoke():
        return subprocess.run([sys.executable, "-B", "-m", "app.analysis.evaluation.lift_validation",
                               str(a), str(b)], cwd=Path(__file__).resolve().parents[1],
                              capture_output=True, text=True, check=False)
    a.write_text(json.dumps(m))
    b.write_text(json.dumps(p))
    r = invoke()
    assert r.returncode == 0 and json.loads(r.stdout)["pass"]
    assert "test-ref" not in r.stdout and "synthetic-42" not in r.stdout
    output(p, 80)["count"] = 5
    b.write_text(json.dumps(p))
    r = invoke()
    assert r.returncode == 1 and not json.loads(r.stdout)["pass"]
    b.write_text('{"private-name":"secret","private-name":"secret2"}')
    r = invoke()
    assert r.returncode == 2 and "private" not in r.stderr and not r.stdout
