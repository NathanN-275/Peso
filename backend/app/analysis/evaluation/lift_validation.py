"""Offline release-evidence scorer. Reads JSON metadata, never media or network."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

SCHEMA = "peso.lift-validation.v1"
MS_TOLERANCE = 500
VIEWS = {"side", "front", "diagonal"}
EQUIPMENT = {"none", "machine", "barbell", "paired_dumbbells", "single_dumbbell"}
TOKEN = re.compile(r"[a-zA-Z0-9_-]{1,80}\Z")


class InvalidEvidence(ValueError):
    """Invalid evidence is never scored or used to unlock a release."""


def require(condition):
    if not condition:
        raise InvalidEvidence("invalid or incomplete evidence")


def keys(obj, fields):
    require(isinstance(obj, dict) and set(obj) == set(fields.split()))


def token(value):
    require(isinstance(value, str) and TOKEN.fullmatch(value))


def ids(values, *, nonempty=True):
    require(isinstance(values, list) and (values or not nonempty))
    for value in values:
        token(value)
    require(len(set(values)) == len(values))
    return set(values)


def integer(x):
    return type(x) is int and x >= 0


def digest(manifest):
    raw = json.dumps(manifest, ensure_ascii=True, sort_keys=True,
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def observation(value, *, prediction, start, end):
    keys(value, "state at_ms confidence" if prediction else "state at_ms")
    state, at = value["state"], value["at_ms"]
    require(state in (("meets", "cue", "conflicting", "withhold") if prediction
                      else ("meets", "cue", "unjudgeable")))
    require((integer(at) and start <= at <= end) if state == "cue" else at is None)
    if prediction:
        require(value["confidence"] in ("Reliable", "Limited", "Unreliable"))
        # Only reliable observations are eligible for definitive coaching in v1.
        require((state == "withhold") == (value["confidence"] != "Reliable"))


def agree(a, b):
    return a["state"] == b["state"] and (
        a["state"] != "cue" or abs(a["at_ms"] - b["at_ms"]) <= MS_TOLERANCE)


def labels(answer, checks, start, end, *, prediction=False):
    keys(answer, "count checks" if prediction else "reviewer count checks")
    require(answer["count"] is None or integer(answer["count"]))
    require(isinstance(answer["checks"], dict) and set(answer["checks"]) == checks)
    for obs in answer["checks"].values():
        observation(obs, prediction=prediction, start=start, end=end)


def metric(counter, name, minimum, numerator=0, denominator=1):
    n, k = counter[name], counter[name + "_ok"]
    return {"n": n, "ok": k, "pass": n >= minimum and k * denominator >= n * numerator}


def score(manifest, predictions):
    keys(manifest, "schema lift analyzer_version dataset_version equipment views development_lifters reviewers evidence_kind review_protocol clips")
    require(manifest["schema"] == SCHEMA)
    require(manifest["evidence_kind"] == "heldout_real_video" and
            manifest["review_protocol"] == "blinded_independent_qualified_v1")
    for name in ("lift", "analyzer_version", "dataset_version"):
        token(manifest[name])
    equipment = manifest["equipment"]
    require(equipment in EQUIPMENT)
    views = manifest["views"]
    require(isinstance(views, dict) and views and set(views) <= VIEWS)
    for checks in views.values():
        require(isinstance(checks, dict))
        for check, revision in checks.items():
            token(check)
            token(revision)
    dev = ids(manifest["development_lifters"])
    reviewers = ids(manifest["reviewers"])
    require(len(reviewers) >= 2)
    clips = manifest["clips"]
    require(isinstance(clips, list))
    keys(predictions, "schema analyzer_version manifest_sha256 results")
    require(predictions["schema"] == SCHEMA and predictions["analyzer_version"] == manifest["analyzer_version"])
    require(predictions["manifest_sha256"] == digest(manifest))
    results = predictions["results"]
    require(isinstance(results, dict))
    seen, lifters = set(), set()
    by_view = {v: Counter() for v in views}
    by_check = {v: {c: Counter() for c in checks} for v, checks in views.items()}
    for clip in clips:
        keys(clip, "id lifter consent_ref view conditions window_ms reviews adjudication")
        cid, lifter, view = clip["id"], clip["lifter"], clip["view"]
        for x in (cid, lifter, clip["consent_ref"]):
            token(x)
        require(cid not in seen and lifter not in dev and lifter not in lifters)
        seen.add(cid)
        lifters.add(lifter)
        require(view in views)
        cond = ids(clip["conditions"])
        equipment_tags = ({"left_dumbbell_hidden", "right_dumbbell_hidden"}
                          if equipment == "paired_dumbbells" else set())
        if equipment not in ("none", "machine"):
            equipment_tags.add("equipment_occluded")
        require(cond <= ({"clear", "pose_occluded"} | equipment_tags))
        require("clear" not in cond or len(cond) == 1)
        require(not {"left_dumbbell_hidden", "right_dumbbell_hidden"} <= cond)
        require(not (cond & {"left_dumbbell_hidden", "right_dumbbell_hidden"}) or "equipment_occluded" in cond)
        window = clip["window_ms"]
        require(isinstance(window, list) and len(window) == 2 and
                all(integer(i) for i in window) and window[0] < window[1])
        a = clip["reviews"]
        require(isinstance(a, list) and len(a) == 2)
        third = clip["adjudication"]
        checks = set(views[view])
        for r in a + ([] if third is None else [third]):
            labels(r, checks, *window)
            require(r["reviewer"] in reviewers)
        require(a[0]["reviewer"] != a[1]["reviewer"])
        counts = by_view[view]
        counts["review_count_pairs"] += 1
        same = a[0]["count"] == a[1]["count"]
        counts["review_count_pairs_ok"] += same
        for check in checks:
            c = by_check[view][check]
            s = agree(a[0]["checks"][check], a[1]["checks"][check])
            c["review_pairs"] += 1
            c["review_pairs_ok"] += s
            same = same and s
        if not same:
            require(third is not None and third["reviewer"] not in {r["reviewer"] for r in a})
        else:
            require(third is None)
        # A third reviewer resolves only disputed fields, never overturning agreements.
        ref = {"count": a[0]["count"] if a[0]["count"] == a[1]["count"] else third["count"],
               "checks": {check: (a[0] if agree(a[0]["checks"][check], a[1]["checks"][check])
                                  else third)["checks"][check] for check in checks}}
        require(cid in results)
        pred = results[cid]
        labels(pred, checks, *window, prediction=True)
        true_count = ref["count"]
        group = ("uncountable" if true_count is None else
                 "zero" if true_count == 0 else "positive")
        counts[group] += 1
        counts[group + "_ok"] += pred["count"] == true_count
        for condition in cond:
            counts[condition] += 1
            counts[condition + "_ok"] += pred["count"] == true_count
        for check in checks:
            c = by_check[view][check]
            expected, got = ref["checks"][check], pred["checks"][check]
            for condition in cond:
                c[condition] += 1
                c[condition + "_ok"] += (got["state"] == "withhold" if expected["state"] == "unjudgeable"
                                         else agree(expected, got))
            if expected["state"] == "unjudgeable":
                c["withholding"] += 1
                c["withholding_ok"] += got["state"] == "withhold"
            else:
                c["coverage"] += 1
                answered = got["state"] != "withhold"
                c["coverage_ok"] += answered
                c[expected["state"]] += 1
                c[expected["state"] + "_ok"] += agree(expected, got)
                if answered:
                    c["agreement_given_answer"] += 1
                    c["agreement_given_answer_ok"] += agree(expected, got)
    require(set(results) == seen)
    gates = {}
    for view, counts in by_view.items():
        cases = {key: metric(counts, key, n, num, den) for key, n, num, den in [
            ("positive", 60, 95, 100), ("zero", 20, 95, 100),
            ("uncountable", 20, 1, 1), ("review_count_pairs", 100, 90, 100)]}
        conditions = {"clear": 20, "pose_occluded": 10}
        if equipment not in ("none", "machine"):
            conditions["equipment_occluded"] = 10
        if equipment == "paired_dumbbells":
            conditions.update(left_dumbbell_hidden=10, right_dumbbell_hidden=10)
        for cond, n in conditions.items():
            cases[cond] = metric(counts, cond, n, 90, 100)
        details = {check: {
            key: metric(c, key, n, num, den) for key, n, num, den in [
                ("review_pairs", 100, 90, 100), ("coverage", 60, 90, 100),
                ("agreement_given_answer", 54, 90, 100), ("meets", 20, 90, 100),
                ("cue", 20, 90, 100), ("withholding", 20, 1, 1)]
        } for check, c in by_check[view].items()}
        for check, c in by_check[view].items():
            details[check].update({cond: metric(c, cond, n, 90, 100) for cond, n in conditions.items()})
        ok = all(g["pass"] for g in cases.values()) and all(
            g["pass"] for check in details.values() for g in check.values())
        gates[view] = {"counts_and_conditions": cases, "checks": details, "pass": ok}
    return {"schema": SCHEMA, "lift": manifest["lift"], "analyzer_version": manifest["analyzer_version"],
            "dataset_version": manifest["dataset_version"], "manifest_sha256": digest(manifest),
            "views": gates, "pass": all(v["pass"] for v in gates.values())}


def _unique(pairs):
    d = dict(pairs)
    require(len(d) == len(pairs))
    return d


def cli(argv):
    if len(argv) != 2:
        print("usage: python -m app.analysis.evaluation.lift_validation LABELS.json OUTPUTS.json", file=sys.stderr)
        return 2
    try:
        report = score(*(json.loads(Path(p).read_text(encoding="utf-8"),
                                    object_pairs_hook=_unique) for p in argv))
    except (OSError, TypeError, ValueError, RecursionError):
        # Do not print paths, individual IDs or private evidence on failure.
        print("Invalid or unreadable evidence; no release decision.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:]))
