"""Offline Peso private API release planner and readback comparator.

`inspect-source` reviews committed inputs without requiring or simulating service IDs.
`plan` emits {plan, plan_sha256}. `verify` reads one JSON object on stdin:
{plan, plan_sha256, readback}. Readback is a sanitized local operator record,
not a provider response authenticated by this script. This tool makes no
provider calls. Revalidate the reviewed main SHA through separate read-only
GitHub evidence before planning; the local tool cannot establish freshness.

Artifact hashes pin bytes, not live topology. The source Blueprint must
match the reviewed API-only design exactly. A Blueprint change requires
fresh independent structural review before changing the pin. Record that
review before marking blueprint_structure_reviewed true. Do not infer live
network visibility, rollout controls or authorization from the hash alone.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "peso.private-api-release.v3"
BLUEPRINT = "render-public-beta.yaml"
# One private Render service (pserv), with upload reservations off.
REVIEWED_BLUEPRINT_SHA256 = "ba2609cef854027938d489dc5ee87c25822cff3b32ed7ca774a305fee6bc9428"
ARTIFACTS = ("Dockerfile.mvp", BLUEPRINT, "config/web-mvp-migrations.json")
CONTROLS = {
  "api_ready": True,
  "region_virginia_verified": True,
  "public_endpoint_present": False,
  "private_tls_verified": True,
  "unauthorized_device_denied": True,
  "analysis_intake_enabled": False,
  "api_auto_deploy_enabled": False,
  "blueprint_auto_sync_enabled": False,
  "blueprint_structure_reviewed": True,
  "signup_enabled": False,
  "private_media_enabled": False,
  "upload_reservations_enabled": False,  # Effective API environment.
  "upload_admission_open": False,  # Independent persisted database state.
  "analysis_worker_active": False,
  "web_published_by_release": False,
  "migrations_applied_by_release": False,
  "migration_compatibility_reviewed": True,
  "rollback_health_and_compatibility_verified": True,
}
APPROVALS = ("api_deployment", "database_migrations", "worker_activation", "web_publish")
SHA = re.compile(r"[0-9a-f]{40}\Z")
SERVICE = re.compile(r"srv-[a-z0-9]{20}\Z")
DEPLOY = re.compile(r"dep-[a-z0-9]{1,60}\Z")
MAX_INPUT = 64 * 1024


class Blocked(ValueError):
  """Incomplete or mismatched evidence. No operation may follow by implication."""


def require(condition, reason):
  if not condition:
    raise Blocked(reason)


def fields(obj, keys):
  require(isinstance(obj, dict) and set(obj) == set(keys.split()), "Unexpected or missing evidence fields.")


def match(value, pattern):
  return isinstance(value, str) and pattern.fullmatch(value) is not None


def canonical(value):
  return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                    allow_nan=False).encode("ascii")


def digest(value):
  return hashlib.sha256(canonical(value)).hexdigest()


def git(repo, *args):
  env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
         "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"}
  # Do not let checkout or repository environment overrides redirect the review.
  for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
               "GIT_NAMESPACE", "GIT_EXTERNAL_DIFF"):
    env.pop(name, None)
  try:
    result = subprocess.run(
      ["git", "-c", "protocol.allow=never", "-c", "core.fsmonitor=false", *args],
      cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
      stderr=subprocess.DEVNULL, check=True, timeout=8,
    )
  except (subprocess.SubprocessError, OSError):
    raise Blocked("Required reviewed commit or artifact is not available locally.") from None
  return result.stdout


def verify_commit(repo, sha):
  require(match(sha, SHA), "A full lowercase commit SHA is required.")
  require(git(repo, "cat-file", "-t", sha).strip() == b"commit", "Expected a commit object.")


def inspect_source(repo, *, candidate_sha, reviewed_main_sha):
  require(match(candidate_sha, SHA) and match(reviewed_main_sha, SHA), "A full lowercase commit SHA is required.")
  require(candidate_sha == reviewed_main_sha, "Candidate must equal the exact reviewed main commit.")
  verify_commit(repo, candidate_sha)
  provenance = {}
  for name in ARTIFACTS:
    entry = git(repo, "ls-tree", candidate_sha, "--", name)
    require(entry.startswith((b"100644 blob ", b"100755 blob ")),
            "Required committed release input is not a regular file.")
    provenance[name] = hashlib.sha256(git(repo, "cat-file", "blob", f"{candidate_sha}:{name}")).hexdigest()
  require(provenance[BLUEPRINT] == REVIEWED_BLUEPRINT_SHA256,
          "Blueprint differs from the reviewed private API-only design; require fresh structural review.")
  return {"operation": "local_source_review_only", "candidate_sha": candidate_sha,
          "artifact_sha256": provenance, "approval_granted": False}


def plan_release(repo, *, candidate_sha, reviewed_main_sha, api_service_id, rollback_service_id,
                 rollback_deploy_id, rollback_sha):
  for sha in (candidate_sha, reviewed_main_sha, rollback_sha):
    require(match(sha, SHA), "A full lowercase commit SHA is required.")
  require(candidate_sha == reviewed_main_sha, "Candidate must equal the exact reviewed main commit.")
  require(all(match(val, SERVICE) for val in (api_service_id, rollback_service_id)),
          "Exact Render API and rollback service IDs are required.")
  require(match(rollback_deploy_id, DEPLOY), "A known-good Render rollback deployment ID is required.")
  source = inspect_source(repo, candidate_sha=candidate_sha, reviewed_main_sha=reviewed_main_sha)
  verify_commit(repo, rollback_sha)
  return {
    "schema": SCHEMA,
    "operation": "local_evidence_only",
    "candidate_sha": candidate_sha,
    "reviewed_main_sha": reviewed_main_sha,
    "artifact_sha256": source["artifact_sha256"],
    "target": {"provider": "render", "environment": "production", "service_type": "pserv",
               "service_id": api_service_id},
    "rollback": {"service_id": rollback_service_id, "deployment_id": rollback_deploy_id, "source_sha": rollback_sha},
    "required_readback": dict(CONTROLS),
    "separate_approvals": list(APPROVALS),
  }


def verify_readback(repo, evidence):
  fields(evidence, "plan plan_sha256 readback")
  plan, plan_sha, readback = evidence["plan"], evidence["plan_sha256"], evidence["readback"]
  fields(plan, "schema operation candidate_sha reviewed_main_sha artifact_sha256 target rollback required_readback separate_approvals")
  fields(plan["target"], "provider environment service_type service_id")
  fields(plan["rollback"], "service_id deployment_id source_sha")
  rebuilt = plan_release(
    repo, candidate_sha=plan["candidate_sha"], reviewed_main_sha=plan["reviewed_main_sha"],
    api_service_id=plan["target"]["service_id"], rollback_service_id=plan["rollback"]["service_id"],
    rollback_deploy_id=plan["rollback"]["deployment_id"], rollback_sha=plan["rollback"]["source_sha"],
  )
  require(canonical(plan) == canonical(rebuilt) and plan_sha == digest(rebuilt),
          "Plan content or SHA-256 does not match the local reviewed source.")
  fields(readback, "candidate_sha service_id service_type deployment_id rollback controls")
  require(readback["candidate_sha"] == rebuilt["candidate_sha"], "API readback is for a different source commit.")
  require(readback["service_type"] == "pserv" and readback["service_id"] == rebuilt["target"]["service_id"],
          "API readback is not for the intended private Render service.")
  require(match(readback["deployment_id"], DEPLOY), "A concrete API deployment ID is required.")
  require((readback["service_id"], readback["deployment_id"])
          != (rebuilt["rollback"]["service_id"], rebuilt["rollback"]["deployment_id"]),
          "The recorded rollback deployment cannot also be the candidate deployment.")
  require(canonical(readback["rollback"]) == canonical(rebuilt["rollback"]),
          "Readback rollback target differs from the reviewed plan.")
  fields(readback["controls"], " ".join(CONTROLS))
  require(canonical(readback["controls"]) == canonical(CONTROLS),
          "Required private API controls or migration compatibility evidence did not match.")
  return {"schema": SCHEMA, "result": "local_readback_matches_plan", "plan_sha256": plan_sha,
          "candidate_sha": rebuilt["candidate_sha"], "approval_granted": False}


def unique(pairs):
  obj = {}
  for key, value in pairs:
    require(key not in obj, "Duplicate fields are not valid evidence.")
    obj[key] = value
  return obj


def nonfinite(_):
  raise Blocked("Nonfinite values are not valid evidence.")


def main(argv=None, *, repo=ROOT, stream=None):
  parser = argparse.ArgumentParser(description=__doc__)
  sub = parser.add_subparsers(dest="command", required=True)
  inspect = sub.add_parser("inspect-source", help="Review source only, without hosted identities or a plan.")
  for key in ("candidate-sha", "reviewed-main-sha"):
    inspect.add_argument("--" + key, required=True)
  plan = sub.add_parser("plan", help="Hash committed release inputs and record an API-only plan.")
  for key in ("candidate_sha", "reviewed_main_sha", "api_service_id", "rollback_service_id",
              "rollback_deploy_id", "rollback_sha"):
    plan.add_argument("--" + key.replace("_", "-"), required=True)
  sub.add_parser("verify", help="Read sanitized JSON evidence from stdin and compare it locally.")
  opts = vars(parser.parse_args(argv))
  command = opts.pop("command")

  try:
    if command == "inspect-source":
      report = inspect_source(repo, **opts)
    elif command == "plan":
      plan = plan_release(repo, **opts)
      report = {"plan": plan, "plan_sha256": digest(plan)}
    else:
      data = (stream if stream is not None else sys.stdin.buffer).read(MAX_INPUT + 1)
      require(len(data) <= MAX_INPUT, "Readback evidence exceeds the local input size limit.")
      obj = json.loads(data, object_pairs_hook=unique, parse_constant=nonfinite)
      report = verify_readback(repo, obj)
  except Blocked as exc:
    print(f"Blocked: {exc} No approval granted.", file=sys.stderr)
    return 1
  except (UnicodeError, ValueError, RecursionError, OSError):
    print("Blocked: Invalid or unreadable local JSON. No approval granted.", file=sys.stderr)
    return 1
  print(canonical(report).decode("ascii"))
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
