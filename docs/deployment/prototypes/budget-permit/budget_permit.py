"""Research-only state model. No database, network, or application imports."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

TTL = timedelta(minutes=90)
# Separate non-overlapping USD charge scopes, including explicitly verified zeroes.
REQUIRED = frozenset({"render", "supabase", "netlify", "cloudflare", "resend",
                      "azure", "github", "domain", "other_email", "tax_fees", "other"})
INTAKE_STOP_CENTS = 4_500
CAP_CENTS = 5_000


@dataclass(frozen=True)
class Bill:
    source: str
    observed_at: datetime  # Independently verified source/bound evidence, not arrival time.
    month: str  # UTC calendar month, not a provider's cross-month invoice cycle.
    actual_cents: int
    forecast_cents: int  # Includes actual charges; excludes only the separately declared lag ceiling.
    retrieved_at: datetime | None = None
    data_through: datetime | None = None  # Authoritative completeness watermark, if available.
    evidence_valid_until: datetime | None = None
    bound_valid_until: datetime | None = None  # Earliest rate/quota/config/safe-through expiry.
    lag_cap_cents: int | None = None
    revision: str | None = None  # Stable independently verified source/bound receipt identity.
    currency: str | None = None
    coverage_verified: bool = False
    bound_verified: bool = False


@dataclass(frozen=True)
class Evidence:
    bills: tuple[Bill, ...]
    storage_at: datetime
    storage_has_headroom: bool
    completed_at: datetime | None = None  # Trusted successful operational check, not dispatch time.
    run_sequence: int | None = None  # Monotonic, independently verified run identity.
    run_verified: bool = False
    costs_disjoint: bool = False  # No overlapping forecast/lag/reserve charge coverage.


@dataclass(frozen=True)
class Gate:
    # Policy is read from owner-controlled state, never from the collector.
    campaign_end: datetime
    reserve_cents: int
    reserve_verified: bool = False
    reserve_valid_until: datetime | None = None
    generation: int = 0
    permit_until: datetime | None = None
    stopped_at: datetime | None = None
    evidence: Evidence | None = None  # Trusted evidence high-water, not an active grant.
    last_decision_at: datetime | None = None
    seen_revisions: frozenset[tuple[str, str]] = frozenset()
    grant_binding: tuple[object, ...] | None = None


def utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Expected timezone-aware time")
    return moment.astimezone(timezone.utc)


def boundaries(now: datetime) -> tuple[datetime, datetime]:
    start = utc(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


def _grant_binding(gate: Gate) -> tuple[object, ...]:
    # A change to owner policy, evidence, generation or issued deadline invalidates the grant.
    return (gate.generation, gate.permit_until, gate.last_decision_at, gate.evidence,
            gate.reserve_cents, gate.reserve_verified, gate.reserve_valid_until, gate.campaign_end,
            gate.seen_revisions)


def admit(gate: Gate, now: datetime, *, db_reachable: bool = True) -> bool:
    """Conceptual decision while holding the capacity lock, before allocating."""
    try:
        now = utc(now)
        if (db_reachable is not True or gate.permit_until is None
            or gate.evidence is None or gate.last_decision_at is None
            or gate.grant_binding != _grant_binding(gate)
            or not utc(gate.last_decision_at) <= now < utc(gate.permit_until)):
            return False
        # The stored scalar is never authority to extend expired or invalid evidence.
        return utc(gate.permit_until) <= candidate(gate, gate.evidence, now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False


def stop(gate: Gate, now: datetime) -> Gate:
    """Owner stop or current-generation fail-closed monitor stop."""
    now = max(utc(now), gate.last_decision_at or utc(now))
    # Preserve trustworthy revisions and run high-water through stop/reopen.
    return replace(gate, generation=gate.generation + 1, permit_until=None,
                   stopped_at=now, last_decision_at=now, grant_binding=None)


def _verified_evidence(gate: Gate, evidence: Evidence, now: datetime) -> tuple[int, datetime]:
    """Validate provenance and chronology before the independent admission decision."""
    start, end = boundaries(now)
    prior = gate.evidence
    previous = {bill.source: bill for bill in prior.bills} if prior else {}
    if (type(evidence) is not Evidence or type(evidence.bills) is not tuple
        or any(type(bill) is not Bill for bill in evidence.bills)):
        raise ValueError("Evidence requires the immutable record shape")
    if (len(evidence.bills) != len(REQUIRED) or {bill.source for bill in evidence.bills} != REQUIRED
        or evidence.costs_disjoint is not True):
        raise ValueError("Incomplete, duplicated or overlapping all-in source coverage")
    completed = utc(evidence.completed_at)
    storage = utc(evidence.storage_at)
    if (not start <= storage <= completed <= now or type(evidence.storage_has_headroom) is not bool
        or evidence.run_verified is not True or type(evidence.run_sequence) is not int
        or evidence.run_sequence <= 0):
        raise ValueError("Unusable operational observation")
    if prior and (evidence.run_sequence < prior.run_sequence or completed < utc(prior.completed_at)
                  or storage < utc(prior.storage_at)
                  or (evidence.run_sequence == prior.run_sequence and evidence != prior)
                  or (evidence.run_sequence > prior.run_sequence and completed <= utc(prior.completed_at))):
        raise ValueError("Regressed or rewritten operational run")
    deadlines = [storage + TTL, completed + TTL, now + TTL, end]
    projected = 0
    for bill in evidence.bills:
        observed = utc(bill.observed_at)
        retrieved = utc(bill.retrieved_at)
        valid = utc(bill.evidence_valid_until)
        safe_through = utc(bill.bound_valid_until)
        through = utc(bill.data_through) if bill.data_through is not None else None
        if (not start <= observed <= retrieved <= completed
            or (through is not None and not start <= through <= observed)
            or bill.month != start.strftime("%Y-%m") or bill.currency != "USD"
            or not observed < valid or not observed < safe_through
            or type(bill.revision) is not str or not bill.revision
            or bill.revision != bill.revision.strip()
            or bill.coverage_verified is not True or bill.bound_verified is not True):
            raise ValueError("Unverified, out-of-cycle or future cost evidence")
        if (type(bill.actual_cents) is not int or type(bill.forecast_cents) is not int
            or type(bill.lag_cap_cents) is not int
            or not 0 <= bill.actual_cents <= bill.forecast_cents or bill.lag_cap_cents < 0):
            raise ValueError("Invalid monetary values or missing lag ceiling")
        upper = bill.forecast_cents + bill.lag_cap_cents
        old = previous.get(bill.source)
        if (bill.source, bill.revision) in gate.seen_revisions and (old is None or bill.revision != old.revision):
            raise ValueError("Superseded evidence revision")
        if old:
            if bill.revision == old.revision:
                # Re-reading identical evidence is allowed, but cannot restamp it.
                if retrieved < utc(old.retrieved_at) or replace(bill, retrieved_at=old.retrieved_at) != old:
                    raise ValueError("Rewritten evidence revision")
            elif observed <= utc(old.observed_at) or retrieved < utc(old.retrieved_at):
                raise ValueError("Regressed evidence revision")
            if bill.month == old.month:
                old_through = utc(old.data_through) if old.data_through is not None else None
                if (old_through is not None and (through is None or through < old_through)
                    or bill.actual_cents < old.actual_cents
                    or upper < old.forecast_cents + old.lag_cap_cents):
                    # Downward re-rating/reconciliation needs a separate reviewed policy.
                    raise ValueError("Regressed completeness or conservative cost ceiling")
        projected += upper  # Forecast already includes actual. Never add actual again.
        deadlines.extend((valid, safe_through))
    deadline = min(deadlines)
    if deadline <= now:
        raise ValueError("Expired observation")
    return projected, deadline


def _permit_deadline(gate: Gate, evidence: Evidence, projected: int,
                     evidence_deadline: datetime, now: datetime) -> datetime:
    if evidence.storage_has_headroom is not True:
        raise ValueError("Verified storage headroom is required")
    if (type(gate.reserve_cents) is not int or not 0 < gate.reserve_cents < CAP_CENTS
        or gate.reserve_verified is not True):
        raise ValueError("Positive measured reserve is missing")
    if projected >= INTAKE_STOP_CENTS:
        raise ValueError("Projected monthly intake stop reached")
    if projected + gate.reserve_cents >= CAP_CENTS:
        raise ValueError("Insufficient all-in headroom")
    deadline = min(evidence_deadline, utc(gate.campaign_end), utc(gate.reserve_valid_until))
    if deadline <= now:
        raise ValueError("Expired reserve or closed campaign")
    return deadline


def candidate(gate: Gate, evidence: Evidence, now: datetime) -> datetime:
    return _permit_deadline(gate, evidence, *_verified_evidence(gate, evidence, now), now)


def transition(gate: Gate, evidence: Evidence, now: datetime, expected_generation: int,
               *, owner_open: bool = False) -> tuple[Gate, str]:
    """Each transaction rechecks current row/fence and wall time under the lock."""
    if type(expected_generation) is not int or expected_generation != gate.generation:
        return gate, "stale_generation"
    try:
        now = utc(now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        # Without a trustworthy clock, a prior active lease must not survive.
        if gate.last_decision_at is None:
            return gate, "invalid_open" if owner_open is True else "owner_open_required"
        return stop(gate, gate.last_decision_at), "stopped_invalid_evidence"
    if type(owner_open) is not bool:
        return stop(gate, now), "stopped_invalid_evidence"
    if gate.last_decision_at is not None and now < gate.last_decision_at:
        return stop(gate, now), "stopped_invalid_evidence"
    if admit(gate, now) == owner_open:
        # Monitor cannot renew a closed/expired permit. Owner-open is only for closed state.
        return gate, "owner_open_required" if not owner_open else "already_open"
    try:
        if owner_open:
            reopen_after = max(filter(None, (gate.stopped_at, gate.permit_until)), default=None)
            if reopen_after is not None and any(
                utc(t) <= reopen_after for t in (evidence.storage_at, evidence.completed_at,
                                                  *(b.observed_at for b in evidence.bills))
            ):
                raise ValueError("Reopening requires evidence gathered after closure")
        projected, evidence_deadline = _verified_evidence(gate, evidence, now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        # Malformed, expired or unverified evidence must not poison trusted history.
        if owner_open:
            return gate, "invalid_open"
        return stop(gate, now), "stopped_invalid_evidence"
    # Verified costs remain trustworthy even when budget or storage vetoes a grant.
    seen = gate.seen_revisions.union((bill.source, bill.revision) for bill in evidence.bills)
    observed = replace(gate, evidence=evidence, last_decision_at=now, seen_revisions=seen)
    try:
        deadline = _permit_deadline(observed, evidence, projected, evidence_deadline, now)
    except (ValueError, TypeError, AttributeError, OverflowError):
        if owner_open:
            return replace(observed, permit_until=None, stopped_at=now, grant_binding=None), "invalid_open"
        return stop(observed, now), "stopped_invalid_evidence"

    # A newly verified earlier expiry must shorten, never leave an older grant active.
    outcome = ("opened" if owner_open else
               "no_extension" if deadline <= gate.permit_until else "renewed")
    granted = replace(observed, permit_until=deadline, generation=gate.generation + int(owner_open))
    return replace(granted, grant_binding=_grant_binding(granted)), outcome


def finish_previously_accepted(*, acceptance_exists: bool, db_reachable: bool = True) -> bool:
    """Only demonstrates the separation; actual ownership/lease/bytes checks remain."""
    return acceptance_exists and db_reachable
