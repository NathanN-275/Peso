"""Canonical analysis IDs are separate from upload labels and release status."""

GROUPS = {
  "squat": ("back_squat", "front_squat", "goblet_squat", "box_squat", "zercher_squat"),
  "hinge": ("conventional_deadlift", "sumo_deadlift", "romanian_deadlift", "trap_bar_deadlift"),
  "press": ("barbell_bench_press", "incline_barbell_bench_press", "dumbbell_bench_press",
            "incline_dumbbell_bench_press", "dips", "overhead_press", "dumbbell_shoulder_press",
            "seated_shoulder_press", "push_press"),
  "pull": ("barbell_row", "dumbbell_row", "cable_row", "pull_up", "chin_up", "lat_pulldown"),
  "single_leg": ("bulgarian_split_squat", "walking_lunge", "reverse_lunge"),
  "legs": ("hip_thrust", "leg_press", "leg_extension", "leg_curl", "calf_raise"),
  "olympic": ("clean", "power_clean", "hang_clean", "squat_clean", "snatch", "power_snatch",
              "hang_snatch", "jerk", "clean_and_jerk"),
}
LIFTS = frozenset(slug for slugs in GROUPS.values() for slug in slugs)
ALIASES = {
  "squat": "back_squat", "deadlift": "conventional_deadlift",
  "bench_press": "barbell_bench_press", "incline_bench_press": "incline_barbell_bench_press",
}
# Do not use a suffix match: e.g. a Bulgarian split squat is not a bilateral squat.
LEGACY_SQUATS = frozenset({"squat", "front squat", "box squat", "goblet squat", "zercher squat"})
LEGACY_PRESSES = frozenset({"bench press", "incline bench press", "overhead press"})
UPLOAD_EXERCISES = LEGACY_SQUATS | LEGACY_PRESSES | {"deadlift", "romanian deadlift", "barbell row"}
UPLOAD_VIEWS = frozenset({"side", "front"})


def canonical_slug(label: str) -> str | None:
  key = "_".join(label.lower().replace("-", " ").replace("_", " ").split())
  slug = ALIASES.get(key, key)
  return slug if slug in LIFTS else None


def is_legacy_squat(label: str) -> bool:
  return label.strip().lower() in LEGACY_SQUATS
