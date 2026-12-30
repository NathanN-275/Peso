"""Compare sanitized staging receipts with a separately reviewed window. Offline only."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

from public_beta_budget_policy import ChargeSample, PROVIDERS, STOP_AT, evaluate

CONFIG = Path(__file__).resolve().parents[1] / "config"
# Published, owner-confirmed original static holding deploy; not a recreated ZIP.
HOLDING = "6afbc190c9a060d455a54082"
ROLES = ("api", "worker")
MAX_AGE = timedelta(minutes=15)
WINDOW_FIELDS = "start_utc end_utc duration_minutes ceiling_cents"
SERVICE_FIELDS = ("service_id database_url credential_project_ref auto_deploy state source_sha deploy_id "
                  "docker_command pre_deploy_command upload_reservations_enabled analysis_intake_enabled private_media_enabled")
# Match the reviewed render-public-beta-staging.yaml overrides, never the generic Docker default.
REHEARSAL_COMMAND = ("python -m uvicorn app.staging_origin:create_staging_rehearsal --factory "
                     "--host 0.0.0.0 --port 10000 --no-proxy-headers")
COMMANDS = {
    "api": ("python -m uvicorn app.staging_origin:create_staging_api --factory "
            "--host 0.0.0.0 --port 10000 --no-proxy-headers"),
    "worker": "python -m app.jobs.analysis_worker",
}
DEPLOY_TRIGGER_PROOFS = ("blueprint_sync_fenced", "deploy_hooks_fenced")
PROOFS = DEPLOY_TRIGGER_PROOFS + ("append_only_isolation_verified", "all_credential_sources_staging_only",
          "protected_all_web_aliases", "anonymous_web_denied_owner_verified",
          "api_policy_all_ingress_reviewed", "automatic_web_publication_off",
          "rollback_selectable_and_compatible", "rollback_operator_and_stop_timer_ready",
          "all_cost_sources_and_taxes_included", "window_cost_upper_bound_verified")


class Blocked(ValueError):
    """Safe, constant diagnostic; never includes input text."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def fields(record, names):
    require(type(record) is dict and set(record) == set(names.split()), "Missing or unexpected fields.")


def matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def utc(value):
    require(matches(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"), "Use UTC seconds ending in Z.")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def cents(value, positive=False):
    require(type(value) is int and (value > 0 if positive else value >= 0) and value <= 10**9,
            "Invalid integer cent amount.")
    return Decimal(value) / 100


def unique(items):
    obj = dict(items)
    require(len(items) == len(obj), "Duplicate field.")
    return obj


def read(path):
    with path.open("rb") as stream:
        data = stream.read(65537)
    require(len(data) <= 65536, "Receipt too large.")
    return json.loads(data, object_pairs_hook=unique)


DEFAULT_STAGING_API_URL = "https://api-staging.usepeso.com"
HOST_PATTERN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
# Reviewed Option A isolated health-only rehearsal API baseline (2026-12-26).
# Bootstrap deploy passed /health in 44.1s and was immediately suspended.
REVIEWED_REHEARSAL_SHA = "ac26233abe8e80d0033b4b19190f256b4e5b05b8"
# Independently reviewed (source_sha, deploy_id) of the suspended recovery API.
REVIEWED_API_RECOVERY = ("ac26233abe8e80d0033b4b19190f256b4e5b05b8", "dep-dcnjtstckfvc73e6e83g")
# Option A overrides for the separate isolated health-only rehearsal API.
REVIEWED_REHEARSAL_API_HOST = "api-staging-rehearsal.usepeso.com"
REVIEWED_REHEARSAL_API_SERVICE_ID = "srv-dcnjtsdckfvc73e6e6og"

# All staging API deployment sources through 2026-12-23 lack the staging module.
# An unlisted SHA still requires independent artifact and configuration review.
MISSING_STAGING_MODULE = (
    "3fde3b4a5723fdccad958c7dc31ba374a665f314",
    "b586bbedc45cf0b57568ccbce97059988d71f8b3",
    "1f6cf65e29c43de89abdad32bd447bb132821748",
    "77c10ca22ba1860081b60a81034d48b17b794f6f",
    "99ab4cef70cf483938f193f096e916649ba2e031",
    "a43705709d1c1652bed86ee190a2afdd3ea7fcab",
    "9f40eb526bbc118cf0927c5c55b699636874ea2d",
)


def check(plan, receipt, *, now, held=None, running=None):
    b = read(CONFIG / "staging-web-release-binding.json")
    r = read(CONFIG / "render-beta-release-binding.json")
    p = read(CONFIG / "public-beta-owner-preferences.json")
    old = read(CONFIG / "combined-web-release-binding.json")
    ref = b["supabase_url"].removeprefix("https://").removesuffix(".supabase.co")
    rehearsal = type(plan) is dict and "scope" in plan
    require(b["status"] == "private-config-verified" and r["status"] == "accepted"
            and matches(ref, r"[a-z]{20}") and ref != p["supabase_project_ref"]
            and p["monthly_budget_usd"] == STOP_AT and b["site_origin"] == "https://staging.usepeso.com"
            and b["api_url"] == DEFAULT_STAGING_API_URL and b["site_name"] == "peso-staging-web"
            and b["site_id"] != old["site_id"] and b["api_service_id"] != b["worker_service_id"]
            and all(b[k] == r[k] and b[k] not in (old["api_service_id"], old["worker_service_id"])
                    for k in ("api_service_id", "worker_service_id")), "Conflicting staging bindings.")
    expected_api_url = b["api_url"]
    expected_service_ids = {"api": b["api_service_id"], "worker": b["worker_service_id"]}
    if rehearsal and REVIEWED_REHEARSAL_API_HOST is not None:
        require(matches(REVIEWED_REHEARSAL_API_HOST, HOST_PATTERN)
                and len(REVIEWED_REHEARSAL_API_HOST) <= 253
                and not REVIEWED_REHEARSAL_API_HOST.endswith(".onrender.com"),
                "Invalid Option A rehearsal API host pin.")
        expected_api_url = f"https://{REVIEWED_REHEARSAL_API_HOST}"
    if rehearsal and REVIEWED_REHEARSAL_API_SERVICE_ID is not None:
        require(matches(REVIEWED_REHEARSAL_API_SERVICE_ID, r"srv-[a-z0-9]{20}")
                and REVIEWED_REHEARSAL_API_SERVICE_ID not in (
                    old["api_service_id"], old["worker_service_id"], b["worker_service_id"]),
                "Invalid Option A rehearsal API service pin.")
        expected_service_ids["api"] = REVIEWED_REHEARSAL_API_SERVICE_ID
    fields(plan, "source_sha window rollback" + (" scope" if rehearsal else ""))
    if rehearsal:
        require(plan["scope"] == "api-only", "Explicit API-only plan required.")
        require(REVIEWED_REHEARSAL_SHA is not None and plan["source_sha"] == REVIEWED_REHEARSAL_SHA,
                "Health-only candidate has no matching reviewed release pin.")
    fields(receipt, "phase observed_utc target_sha window web api_origin services queue proofs budget runtime")
    sha = plan["source_sha"]
    require(matches(sha, "[a-f0-9]{40}") and sha == receipt["target_sha"], "Target SHA mismatch.")
    for w in (plan["window"], receipt["window"]):
        fields(w, WINDOW_FIELDS)
        require(type(w["duration_minutes"]) is int and w["duration_minutes"] > 0, "Invalid duration.")
        cents(w["ceiling_cents"], positive=True)
    window = plan["window"]
    require(window == receipt["window"], "Window differs from independently recorded terms.")
    start, end = (utc(window[k]) for k in ("start_utc", "end_utc"))
    require(start <= now < end and (end - start).total_seconds() == 60 * window["duration_minutes"]
            and start.strftime("%Y-%m") == end.strftime("%Y-%m"), "Not within exact same-month window.")
    observed = utc(receipt["observed_utc"])
    require(start <= observed <= now and now - observed <= MAX_AGE, "Readbacks stale or outside window.")
    phase = receipt["phase"]
    require(phase in ("held", "running", "restored"), "Unknown phase.")
    if phase != "held":
        require(type(held) is dict and held.get("phase") == "held", "Original holding receipt required.")
        # Validate at its own capture time; the running/restored readback is still checked at wall time.
        held_at = utc(held["observed_utc"])
        require(held_at < observed, "Holding baseline must precede the readback.")
        check(plan, held, now=held_at)
    else:
        require(held is None, "Unexpected predecessor.")
    if phase == "restored":
        require(type(running) is dict and running.get("phase") == "running",
                "A restoration needs the original running receipt.")
        running_at = utc(running["observed_utc"])
        require(running_at < observed, "Restoration must follow the running readback.")
        check(plan, running, now=running_at, held=held)
    else:
        require(running is None, "Unexpected running receipt.")
        require(end - now > timedelta(minutes=10), "Leave containment and worker shutdown time.")
    baseline = plan["rollback"]
    fields(baseline, "holding_deploy api worker")
    require(baseline["holding_deploy"] == HOLDING, "Unexpected holding deploy.")
    web = receipt["web"]
    fields(web, "site_id origin deploy_id")
    require(web["site_id"] == b["site_id"] and web["origin"] == b["site_origin"]
            and receipt["api_origin"] == expected_api_url, "Staging web/API identity mismatch.")
    # This compute window never publishes a web artifact. A later approved web window is separate.
    require(web["deploy_id"] == HOLDING, "Holding deploy changed.")
    services = receipt["services"]
    fields(services, "api worker")
    for role in ROLES:
        s, base = services[role], baseline[role]
        fields(base, "source_sha deploy_id pre_deploy_command" + (
            " docker_command health_check_path" if role == "api" else ""))
        require(matches(base["source_sha"], "[0-9a-f]{40}") and matches(base["deploy_id"], "dep-[a-z0-9]{20}"),
                "Invalid captured rollback target.")
        changed_restore_id = phase == "restored" and type(s) is dict and s.get("deploy_id") != base["deploy_id"]
        fields(s, SERVICE_FIELDS + (" health_check_path" if role == "api" else "")
               + (" rollback_lineage" if changed_restore_id else ""))
        # Either a new deployment or its rollback could run a hook before startup.
        require(s["pre_deploy_command"] == "", "Unexpected pre-deploy command.")
        require(base["pre_deploy_command"] == "", "Rollback pre-deploy command must be empty.")
        if role == "api":
            require(s["health_check_path"] == "/health", "Render must probe public liveness at /health.")
        expected_command = REHEARSAL_COMMAND if rehearsal and role == "api" else COMMANDS[role]
        if role == "api":
            require(base["source_sha"] not in MISSING_STAGING_MODULE,
                    "Retained API lacks app.staging_origin. No compatible rollback established.")
            if rehearsal:
                require(REVIEWED_API_RECOVERY == (base["source_sha"], base["deploy_id"]),
                        "Health-only rollback has no matching independent recovery pin.")
            # A rollback uses the target deploy's settings even after a save-only change.
            require(base["docker_command"] == expected_command and base["health_check_path"] == "/health",
                    "Incompatible API rollback command or health check.")
        require(s["docker_command"] == expected_command, "Staging service command mismatch.")
        # Only the non-HTTP worker needs the reservation flag for its readiness check.
        require(s["upload_reservations_enabled"] is (role == "worker")
                and s["analysis_intake_enabled"] is False and s["private_media_enabled"] is False,
                "Compute-only intake or media settings mismatch.")
        participates = role == "api" or not rehearsal
        if phase == "restored" and participates:
            require(s["deploy_id"] not in {v["deploy_id"] for v in running["services"].values()},
                    "Running deployment cannot prove rollback.")
        if changed_restore_id:
            lineage = s["rollback_lineage"]
            fields(lineage, "target_deploy_id provider_artifact_identity_matched effective_settings_restored")
            require(matches(s["deploy_id"], "dep-[a-z0-9]{20}")
                    and lineage["target_deploy_id"] == base["deploy_id"]
                    and lineage["provider_artifact_identity_matched"] is True
                    and lineage["effective_settings_restored"] is True,
                    "Replacement rollback deployment lacks verified baseline lineage.")
        if s["deploy_id"] == base["deploy_id"]:
            require(s["source_sha"] == base["source_sha"], "A retained deployment cannot change source.")
        require(s["service_id"] == expected_service_ids[role] and s["database_url"] == b["supabase_url"]
                and s["credential_project_ref"] == ref and s["auto_deploy"] is False,
                "Service, project, credential scope or deploy mode mismatch.")
        if not participates:
            require(not changed_restore_id, "Worker deployment changed.")
        if phase == "running" and participates:
            require(s["deploy_id"] != base["deploy_id"], "New deployment required.")
            require(s["state"] == "running" and s["source_sha"] == sha
                    and matches(s["deploy_id"], "dep-[a-z0-9]{20}"), "Candidate deployment not established.")
        else:
            require(s["state"] == "suspended" and s["source_sha"] == base["source_sha"]
                    and (changed_restore_id or s["deploy_id"] == base["deploy_id"]),
                    "Original suspended rollback baseline not matched.")
    for pair in (services, baseline):
        require(pair["api"]["deploy_id"] != pair["worker"]["deploy_id"], "Distinct deployment IDs required.")
    if phase in ("running", "restored"):
        require(all(services[a]["deploy_id"] != baseline[c]["deploy_id"]
                    for a, c in (("api", "worker"), ("worker", "api"))),
                "A retained deployment cannot change service.")
    # Closing the HTTP intake does not stop the worker claiming or recovering
    # previously accepted jobs, nor does it fence another producer on this DB.
    queue = receipt["queue"]
    fields(queue, "queued processing retry_wait all_producers_fenced")
    require(queue["all_producers_fenced"] is True
            and all(type(queue[k]) is int and queue[k] == 0
                    for k in ("queued", "processing", "retry_wait")),
            "Compute-only window requires an empty active queue and fenced producers.")
    proofs = receipt["proofs"]
    extra_proofs = ("owner_mfa_verified", "accepted_work_preserved",
        "worker_continuously_suspended", "no_retained_image_started", "geo_current") if rehearsal else ()
    fields(proofs, " ".join(PROOFS + extra_proofs))
    for name in DEPLOY_TRIGGER_PROOFS:
        require(type(proofs[name]) is bool, "Staging deployment trigger status unknown.")
        require(proofs[name], "Staging deployment trigger not fenced.")
    require(all(proofs[k] is True for k in proofs), "Missing independent scope, protection, rollback or budget evidence.")
    runtime = receipt["runtime"]
    if phase == "running":
        fields(runtime, "owner_api_allowed anonymous_api_denied wrong_owner_denied direct_origin_protection_verified"
               + (" foreign_origin_denied owner_product_routes_denied" if rehearsal else ""))
        require(all(v is True for v in runtime.values()), "Running API authorization not established.")
    else:
        require(runtime is None, "Runtime results do not belong to a suspended service.")
    budget = receipt["budget"]
    fields(budget, "providers other_monthly_cents reserve_cents incremental_max_cents")
    fields(budget["providers"], " ".join(PROVIDERS))
    samples = []
    for name, item in budget["providers"].items():
        fields(item, "month observed_utc actual_cents projected_cents")
        at = utc(item["observed_utc"])
        require(at <= observed, "Billing sample newer than receipt.")
        samples.append(ChargeSample(name, item["month"], at, cents(item["actual_cents"]), cents(item["projected_cents"])))
    monthly = evaluate(samples, now=now).projected_usd + cents(budget["other_monthly_cents"])
    extra = cents(budget["incremental_max_cents"], positive=True)
    ceiling = cents(window["ceiling_cents"], positive=True)
    require(extra <= ceiling, "Window upper bound exceeds approved ceiling.")
    if rehearsal:
        require(budget["reserve_cents"] >= 500, "Minimum five dollar reserve.")
    total = monthly + ceiling + cents(budget["reserve_cents"], positive=True)
    require(total < STOP_AT, "All-in forecast reaches monthly stop threshold.")
    result = {"receipt_phase": phase, "all_in_bound_usd": str(total.quantize(Decimal(".01"))),
            "provider_verified": False, "authorization_granted": False, "upload_or_analysis_proven": False}
    if rehearsal:
        result["scope"] = "api-only"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("window", type=Path)
    parser.add_argument("readback", type=Path)
    parser.add_argument("--held", type=Path, help="Original, unchanged held receipt for running/restored")
    parser.add_argument("--running", type=Path, help="Original running receipt required for restoration")
    args = parser.parse_args()
    try:
        result = check(read(args.window), read(args.readback), now=datetime.now(timezone.utc),
                       held=read(args.held) if args.held else None,
                       running=read(args.running) if args.running else None)
    except Blocked as error:
        print(f"Blocked: {error}", file=sys.stderr)
        return 1
    except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError):
        print("Blocked: staging receipt is incomplete, inconsistent or outside the window.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
