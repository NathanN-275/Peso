import copy
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import private_api_release_preflight as preflight


REPO = Path(__file__).resolve().parents[1]
CANDIDATE = "a" * 40
MAIN = "b" * 40
PRIOR = "c" * 40
SERVICE = "srv-" + "a" * 20
ROLLBACK_SERVICE = "srv-" + "b" * 20


def fake_objects(_, *cmd):
  if cmd[:2] == ("cat-file", "-t"):
    return b"commit\n"
  if cmd[0] == "ls-tree":
    return b"100644 blob def\t" + cmd[-1].encode()
  if cmd[:2] == ("cat-file", "blob"):
    return cmd[-1].encode()
  raise AssertionError("Unexpected Git operation")


def plan_args():
  return dict(candidate_sha=CANDIDATE, reviewed_main_sha=CANDIDATE, api_service_id=SERVICE,
              rollback_service_id=ROLLBACK_SERVICE, rollback_deploy_id="dep-prior",
              rollback_sha=PRIOR)


def evidence():
  plan = preflight.plan_release(REPO, **plan_args())
  return {"plan": plan, "plan_sha256": preflight.digest(plan),
          "readback": {"candidate_sha": CANDIDATE, "service_id": SERVICE,
                       "service_type": "pserv", "deployment_id": "dep-candidate",
                       "rollback": dict(plan["rollback"]), "controls": dict(plan["required_readback"])}}


class Preflight(unittest.TestCase):
  def setUp(self):
    git_mock = patch.object(preflight, "git", side_effect=fake_objects)
    self.git = git_mock.start()
    self.addCleanup(git_mock.stop)
    blueprint = hashlib.sha256(f"{CANDIDATE}:{preflight.BLUEPRINT}".encode()).hexdigest()
    pin = patch.object(preflight, "REVIEWED_BLUEPRINT_SHA256", blueprint)
    pin.start()
    self.addCleanup(pin.stop)

  def test_preprovisioning_source_review_cannot_satisfy_planner_or_verifier(self):
    source = preflight.inspect_source(REPO, candidate_sha=CANDIDATE, reviewed_main_sha=CANDIDATE)
    self.assertEqual(set(source), {"operation", "candidate_sha", "artifact_sha256", "approval_granted"})
    self.assertIs(source["approval_granted"], False)
    self.assertEqual(source["operation"], "local_source_review_only")
    for field in ("api_service_id", "rollback_service_id", "rollback_deploy_id", "rollback_sha"):
      with self.subTest(field=field), self.assertRaises(preflight.Blocked):
        preflight.plan_release(REPO, **{**plan_args(), field: ""})
    with self.assertRaises(preflight.Blocked):
      preflight.verify_readback(REPO, source)

  def test_only_local_git_state_and_exact_committed_bytes_are_used(self):
    args = plan_args()
    first = preflight.plan_release(REPO, **args)
    self.assertEqual(first, preflight.plan_release(REPO, **args))
    self.git.assert_any_call(REPO, "cat-file", "-t", CANDIDATE)
    self.assertEqual(first["candidate_sha"], first["reviewed_main_sha"])
    for name, sha in first["artifact_sha256"].items():
      self.assertEqual(sha, hashlib.sha256(f"{CANDIDATE}:{name}".encode()).hexdigest())
    self.assertEqual(set(first["artifact_sha256"]), set(preflight.ARTIFACTS))
    self.assertEqual(set(first["separate_approvals"]),
                     {"api_deployment", "database_migrations", "worker_activation", "web_publish"})

  def test_invalid_id_or_unavailable_candidate_blocks_plan(self):
    with self.assertRaises(preflight.Blocked):
      preflight.plan_release(REPO, **{**plan_args(), "candidate_sha":"main"})
    self.assertEqual(self.git.call_count, 0)
    self.git.side_effect = preflight.Blocked("Local object is unavailable.")
    with self.assertRaises(preflight.Blocked):
      preflight.plan_release(REPO, **plan_args())

  def test_absent_or_nonregular_artifacts_fail(self):
    def fake(repo, *cmd):
      if cmd[:2] == ("ls-tree", CANDIDATE):
        return b"120000 blob def\tlink"
      return fake_objects(repo, *cmd)
    self.git.side_effect = fake
    with self.assertRaisesRegex(preflight.Blocked, "regular file"):
      preflight.plan_release(REPO, **plan_args())

  def test_unreviewed_blueprint_stops_plan_even_at_exact_caller_pin(self):
    def fake(repo, *cmd):
      if cmd == ("cat-file", "blob", f"{CANDIDATE}:{preflight.BLUEPRINT}"):
        return b"services:\n  - type: web\n  - type: worker\n"
      return fake_objects(repo, *cmd)
    self.git.side_effect = fake
    with self.assertRaisesRegex(preflight.Blocked, "reviewed private API-only"):
      preflight.plan_release(REPO, **plan_args())

  def test_even_ancestor_candidate_cannot_replace_reviewed_main(self):
    with self.assertRaisesRegex(preflight.Blocked, "exact reviewed main"):
      preflight.plan_release(REPO, **{**plan_args(), "candidate_sha": PRIOR})
    self.assertEqual(self.git.call_count, 0)
    sample = evidence()
    sample["plan"]["candidate_sha"] = PRIOR
    sample["plan_sha256"] = preflight.digest(sample["plan"])
    with self.assertRaisesRegex(preflight.Blocked, "exact reviewed main"):
      preflight.verify_readback(REPO, sample)

  def test_upload_admission_and_independent_blueprint_review_must_be_explicit(self):
    for key in ("upload_reservations_enabled", "upload_admission_open", "blueprint_structure_reviewed"):
      sample = evidence()
      del sample["readback"]["controls"][key]
      with self.assertRaises(preflight.Blocked):
        preflight.verify_readback(REPO, sample)
    for key in ("upload_reservations_enabled", "upload_admission_open"):
      sample = evidence()
      sample["readback"]["controls"][key] = True
      with self.subTest(key=key), self.assertRaisesRegex(preflight.Blocked, "controls"):
        preflight.verify_readback(REPO, sample)

  def test_matching_readback_is_not_approval(self):
    output = preflight.verify_readback(REPO, evidence())
    self.assertEqual(output["result"], "local_readback_matches_plan")
    self.assertIs(output["approval_granted"], False)

  def test_unsafe_runtime_values_or_mismatched_provider_readback_fail(self):
    cases = []
    sample = evidence()
    for flag, expected in sample["readback"]["controls"].items():
      for unsafe in (not expected, int(expected), None):
        altered = copy.deepcopy(sample)
        altered["readback"]["controls"][flag] = unsafe
        cases.append((flag, altered))
    for field, value in (("service_type", "web"), ("service_id", ROLLBACK_SERVICE),
                         ("candidate_sha", MAIN), ("deployment_id", "live")):
      altered = copy.deepcopy(sample)
      altered["readback"][field] = value
      cases.append((field, altered))
    altered = copy.deepcopy(sample)
    altered["readback"]["rollback"]["deployment_id"] = "dep-other"
    cases.append(("rollback_mutated", altered))
    altered = copy.deepcopy(sample)
    del altered["readback"]["controls"]["blueprint_auto_sync_enabled"]
    cases.append(("missing_control", altered))
    altered = copy.deepcopy(sample)
    altered["readback"]["provider_metadata"] = {}
    cases.append(("unknown_field", altered))
    for name, case in cases:
      with self.subTest(name=name), self.assertRaises(preflight.Blocked):
        preflight.verify_readback(REPO, case)

  def test_tampering_detected_even_if_plan_is_rehashed(self):
    for field in ("artifact_sha256", "required_readback", "separate_approvals"):
      sample = evidence()
      sample["plan"][field] = {}
      sample["plan_sha256"] = preflight.digest(sample["plan"])
      with self.assertRaises(preflight.Blocked):
        preflight.verify_readback(REPO, sample)
    sample = evidence()
    sample["plan_sha256"] = "0" * 64
    with self.assertRaises(preflight.Blocked):
      preflight.verify_readback(REPO, sample)

  def test_parser_rejects_malformed_or_duplicate_json_without_echo(self):
    for data in (b"{reading", b'{"plan":{},"plan":{}}', b'{"secret":NaN}', b"x" * (preflight.MAX_INPUT+1)):
      output, error = io.StringIO(), io.StringIO()
      with redirect_stdout(output), redirect_stderr(error):
        self.assertEqual(preflight.main(["verify"], repo=REPO, stream=io.BytesIO(data)), 1)
      self.assertIn("No approval granted.", error.getvalue())
      self.assertNotIn("secret", error.getvalue())
      self.assertEqual(output.getvalue(), "")

  def test_cli_roundtrip_needs_no_file_write(self):
    args = ["plan"]
    for field, value in plan_args().items():
      args += ["--" + field.replace("_","-"), value]
    plan_stdout = io.StringIO()
    with redirect_stdout(plan_stdout):
      self.assertEqual(preflight.main(args, repo=REPO), 0)
    record = json.loads(plan_stdout.getvalue())
    record["readback"] = evidence()["readback"]
    verify_stdout = io.StringIO()
    with redirect_stdout(verify_stdout):
      self.assertEqual(preflight.main(["verify"], repo=REPO,
                                      stream=io.BytesIO(json.dumps(record).encode())), 0)
    self.assertIs(json.loads(verify_stdout.getvalue())["approval_granted"], False)


class GitBoundary(unittest.TestCase):
  def test_reviewed_blueprint_pin_matches_the_source_file(self):
    self.assertEqual(hashlib.sha256((REPO / preflight.BLUEPRINT).read_bytes()).hexdigest(),
                     preflight.REVIEWED_BLUEPRINT_SHA256)

  def test_git_blocks_network_lazy_fetch_and_override(self):
    with patch.dict(preflight.os.environ, {"GIT_DIR": "other"}):
      with patch.object(preflight.subprocess, "run",
                        return_value=subprocess.CompletedProcess([], 0, stdout=b"commit")) as run:
        preflight.git(REPO, "cat-file", "-t", MAIN)
    args, kwargs = run.call_args
    self.assertIn("protocol.allow=never", args[0])
    self.assertEqual(kwargs["cwd"], REPO)
    self.assertEqual(kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
    self.assertNotIn("GIT_DIR", kwargs["env"])


if __name__ == "__main__":
  unittest.main()
