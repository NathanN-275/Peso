# Lift release evidence (v1)

This offline gate scores **one lift, one analyzer build, and explicitly listed views/checks**. It does not train a model, read videos, enable production support, or certify a lift as safe. A count-only scope lists an empty check map. A pass in that scope is not approval for coaching. A side-view result says nothing about diagonal.

## Collect and freeze before examining model outputs

1. Declare the lift, equipment, supported views, check IDs/versions and the exact analyzer build. Write a lift-specific reference rubric: start/finish phases, what counts as a completed rep, what a partial or interrupted attempt means, when each technique cue applies, and which signals must be visible. A missed joint must not automatically suppress an unrelated observable check. Decide how to handle a set truncated mid-rep before viewing results. Do not claim diagnosis, injury prevention, or overall safety.
2. Use only real recordings with documented, unrevoked permission for this specific evaluation. Keep originals, correspondence, reviewer credentials, and the private consent/retention registry outside the repo. Use stable pseudonymous IDs, including a consent record reference. Validate that consent covers the motions, all participants and reviewers, retention period and reporting. Never treat presence in Git, public availability or a software license as permission. Recheck revocations before using a report. Keep any output containing labels or runtime traces off Git.
3. Partition **by lifter**, not by clip. Include everybody seen in training, tuning, pilots, or regression in the development roster. Choose one unique held-out lifter per clip in this v1 gate, across all views of the lift. Reject alternate cuts/mirrors of the same source. Keep the asset inventory and duplicate detection in the private dataset registry. No tuning, threshold selection or fixture construction on the test pool. Lock the views/checks, roster, strata, adjudicated reference and manifest hash before prediction. A failed candidate is development feedback; a later release bid needs a new untouched holdout, not a tuned rerun presented as independent evidence.
4. Per supported view, use at least **60 positive sets, 20 independently confirmed zero-rep controls, and 20 clips whose rep count genuinely cannot be judged**. These are disjoint. Include short/long sets appropriate to the lift, partial attempts, varied tempos, body sizes, framing, lighting, racks and real phone-camera setups. Prespecify the mix rather than drawing negatives only from easy examples. Within those cohorts require at least 20 clear and 10 pose-occluded clips; for tracked free weights also 10 equipment-occluded clips. For paired dumbbells require 10 with only the left hidden and 10 with only the right hidden (in addition to the shared equipment-occluded tag). The point is to exercise independent tracking, not penalize an observable hand for an obscured one. Machine/bodyweight cases do not require free-weight visibility.
5. Use **two qualified, independent reviewers blinded to the analyzer and each other**. Before scoring, freeze one representative time window per clip for all checks (e.g., a randomly prespecified rep or comparable negative-control interval); include a diverse set of phases across clips. Mark the full clip's exact count, or null when genuinely uncountable, independently of that window. In the window, label each check as meets, cue or unjudgeable. For a cue, mark a single anchor in integer milliseconds. Align rubrics to a particular event; multiple different intended cues must be separate check IDs. Independent reviewers agree on a cue only with the same state and timestamps within **500 ms inclusive**. Use a third distinct, blinded qualified reviewer for disagreements. Their values resolve disputed fields only; matching fields keep the first reviewer's value. An unresolved split is invalid evidence. Record reviewer qualifications, independence and source timestamps in the restricted review system.
6. For **each check and view**, collect at least 60 judgeable windows (at least 20 meets and 20 cue) and 20 unjudgeable windows. Oversample as needed; 100 clips is a floor, not always sufficient. For count-only, no windows are used to claim technique agreement. A small pilot using development participants can debug rubrics and adapters but is not a shipping gate.

## File contract

Private UTF-8 JSON only, no raw media paths/URLs, names or contact details. Unknown fields and duplicate JSON object keys are rejected. UTF-8 JSON text is accepted; references/identifiers must be ASCII letters, numbers, hyphen or underscore (1–80 characters). Do not put identifying information in token fields. The gate validates structure and declared evidence, **not the truth of an attestation**: the release owner independently verifies rights, qualification, dataset freeze, source integrity and split roster against private records.

`LABELS.json` fields:

| Field | Shape |
| --- | --- |
| schema | `peso.lift-validation.v1` |
| lift, analyzer_version, dataset_version | Registered lift ID, immutable build ID and frozen dataset ID. |
| equipment | `none`, `machine`, `barbell`, `single_dumbbell` or `paired_dumbbells`. |
| evidence_kind, review_protocol | `heldout_real_video`, `blinded_independent_qualified_v1`. |
| views | Map from supported `side`, `front` or `diagonal` to a map of check ID → revision ID. |
| development_lifters, reviewers | Lists of distinct pseudonymous IDs; at least two reviewers. |
| clips | Array of distinct records described below. |

Each clip: `id`, `lifter`, `consent_ref`, `view`, `conditions`, `window_ms` (two increasing nonnegative clip-relative millisecond offsets), `reviews` (two records), and `adjudication` (null for agreement, one third record otherwise). Conditions: `clear` alone, or one or more of `pose_occluded`, `equipment_occluded`, `left_dumbbell_hidden`, `right_dumbbell_hidden`. The last two are mutually exclusive, only for paired dumbbells and require `equipment_occluded`. Each review: `reviewer`, `count` (nonnegative integer or null), `checks` (exact IDs declared for this view). Each check: `state` and `at_ms` (timestamp inside the frozen window for cue; null otherwise).

`OUTPUTS.json` contains `schema`, `analyzer_version`, `manifest_sha256` and `results` (object mapping **every** clip ID to `{count, checks}`). The hash is computed via `app.analysis.evaluation.lift_validation.digest(manifest)`: SHA-256 of sorted, compact, ASCII-escaped JSON. Bind outputs to the pre-recorded freeze hash; do not expose labels to the inference runner. Output `count: null` is abstention, not zero. Each predicted check contains `state`, `at_ms` and `confidence`. Definitive `meets` or `cue` requires `Reliable`. Non-definitive `Limited` and `Unreliable` emit `withhold`. If the runtime made multiple/conflicting definitive claims about the same check in one selected window, the adapter emits `conflicting`/`Reliable` with null timestamp: never select the closest/best claim. Never infer `meets` from silence. Unknown checks or unsupported views are outside the declared scope, not new capabilities. Explicitly materialize crashes or missing usable results as abstentions; a missing, extra or miskeyed record is invalid.

## Decision and limits

- **Rep count:** exact whole-video equality on at least 95% of positive videos. Overcounts and undercounts cannot cancel; abstentions miss. Zero-control accuracy separately ≥95%; uncountable clips 100% abstention.
- **Reviewability:** ≥90% raw independent reviewer agreement on counts and on each check, prior to adjudication.
- **Technique:** ≥90% of judgeable windows receive a definitive answer, ≥90% agreement among answered judgeable windows (at least 54), and ≥90% correct separately across **all** reference meets and cue windows (abstentions count as misses). Timestamp tolerance is inclusive ±500 ms. All unjudgeable windows must withhold. Always withholding fails just as always guessing does.
- **Strata:** ≥90% correct counts and correctly reported or withheld checks inside every required condition bucket. All requirements pass within each **individual view and check**; pooled averages cannot rescue a failing view or check. Lower-confidence cases outside the declared camera scope still require routing/withholding integration tests.
- These thresholds are preregistered **sample point estimates**, not lower confidence bounds or a guarantee about the population. The report includes numerators and denominators. For research reporting, include a binomial interval (and explicitly address targeted sampling); review result stratification before enabling a feature. Arbitrary mistakes within the 500 ms tolerance or outside a sampled window are not disproven by this gate. Evaluate whole-set false cue burden separately when developing feedback policy. This count/technique gate does not test phase timing, cross-lift regressions, camera inference, UI, or the public API by itself. For Olympic lifts the separate phase gate below is also required.

Run from `backend/` with a configured local interpreter:

```sh
python -B -m pytest -s -p no:cacheprovider tests/test_lift_validation.py
python -B -m app.analysis.evaluation.lift_validation /private/LABELS.json /private/OUTPUTS.json
```

Exit **0**: this declared evidence gate passed. **1**: structurally valid but below a threshold. **2**: invalid or unreadable evidence (no decision). Output is aggregate; it does not identify individual lifters, clips or consent references. Pin the manifest/hash and prediction export alongside the release record, not in source control. Production eligibility also requires the real pipeline export for the pinned build, profile/check version comparison, local lift and regression tests, and separate sign-off. No switch is flipped by this CLI.

**Existing fixtures are not release evidence.** The six pressing benchmark cases have null reference counts; side-squat pose fixtures explicitly say synthetic; the tracking annotation manifest calls the seven repository videos development/regression and the five unseen slots missing. None of those manifests establish permission or qualified feedback labels for this gate. The Python unit and command-line integration tests generate synthetic metadata in memory/temporary files to test scoring only.

## Additional Olympic phase gate (v1)

For Olympic releases run **both** the count/technique and phase gates. Both must pass for the exact same held-out lift, views, dataset, and analyzer build. The combined report always sets `release_authorized: false`; deployment or availability changes still need evidence review and separate sign-off.

| Lift ID | Required ordered phase IDs |
| --- | --- |
| `clean`, `power_clean`, `hang_clean`, `squat_clean` | `pull`, `turnover`, `catch`, `recovery` |
| `jerk` | `dip`, `drive`, `catch`, `recovery` |
| `clean_and_jerk` | `clean_pull`, `clean_turnover`, `clean_catch`, `clean_recovery`, `jerk_dip`, `jerk_drive`, `jerk_catch`, `jerk_recovery` |
| `snatch` | `floor_setup`, `pull`, `turnover`, `overhead_catch`, `recovery` |
| `power_snatch` | `floor_setup`, `pull`, `turnover`, `high_overhead_catch`, `recovery` |
| `hang_snatch` | `hang_setup`, `pull`, `turnover`, `overhead_catch`, `recovery` |

Write the lift- and camera-specific reference rubric for phase boundaries before collecting predictions. Freeze one prespecified complete attempt or matched control window per clip, including deliberately partial attempts. Use source-relative integer milliseconds, not timestamps shifted after trimming. On all nine lifts the observed pull/drive and turnover must be distinguishable from the receiving position and completed recovery. For clean variants the floor versus hang start and the high versus squat catch must separately be supported by the rubric, variant-negative controls and base count gate; the current clean runtime does not emit a setup interval. No phase claim is allowed from inferred equipment alone. Keep the base protocol for independent, qualified, blinded review and consent; the phase first two reviewers must match each count clip's first two reviewers. A third blinded reviewer resolves only disputed phase labels. Freeze these files before running the pinned export.

- `PHASE_LABELS.json`: `schema` (`peso.olympic-phase-validation.v1`), `count_manifest_sha256` (hash of the exact original `LABELS.json`), `phase_rule_version` (pinned rubric/analyzer phase revision token), `clips` (object for exactly the same clip IDs). Each clip holds `attempt_ms` as two increasing offsets, `reviews` as two `{reviewer, phases}` records, and `adjudication` (same shape; null unless at least one phase is disputed).
- Each `phases` map contains every exact phase ID from the table, each with `state` (`present`, `absent`, `unjudgeable`) and `interval_ms` (null unless present, when it is the two anchored offsets inside the attempt). Phases must be chronological and non-overlapping. Zero-length points are allowed for instantaneous transitions. Use `absent` only when footage is clear enough to rule out the phase, and `unjudgeable` when the needed pose, equipment, or clip coverage is missing.
- `PHASE_OUTPUTS.json`: `schema` as above, `phase_manifest_sha256` (canonical `digest`), exact `analyzer_version`, exact `phase_rule_version`, and `results` (clip ID to phase map). Predictions use `present`, `absent`, or `withhold`; withhold if evidence doesn't support an explicit label, not merely if no complete rep was returned. Export one attempt using only the preselected window, not whichever predicted interval is closest to ground truth. An adapter must not quietly discard conflicting calls or infer absence from omission.
- For a present phase, both anchors must be within **±250 ms inclusive**, and non-instantaneous intervals must have **intersection over union ≥50%**. For a point transition, the two anchors alone are compared. Raw reviewer agreement uses the same matching rule. Wrong, missing/withheld, or late calls on visible examples are misses.
- Per view and phase: at least 30 present (≥90% right), 20 absent (≥90%), and 20 unjudgeable (100% withholding); ≥90% independent reviewer agreement (≥100 paired labels); ≥90% reporting coverage across at least 50 visible examples. The base clear, pose-occluded and equipment-occluded sample floors also apply per phase with ≥90% correct assessment or correct withholding. Do not inflate accuracy by counting absent/control clips as correctly timed intervals. These are prespecified sample thresholds, not population guarantees. A failed phase or view cannot be rescued by pooling phases or camera views.

```sh
python -B -m pytest -s -p no:cacheprovider tests/test_olympic_phase_validation.py
python -B -m app.analysis.evaluation.olympic_phase_validation \
  /private/LABELS.json /private/OUTPUTS.json \
  /private/PHASE_LABELS.json /private/PHASE_OUTPUTS.json
```

Exit 0 indicates both evidence gates passed, 1 means at least one missed a threshold, and 2 means invalid/unreadable evidence; none changes feature availability. There is no real held-out, reviewer-labeled Olympic phase corpus or phase export shipped in this branch; all local phase tests are synthetic contract tests.
