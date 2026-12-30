"""Hourly, fail-closed public beta intake and email monitor.

Each provider's JSON secret is entered from a verified calendar-month billing
view. Never print its contents, provider credentials, or API response bodies.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import ssl
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, DecimalException
from email.headerregistry import Address
from email.message import EmailMessage
from typing import Callable, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from public_beta_budget_policy import (
    ChargeSample,
    OVERHEAD_ITEMS,
    OverheadCost,
    check_monitor_freshness,
    evaluate,
)


# Matches backend/app/services/config.py SUPABASE_URL_BY_DEPLOYMENT_ENVIRONMENT
# ("student" -> peso-staging, "production" -> PesoDatabase).
ORIGIN_BY_ENVIRONMENT = {
    "production": "https://jfgiydtrskpqxyorvvbc.supabase.co",
    "staging": "https://iseqgaewjpjcxrndibep.supabase.co",
}
SERVICE_KEY_BY_ENVIRONMENT = {
    "production": "PESO_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
    "staging": "PESO_STAGING_BUDGET_SUPABASE_SERVICE_ROLE_KEY",
}
USAGE = (
    "Usage: python scripts/run_public_beta_budget_monitor.py "
    "[--environment {production,staging}] [--dry-run] | --check-email-delivery | "
    "[--environment {production,staging}] --check-freshness | "
    "[--environment {production,staging}] --check-freshness-dry-run"
)
OVERHEAD_SECRET_NAME = "PESO_OVERHEAD_COSTS_JSON"
LAST_RUN_ENV_NAME = "PESO_BUDGET_LAST_RUN_AT"
SECRET_NAMES = {
    "render": "PESO_RENDER_BILLING_JSON",
    "supabase": "PESO_SUPABASE_BILLING_JSON",
    "netlify": "PESO_NETLIFY_BILLING_JSON",
}


def _next_month(month: str) -> str:
    year, number = (int(part) for part in month.split("-"))
    return f"{year + (number == 12):04d}-{1 if number == 12 else number + 1:02d}-01"


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Billing entry has duplicate fields.")
    return fields


def _number_token(token: str) -> Decimal:
    # Bound work before parsing integers, long decimals or adversarial exponents.
    if len(token) > 128:
        raise ValueError("Billing amount too long.")
    return Decimal(token)


def _billing_amount(value: object) -> Decimal:
    # Quoted operator values retain their existing explicit cent-scale contract.
    # Only unquoted JSON numbers may shed mathematically irrelevant zeroes.
    numeric = isinstance(value, Decimal)
    if not numeric and not isinstance(value, str):
        raise ValueError("Billing amount must be decimal.")
    amount = value if numeric else _number_token(value)
    if not amount.is_finite() or amount < 0 or (amount and amount.adjusted() >= 24):
        raise ValueError("Billing amount outside supported range.")
    sign, digits, exponent = amount.as_tuple()
    if numeric and amount.is_zero():
        return Decimal(0)
    if exponent < -2:
        extra = -2 - exponent
        if not numeric or extra >= len(digits) or any(digits[-extra:]):
            raise ValueError("Billing amount has sub-cent precision.")
        # No normalize(), quantization or float conversion: none of the
        # discarded digits is significant, even beyond context precision.
        return Decimal((sign, digits[:-extra], -2))
    return amount if amount else Decimal(0)


def parse_provider(provider: str, raw: str) -> ChargeSample:
    """Reject incomplete or cross-cycle entries before any spending decision."""
    # A repeated field can mask an over-budget projection or stale timestamp.
    # Keep fractional numbers exact until the cent-precision check.
    if len(raw) > 65536:
        raise ValueError("Billing entry too large.")
    data = json.loads(raw, object_pairs_hook=_unique_fields,
                      parse_float=_number_token, parse_int=_number_token)
    if not isinstance(data, dict) or set(data) != {
        "month", "period_start", "period_end_exclusive", "checked_at",
        "source_reference", "actual_usd", "projected_usd",
    }:
        raise ValueError("Billing entry has missing or unexpected fields.")
    month = data["month"]
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) or data["period_start"] != f"{month}-01":
        raise ValueError("Billing entry must cover one UTC calendar month.")
    if data["period_end_exclusive"] != _next_month(month):
        raise ValueError("Billing entry must cover one UTC calendar month.")
    reference = data["source_reference"]
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 300:
        raise ValueError("Billing entry must cite its verified source.")
    if not isinstance(data["checked_at"], str):
        raise ValueError("Billing entry must include a timestamp.")
    checked = datetime.fromisoformat(data["checked_at"].replace("Z", "+00:00"))
    return ChargeSample(provider, month, checked, _billing_amount(data["actual_usd"]),
                        _billing_amount(data["projected_usd"]))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class SupabaseBudgetRpc:
    def __init__(self, service_key: str, *, environment: str = "production"):
        if not isinstance(environment, str) or environment not in ORIGIN_BY_ENVIRONMENT:
            raise ValueError("Unsupported target environment.")
        if not service_key or not service_key.strip():
            raise ValueError("The selected budget service credential is missing.")
        self.environment = environment
        self.origin = ORIGIN_BY_ENVIRONMENT[environment]
        self.service_key = service_key
        self.opener = build_opener(NoRedirect())

    def __call__(self, name: str, values: dict[str, object]) -> object:
        request = Request(
            f"{self.origin}/rest/v1/rpc/{name}",
            data=json.dumps(values).encode("utf-8"),
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                body = response.read(2048)
                return json.loads(body) if body else None
        except (HTTPError, URLError, TimeoutError) as error:
            raise RuntimeError(f"Budget RPC {name} did not succeed.") from error


def _email_mailbox(address: str, app_password: str) -> Address:
    # Check local syntax only; SMTP authentication/delivery needs its own proof.
    if not address or not app_password.strip():
        raise ValueError("Gmail delivery credentials are missing.")
    mailbox = Address(addr_spec=address)
    if not mailbox.username or not mailbox.domain:
        raise ValueError("Gmail delivery address is invalid.")
    return mailbox


def _send_gmail_message(address: str, app_password: str, subject: str, body: str) -> None:
    mailbox = _email_mailbox(address, app_password)
    message = EmailMessage()
    message["From"] = mailbox
    message["To"] = mailbox
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20, context=ssl.create_default_context()) as smtp:
        smtp.login(address, app_password)
        smtp.send_message(message)


def gmail_sender(address: str, app_password: str, *, environment: str = "production") -> Callable[[int, str, object], None]:
    prefix = "[STAGING] " if environment == "staging" else ""

    def send(threshold: int, month: str, decision: object) -> None:
        _send_gmail_message(
            address,
            app_password,
            f"{prefix}Peso budget: ${threshold} actual spending reached in {month}",
            f"Combined actual spending: ${decision.actual_usd:.2f}\n"
            f"Projected calendar-month spending: ${decision.projected_usd:.2f}\n"
            "New uploads stop automatically when projected spending reaches $45 (hard monthly cap $50).\n",
        )

    return send


def _check_email_delivery(address: str, app_password: str) -> int:
    check_id = uuid4()
    try:
        _send_gmail_message(
            address,
            app_password,
            f"[TEST] Peso budget email delivery check {check_id}",
            "This is a synthetic email delivery check. It does not report spending or change upload intake.\n",
        )
    except Exception:
        print("Budget email check failed. Verify private email configuration.", file=sys.stderr)
        return 1
    print(f"Budget email check accepted by SMTP. Check ID {check_id}.")
    return 0


def parse_overhead(raw: str) -> list[OverheadCost]:
    """Parse optional non-core monthly costs (cloudflare, domain, email, tax_buffer)."""
    if not raw or not raw.strip():
        return []
    if len(raw) > 16384:
        raise ValueError("Overhead cost entry too large.")
    data = json.loads(raw, object_pairs_hook=_unique_fields,
                      parse_float=_number_token, parse_int=_number_token)
    if not isinstance(data, dict) or not set(data) <= OVERHEAD_ITEMS:
        raise ValueError("Overhead cost entry contains unexpected items.")
    items: list[OverheadCost] = []
    for name, entry in data.items():
        if not isinstance(entry, dict) or set(entry) != {"actual_usd", "projected_usd"}:
            raise ValueError("Each overhead item must include actual_usd and projected_usd.")
        items.append(OverheadCost(name, _billing_amount(entry["actual_usd"]), _billing_amount(entry["projected_usd"])))
    return items


def _evaluate_entries(entries: dict[str, str], *, now: datetime, overhead_raw: str = ""):
    return evaluate(
        [parse_provider(provider, entries.get(provider, "")) for provider in SECRET_NAMES],
        overhead=parse_overhead(overhead_raw),
        now=now,
    )


def _dry_run(entries: dict[str, str], *, overhead_raw: str = "", now: datetime | None = None) -> int:
    """Validate billing snapshots offline; exit 0 on valid parse, 1 on bad data."""
    now = now or datetime.now(timezone.utc)
    try:
        decision = _evaluate_entries(entries, now=now, overhead_raw=overhead_raw)
    except (ValueError, TypeError, KeyError, RecursionError, DecimalException):
        # The report may name missing public inputs, but never copy a lookup
        # name, credential, billing entry, or exception text into the output.
        missing = []
        if not entries.get("render", "").strip():
            missing.append("PESO_RENDER_BILLING_JSON")
        if not entries.get("supabase", "").strip():
            missing.append("PESO_SUPABASE_BILLING_JSON")
        if not entries.get("netlify", "").strip():
            missing.append("PESO_NETLIFY_BILLING_JSON")
        error_summary = (
            f"Missing billing env vars: {', '.join(missing)}."
            if missing
            else "Billing entries are stale, misaligned, or invalid."
        )
        print(json.dumps({
            "mode": "dry-run",
            "month": None,
            "actual_total_usd": None,
            "projected_total_usd": None,
            "would_stop": True,
            "reached_milestones": [],
            "stop_reason": "paused_missing_cost_data",
            "error": error_summary,
        }))
        return 1

    print(json.dumps({
        "mode": "dry-run",
        "month": decision.month,
        "actual_total_usd": f"{decision.actual_usd:.2f}",
        "projected_total_usd": f"{decision.projected_usd:.2f}",
        "would_stop": decision.stop_new_uploads,
        "reached_milestones": list(decision.reached_milestones),
        "stop_reason": "paused_projected_budget" if decision.stop_new_uploads else None,
    }))
    return 0


def process(
    entries: dict[str, str],
    rpc: Callable[[str, dict[str, object]], object],
    send: Callable[[int, str, object], None],
    *,
    overhead_raw: str = "",
    now: datetime | None = None,
) -> tuple[str, tuple[int, ...]]:
    now = now or datetime.now(timezone.utc)
    try:
        decision = _evaluate_entries(entries, now=now, overhead_raw=overhead_raw)
    except (ValueError, TypeError, KeyError, RecursionError, DecimalException):
        rpc("disable_video_upload_admission", {})
        return "paused_missing_cost_data", ()

    if decision.stop_new_uploads:
        rpc("disable_video_upload_admission", {})
    month_start = date.fromisoformat(f"{decision.month}-01").isoformat()
    delivered = []
    delivery_failed = False
    for threshold in decision.reached_milestones:
        claim_id = str(uuid4())
        claim = {"p_month_start": month_start, "p_threshold_usd": threshold, "p_claim_id": claim_id}
        claimed = rpc("claim_budget_alert", claim)
        if claimed is False:
            continue
        if claimed is not True:
            raise RuntimeError("Budget alert claim returned an unexpected result.")
        try:
            send(threshold, decision.month, decision)
        except Exception:
            rpc("release_budget_alert", claim)
            delivery_failed = True
            continue
        if rpc("complete_budget_alert", claim) is not True:
            raise RuntimeError("Budget alert delivery could not be acknowledged.")
        delivered.append(threshold)
    if delivery_failed:
        raise RuntimeError("Budget alert email delivery failed.")
    return ("paused_projected_budget" if decision.stop_new_uploads else "measured"), tuple(delivered)


class _StrictArgumentParser(argparse.ArgumentParser):
    def error(self, message: str):
        raise ValueError(message)


def _parse_args(argv: Sequence[str]) -> tuple[str, str]:
    args = list(argv)
    if "--" in args:
        raise ValueError(USAGE)
    seen_flags: set[str] = set()
    for token in args:
        if token in ("--dry-run", "--check-email-delivery", "--check-freshness", "--check-freshness-dry-run"):
            flag = token
        elif token == "--environment" or token.startswith("--environment="):
            flag = "--environment"
        else:
            continue
        if flag in seen_flags:
            raise ValueError(USAGE)
        seen_flags.add(flag)

    parser = _StrictArgumentParser(
        prog="scripts/run_public_beta_budget_monitor.py",
        allow_abbrev=False,
        add_help=False,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-email-delivery", action="store_true")
    mode.add_argument("--check-freshness", action="store_true")
    mode.add_argument("--check-freshness-dry-run", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--environment",
        choices=tuple(ORIGIN_BY_ENVIRONMENT),
        default=None,
    )
    parsed = parser.parse_args(args)
    if parsed.check_email_delivery:
        if parsed.environment is not None:
            raise ValueError(USAGE)
        return ("check-email-delivery", "production")
    environment = parsed.environment or "production"
    if parsed.check_freshness_dry_run:
        return ("check-freshness-dry-run", environment)
    if parsed.check_freshness:
        return ("check-freshness", environment)
    if parsed.dry_run:
        return ("dry-run", environment)
    return ("live", environment)


def _check_freshness(environment: str, last_run_raw: str, *, dry_run: bool = False,
                     now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    parsed_last_run: datetime | None = None
    if last_run_raw and last_run_raw.strip():
        try:
            parsed_last_run = datetime.fromisoformat(last_run_raw.strip().replace("Z", "+00:00"))
        except ValueError:
            parsed_last_run = None
    fresh, age = check_monitor_freshness(parsed_last_run, now=now)
    if dry_run:
        # Evaluate the same supplied heartbeat without acquiring any credentials.
        print(json.dumps({
            "mode": "check-freshness-dry-run",
            "environment": environment,
            "fresh": fresh,
            "age_seconds": int(age) if age is not None else None,
            "would_stop": not fresh,
            "shutdown_attempted": False,
            "shutdown_called": False,
            "shutdown_acknowledged": False,
        }))
        return 0 if fresh else 1
    if fresh:
        print(json.dumps({"mode": "check-freshness", "environment": environment, "fresh": True, "age_seconds": int(age or 0)}))
        return 0
    service_key = os.getenv(SERVICE_KEY_BY_ENVIRONMENT[environment], "")
    shutdown_attempted = bool(service_key.strip())
    # Preserve the legacy flag for acknowledged calls and absent credentials.
    # A failed request may have committed before the response was lost; report
    # unknown, not a definite no-call or a confirmed state change.
    shutdown_called: bool | None = False
    if shutdown_attempted:
        try:
            SupabaseBudgetRpc(service_key, environment=environment)("disable_video_upload_admission", {})
        except Exception:
            shutdown_called = None
        else:
            shutdown_called = True
    if shutdown_called is not True:
        print("Budget freshness check could not confirm intake shutdown. "
              "Verify intake state and private workflow configuration.", file=sys.stderr)
    print(json.dumps({
        "mode": "check-freshness",
        "environment": environment,
        "fresh": False,
        "age_seconds": int(age) if age is not None else None,
        "shutdown_attempted": shutdown_attempted,
        "shutdown_called": shutdown_called,
        "shutdown_acknowledged": shutdown_called is True,
    }))
    return 1


def main(argv: Sequence[str] = ()) -> int:
    try:
        mode, environment = _parse_args(argv)
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    if mode == "dry-run":
        entries = {provider: os.getenv(name, "") for provider, name in SECRET_NAMES.items()}
        overhead_raw = os.getenv(OVERHEAD_SECRET_NAME, "")
        return _dry_run(entries, overhead_raw=overhead_raw)
    if mode in ("check-freshness", "check-freshness-dry-run"):
        return _check_freshness(environment, os.getenv(LAST_RUN_ENV_NAME, ""),
                                dry_run=mode == "check-freshness-dry-run")
    address = os.getenv("PESO_BUDGET_EMAIL_ADDRESS", "")
    password = os.getenv("PESO_BUDGET_GMAIL_APP_PASSWORD", "")
    if mode == "check-email-delivery":
        return _check_email_delivery(address, password)

    try:
        rpc = SupabaseBudgetRpc(
            os.getenv(SERVICE_KEY_BY_ENVIRONMENT[environment], ""),
            environment=environment,
        )
        try:
            _email_mailbox(address, password)
        except Exception:
            # The parser can raise different exceptions for malformed addresses.
            # Stop even if no spending milestone needs an email on this run.
            rpc("disable_video_upload_admission", {})
            raise RuntimeError("The budget alert sender is unavailable.") from None
        entries = {provider: os.getenv(name, "") for provider, name in SECRET_NAMES.items()}
        overhead_raw = os.getenv(OVERHEAD_SECRET_NAME, "")
        result, delivered = process(
            entries, rpc,
            gmail_sender(address, password, environment=environment),
            overhead_raw=overhead_raw,
        )
    except Exception:
        print("Budget monitor failed; verify intake state and private workflow configuration.", file=sys.stderr)
        return 1
    print(f"Budget monitor state: {result}; newly delivered threshold count: {len(delivered)}")
    return 0 if result != "paused_missing_cost_data" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
