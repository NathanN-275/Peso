# Local modular lift analysis: operator guide

**This is an offline engineering workflow, not a release.** A catalog entry, implemented rule, counted rep, passing test, or successful evidence report does not enable public coaching. The user-selected legacy analyzers retain their separate behavior. Do not present experimental output as personalized coaching, upload private clips, or change an upload allowlist to try a lift.

## Pick the checkout and scope

1. Use a dedicated worktree, not the developer’s active working copy. Inspect `git status --short --branch` and `git worktree list` first. Keep lift-specific rules and tests on `peso/lift-<hyphenated-slug>`; share invariants on the family branch rather than copying thresholds to unrelated exercises.
2. For a change to one lift, run its rule tests and the associated family tests in that worktree. For cross-family checks, merge the exact reviewed family/lift commits into a **separate local integration branch**. Record the commit with `git rev-parse HEAD` alongside test results. Do not push, deploy, or merge to the default branch as part of these checks.
3. Activate the existing backend virtual environment and run from `backend/`. The interpreter must have the repo’s backend dependencies. Unit and dry-run analysis do not need cloud credentials or a running server.

## Run the local checks

```sh
# From backend/, using the local venv:
python -B -m pytest -s -p no:cacheprovider tests/test_modular_lift_cross_checks.py

# Final integration: fail and name each missing rule rather than skipping a partial family.
PESO_REQUIRE_ALL_LIFTS=1 python -B -m pytest -s -p no:cacheprovider tests/test_modular_lift_cross_checks.py

# On the complete integration branch, run the legacy dispatch and shared contracts too.
python -B -m pytest -s -p no:cacheprovider tests/test_modular_lift_dispatch.py tests/test_modular_lift_framework.py
```

The default cross-check compares the catalog against an independent 41-name manifest and exercises every *installed* rule. A partial branch skips the completeness assertion and lists what is absent with `pytest -rs`; it is not a 41-lift pass. Both modes verify exact rule IDs, families and versions, blocked public coaching, withholding on poor inputs, and rejection of malformed or proxy equipment. These common tests complement, rather than replace, positive and negative motion tests for each individual lift.

For all backend regressions run `python -B -m pytest -s -p no:cacheprovider` from the prepared local test environment. Unlike pure rule tests, unrelated backend tests can require dummy test settings, writable temporary directories and permission to launch and stop child processes. Use local test settings, **not live service credentials**. Report failed or skipped tests and compare suspected environment failures against the same unmodified baseline and local conditions.

## Analyze an input without exposing a public endpoint

Use the Python entry point from the backend environment. This no-evidence example checks availability, not accuracy:

```python
from app.analysis.modular_lifts.runner import analyze_experimental

result = analyze_experimental("dumbbell_bench_press", [], view="side")
print(result["availability"], result["public_coaching"], result["checks"])
```

For motion, pass strictly increasing frame `timestamp_ms` values and a `landmarks` mapping of joint names to normalized `x`, `y`, and `visibility`. Times are milliseconds relative to the same recording, not epoch times. Equipment is optional and independent: `barbell`, `left_dumbbell`, and `right_dumbbell` each take their own timestamped points. Supply directly observed or manually marked points (accepted source names are listed in the [runner contract](../../backend/app/analysis/modular_lifts/README.md)). A wrist, interpolated estimate or stale detection is not an observation, even if relabeled. Do not duplicate the visible dumbbell into the hidden hand. Empty or occluded data is not evidence that the lifter did zero reps.

On an integration checkout containing the local-input adapter, run:

```sh
python -B -m app.analysis.modular_lifts.local_input --help
python -B -m app.analysis.modular_lifts.local_input --lift dumbbell_row --view side --trace pose.json --tracks equipment.json
python -B -m app.analysis.modular_lifts.local_input --lift conventional_deadlift --view side --video clip.mp4
```

Both paths are local and emit JSON. [Input schemas, model and codec requirements](../../backend/app/analysis/modular_lifts/LOCAL_INPUT.md) describe how to supply a pose trace, direct equipment sidecar or attributed detector observations. Video requires the pinned CPU model already installed; it does not automatically download models or run an equipment detector. If this adapter is absent from a partial family branch, use the Python runner instead of a production upload. Keep input media, private pose traces, and outputs outside Git.

## Interpret results and release evidence

- `public_coaching: false` is intentional. The envelope records lift, rule version and schema version. Rep intervals and phase boundaries must be ordered; technique checks have their own timestamp and confidence. **Reliable** means the rule has enough input for that check, not that its real-world accuracy is independently established. **Limited** means only the qualified observation is supported. **Unreliable** means withhold the assessment; do not turn it into a corrective cue.
- The manual view controls the local request. The camera advisory does not switch analyzers. Pass the displayed image’s width/height ratio as `aspect_ratio` if known and account for rotation first. Cropping, perspective, camera roll, frontal/rear ambiguity and side-on overlap can distort 2-D angles and paths. Do not interpret a 2-D estimate as a calibrated 3-D joint angle or a projected torso angle as a measured bench angle. Unsupported/diagonal configurations need separate validation, not a guessed remapping to side.
- Before any availability change, freeze the exact lift build, declared views, check revisions, cohort and scoring method. Use held-out, consenting lifters distinct from development, blinded independent qualified reviewers, and per-view/per-check reports. Require at least **95% rep-count accuracy**, **90% technique agreement** and reliable withholding under the detailed protocol in [Lift release evidence](lift-validation.md). Olympic lifts additionally require **phase-by-phase** review; aggregate counts and a few example clips cannot certify phase boundaries. A missing permission, label, view, stratum or reviewer is a blocker, not a passing score.
- Run the evidence scorer from `backend/`: `python -B -m app.analysis.evaluation.lift_validation /private/LABELS.json /private/OUTPUTS.json`. Exit 0 means the **declared evidence gate** passed; exit 1 means a threshold failed; exit 2 means invalid evidence. Separately verify consent, qualifications, integrated behavior and release sign-off. This command does not publish or enable anything.
