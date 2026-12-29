"""Research-only state model. No database, network, or application imports."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

TTL = timedelta(minutes=90)
REQUIRED = frozenset({"render", "supabase", "netlify", "cloudflare", "other"})
INTAKE_STOP_CENTS = 4_500
CAP_CENTS = 5_000


@dataclass(frozen=True)
class Bill:
    source: str
    observed_at: datetime
    month: str
    actual_cents: int
    forecast_cents: int


@dataclass(frozen=True)
class Evidence:
    bills: tuple[Bill, ...]
    storage_at: datetime
    storage_has_headroom: bool


@dataclass(frozen=True)
class Gate:
    # Policy is read from owner-controlled state, never from the collector.
    campaign_end: datetime
    reserve_cents: int
    generation: int = 0
    permit_until: datetime | None = None
    stopped_at: datetime | None = None
    evidence: Evidence | None = None


def utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Expected timezone-aware time")
    return moment.astimezone(timezone.utc)


def boundaries(now: datetime) -> tuple[datetime, datetime]:
    start = utc(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


def admit(gate: Gate, now: datetime, *, db_reachable: bool = True) -> bool:
    """Conceptual decision while holding the capacity lock, before allocating."""
    return bool(db_reachable and gate.permit_until is not None
                and utc(now) < min(gate.permit_until, utc(gate.campaign_end)))


def stop(gate: Gate, now: datetime) -> Gate:
    """Owner stop or current-generation fail-closed monitor stop."""
    return replace(gate, generation=gate.generation + 1, permit_until=None,
                   stopped_at=utc(now), evidence=None)


def candidate(gate: Gate, evidence: Evidence, now: datetime) -> datetime:
    start, end = boundaries(now)
    previous = {bill.source: bill for bill in gate.evidence.bills} if gate.evidence else {}
    if len(evidence.bills) != len(REQUIRED) or {bill.source for bill in evidence.bills} != REQUIRED:
        raise ValueError("Incomplete or duplicated all-in source coverage")
    storage = utc(evidence.storage_at)
    if ((not start <= storage <= now) or evidence.storage_has_headroom is not True
        or (gate.evidence is not None and storage < gate.evidence.storage_at)):
        raise ValueError("Unusable storage observation")
    deadlines = [storage + TTL, now + TTL, end, utc(gate.campaign_end)]
    projected = 0
    for bill in evidence.bills:
        observed = utc(bill.observed_at)
        if not start <= observed <= now or bill.month != start.strftime("%Y-%m"):
            raise ValueError("Out-of-cycle or future observation")
        old = previous.get(bill.source)
        if old and (observed < old.observed_at or (observed == old.observed_at and bill != old)):
            raise ValueError("Regressed or rewritten observation")
        if (type(bill.actual_cents) is not int or type(bill.forecast_cents) is not int
            or not 0 <= bill.actual_cents <= bill.forecast_cents):
            raise ValueError("Invalid monetary values")
        projected += bill.forecast_cents
        deadlines.append(observed + TTL)
    if type(gate.reserve_cents) is not int or not 0 < gate.reserve_cents < CAP_CENTS:
        raise ValueError("Positive headroom reserve is missing")
    if projected >= INTAKE_STOP_CENTS:
        raise ValueError("Projected monthly intake stop reached")
    if projected + gate.reserve_cents >= CAP_CENTS:
        raise ValueError("Insufficient all-in headroom")
    deadline = min(deadlines)
    if deadline <= now:
        raise ValueError("Expired observation or closed campaign")
    return deadline


def transition(gate: Gate, evidence: Evidence, now: datetime, expected_generation: int,
               *, owner_open: bool = False) -> tuple[Gate, str]:
    """Each transaction rechecks current row/fence and wall time under the lock."""
    now = utc(now)
    if expected_generation != gate.generation:
        return gate, "stale_generation"
    if admit(gate, now) == owner_open:
        # Monitor cannot renew a closed/expired permit. Owner-open is only for closed state.
        return gate, "owner_open_required" if not owner_open else "already_open"
    try:
        if owner_open:
            reopen_after = max(filter(None, (gate.stopped_at, gate.permit_until)), default=None)
            if reopen_after is not None and any(
                utc(t) <= reopen_after for t in (evidence.storage_at, *(b.observed_at for b in evidence.bills))
            ):
                raise ValueError("Reopening requires evidence gathered after closure")
        deadline = candidate(gate, evidence, now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        if owner_open:
            return gate, "invalid_open"
        return stop(gate, now), "stopped_invalid_evidence"
    if not owner_open and deadline <= gate.permit_until:
        # Keep trusted observation high-water marks even without extending:
        # a softer older forecast must never supersede a newer valid one.
        return replace(gate, evidence=evidence), "no_extension"
    return replace(gate, permit_until=deadline, evidence=evidence,
                   generation=gate.generation + int(owner_open)), "opened" if owner_open else "renewed"


def finish_previously_accepted(*, acceptance_exists: bool, db_reachable: bool = True) -> bool:
    """Only demonstrates the separation; actual ownership/lease/bytes checks remain."""
    return acceptance_exists and db_reachable
