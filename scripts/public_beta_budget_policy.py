"""Provider-neutral decision rules for the Peso public beta spending guardrail.

Billing adapters must supply USD calendar-month totals from authoritative sources.
This module does not infer charges from usage counters or send notifications.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re


PROVIDERS = frozenset({"render", "supabase", "netlify"})
OVERHEAD_ITEMS = frozenset({"cloudflare", "domain", "email", "tax_buffer"})
MILESTONES = (15, 25, 35, 50)
INTAKE_STOP_AT = Decimal("45.00")
STOP_AT = Decimal("50.00")
MAX_SAMPLE_AGE_SECONDS = 24 * 60 * 60
MAX_MONITOR_GAP_SECONDS = 2 * 60 * 60


@dataclass(frozen=True)
class OverheadCost:
    item: str
    actual_usd: Decimal
    projected_usd: Decimal


def check_monitor_freshness(
    last_run_at: datetime | None,
    *,
    now: datetime | None = None,
    max_gap_seconds: int = MAX_MONITOR_GAP_SECONDS,
) -> tuple[bool, float | None]:
    """Fail closed if the monitor itself missed runs or lacks a valid timestamp."""
    if max_gap_seconds <= 0:
        raise ValueError("Monitor gap threshold must be positive.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The evaluation time must include a timezone.")
    if last_run_at is None or last_run_at.tzinfo is None or last_run_at.utcoffset() is None:
        return False, None
    age = (now - last_run_at).total_seconds()
    if age < -30 or age > max_gap_seconds:
        return False, age
    return True, age


@dataclass(frozen=True)
class ChargeSample:
    provider: str
    month: str
    observed_at: datetime
    actual_usd: Decimal
    projected_usd: Decimal


@dataclass(frozen=True)
class BudgetDecision:
    month: str
    actual_usd: Decimal
    projected_usd: Decimal
    reached_milestones: tuple[int, ...]
    stop_new_uploads: bool


def _dollars(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("A charge must be a nonnegative USD amount.")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("A charge must be a nonnegative USD amount.") from error
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ValueError("A charge must be a finite, nonnegative USD cent amount.")
    return amount


def evaluate(
    samples: list[ChargeSample],
    *,
    overhead: list[OverheadCost] | None = None,
    now: datetime | None = None,
) -> BudgetDecision:
    """Require one current, calendar-aligned sample for every cost provider."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("The evaluation time must include a timezone.")
    month = now.astimezone(timezone.utc).strftime("%Y-%m")
    if len(samples) != len(PROVIDERS) or {sample.provider for sample in samples} != PROVIDERS:
        raise ValueError("Current charges are required from Render, Supabase, and Netlify.")
    actual = Decimal("0.00")
    projected = Decimal("0.00")
    for sample in samples:
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", sample.month) or sample.month != month:
            raise ValueError("Provider charges must use the current UTC calendar month.")
        if sample.observed_at.tzinfo is None or sample.observed_at.utcoffset() is None:
            raise ValueError("Provider observations must include a timezone.")
        age = (now - sample.observed_at).total_seconds()
        if age < -30 or age > MAX_SAMPLE_AGE_SECONDS:
            raise ValueError("A provider observation is stale or in the future.")
        if sample.observed_at.astimezone(timezone.utc).strftime("%Y-%m") != month:
            raise ValueError("A provider observation must be in the current UTC calendar month.")
        actual_charge = _dollars(sample.actual_usd)
        projected_charge = _dollars(sample.projected_usd)
        if projected_charge < actual_charge:
            raise ValueError("A provider projection cannot omit charges already incurred.")
        actual += actual_charge
        projected += projected_charge
    seen_overhead: set[str] = set()
    for cost in overhead or ():
        if cost.item not in OVERHEAD_ITEMS or cost.item in seen_overhead:
            raise ValueError("Overhead cost item must be unique and allowlisted.")
        seen_overhead.add(cost.item)
        actual_cost = _dollars(cost.actual_usd)
        projected_cost = _dollars(cost.projected_usd)
        if projected_cost < actual_cost:
            raise ValueError("An overhead projection cannot omit charges already incurred.")
        actual += actual_cost
        projected += projected_cost
    return BudgetDecision(
        month=month,
        actual_usd=actual,
        projected_usd=projected,
        reached_milestones=tuple(value for value in MILESTONES if actual >= value),
        stop_new_uploads=projected >= INTAKE_STOP_AT,
    )


def undelivered_milestones(decision: BudgetDecision, delivered: set[tuple[str, int]]) -> tuple[int, ...]:
    """Select each reached threshold not yet delivered in this calendar month."""
    return tuple(value for value in decision.reached_milestones if (decision.month, value) not in delivered)
