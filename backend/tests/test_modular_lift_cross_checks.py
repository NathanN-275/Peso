"""Cross-family release firebreaks. Passing means software works, not validated coaching."""
import os
from importlib import import_module
from math import cos, radians, sin
from pkgutil import iter_modules

import pytest

from app.analysis.modular_lifts import rules
from app.analysis.modular_lifts.catalog import GROUPS, LIFTS
from app.analysis.modular_lifts.evidence import observed_equipment
from app.analysis.modular_lifts.runner import analyze_experimental


# Independent locked manifest from the product plan: do not derive this from either
# GROUPS or modules. Otherwise accidentally deleting a lift from both would pass.
PLANNED = frozenset("""
back_squat front_squat goblet_squat box_squat zercher_squat bulgarian_split_squat
conventional_deadlift sumo_deadlift romanian_deadlift trap_bar_deadlift
barbell_bench_press incline_barbell_bench_press dumbbell_bench_press incline_dumbbell_bench_press dips
overhead_press dumbbell_shoulder_press seated_shoulder_press push_press
barbell_row dumbbell_row cable_row pull_up chin_up lat_pulldown
walking_lunge reverse_lunge hip_thrust leg_press leg_extension leg_curl calf_raise
clean power_clean hang_clean squat_clean snatch power_snatch hang_snatch jerk clean_and_jerk
""".split())
INSTALLED = frozenset(info.name for info in iter_modules(rules.__path__)
                      if not info.name.startswith("_"))


def movement(visibility=1.0):
    """Fabricated moving arms/legs, useful to expose accidental reliance on hidden poses."""
    frames = []
    for i, degree in enumerate((165, 140, 117, 88, 115, 140, 165)*2):
        a = radians(degree)
        points = {}
        for side, dx in (("left", -.03), ("right", .03)):
            for joint, x, y in (
                ("shoulder", .40, .26), ("elbow", .40, .40),
                ("wrist", .40+.12*sin(a), .40-.12*cos(a)), ("hip", .47, .55),
                ("knee", .47, .71), ("ankle", .47+.13*sin(a), .71-.13*cos(a)),
            ):
                points[f"{side}_{joint}"] = {"x": x+dx, "y": y, "visibility": visibility}
        frames.append({"timestamp_ms": i*100, "landmarks": points})
    return frames


def test_catalog_matches_planned_canonical_names_and_disallows_stray_rule_modules():
    assert len(PLANNED) == 41
    assert LIFTS == PLANNED
    assert INSTALLED, "No lift modules installed in this checkout"
    assert not INSTALLED - PLANNED, f"Unregistered rule modules: {sorted(INSTALLED - PLANNED)}"


def test_final_integration_contains_all_planned_rules():
    missing = sorted(PLANNED - INSTALLED)
    if missing and os.environ.get("PESO_REQUIRE_ALL_LIFTS") != "1":
        pytest.skip("Partial worktree, missing: " + ", ".join(missing))
    assert not missing, "Final integration missing rule modules: " + ", ".join(missing)


@pytest.mark.parametrize("slug", sorted(INSTALLED))
def test_each_installed_rule_loads_by_exact_name_with_version_and_release_gate(slug):
    module = import_module(f"{rules.__name__}.{slug}")
    families = [key for key, values in GROUPS.items() if slug in values]
    assert len(families) == 1
    assert module.RULE["slug"] == slug and module.RULE["family"] == families[0]
    result = analyze_experimental(slug, [])
    assert result["lift"] == slug
    assert result["rule_version"] == module.RULE["version"]
    assert result["family"] == module.RULE["family"]
    assert result["public_coaching"] is False
    assert result["availability"] == "experimental"


@pytest.mark.parametrize("slug", sorted(INSTALLED))
@pytest.mark.parametrize("condition", ("empty", "occluded", "unsupported_camera"))
def test_untrustworthy_local_inputs_do_not_assert_definitive_technique(slug, condition):
    frames = [] if condition == "empty" else movement(.01 if condition == "occluded" else .99)
    view = "ceiling" if condition == "unsupported_camera" else "side"
    result = analyze_experimental(slug, frames, view=view, aspect_ratio=16/9)
    assert result["public_coaching"] is False
    assert result["angle_advisory"]["used_for_dispatch"] is False
    if condition != "unsupported_camera":
        assert not result["reps"], f"{slug} counted a rep without visible body or equipment"
    for check in result["checks"]:
        assert check["confidence"] != "reliable", (slug, condition, check)
        assert check.get("assessment") is None, (slug, condition, check)


@pytest.mark.parametrize("slug", sorted(INSTALLED))
def test_rejected_equipment_cannot_improve_output_of_any_installed_rule(slug):
    # Compare full output, not just a confidence or flag. Wrist proxies and invalid
    # samples cover a complete time span so they could otherwise resemble real motion.
    frames = movement()
    bad_points = []
    for frame in frames:
        t = frame["timestamp_ms"]
        p = dict(timestamp_ms=t, x=.51, y=frame["landmarks"]["left_wrist"]["y"],
                 source="observed", confidence=.95)
        bad_points.extend(({**p, "source": "wrist_proxy"}, {**p, "source": "interpolated"},
                           {**p, "x": float("nan")}, {**p, "confidence": .49},
                           {**p, "timestamp_ms": -1}, {**p, "y": 2.7}))
    bad = {name: bad_points for name in ("barbell", "left_dumbbell", "right_dumbbell")}
    assert observed_equipment(bad) == {}
    assert analyze_experimental(slug, frames, equipment=bad) == analyze_experimental(slug, frames)
