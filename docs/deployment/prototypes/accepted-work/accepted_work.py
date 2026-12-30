"""Inactive acceptance ledger model; trusted synthetic inputs, no runtime imports."""
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Limits:
    max_acceptances: int  # Lifetime campaign total, not active concurrency.
    max_attempts: int
    tail_seconds: int
    reservation_seconds: int
    attempt_seconds: int
    max_archive_members: int
    intake_end: int
    envelope_verified: bool  # Independent measured all-in reserve proof (synthetic).


@dataclass(frozen=True)
class Key:
    owner: str
    receipt_id: str  # Globally unique committed acceptance identity.
    generation: int


@dataclass(frozen=True)
class Work:
    key: Key
    kind: str
    accepted_at: int
    tail_until: int
    max_attempts: int
    attempt_seconds: int
    phase: str
    reservation_until: int | None = None
    video_id: str | None = None
    source_until: int | None = None
    members: tuple[tuple[str, str], ...] = ()  # (video_id, immutable analysis_id)
    job_id: str | None = None
    attempts: int = 0
    lease_owner: str | None = None
    lease_started_at: int | None = None
    lease_until: int | None = None
    settled_at: int | None = None
    artifact_id: str | None = None
    artifact_until: int | None = None


@dataclass(frozen=True)
class Ledger:
    limits: Limits
    generation: int = 0
    accepting: bool = False
    last_tick: int = 0
    records: tuple[Work, ...] = ()


def _positive(value: object) -> bool:
    return type(value) is int and value > 0


def _id(value: object) -> bool:
    return type(value) is str and bool(value) and value.strip() == value


def _clock(state: Ledger, now: int) -> bool:
    # A duplicate, contradictory or malformed committed row is not authority.
    if (type(state) is not Ledger or type(state.records) is not tuple
        or type(state.generation) is not int or state.generation < 0
        or type(state.accepting) is not bool or type(state.last_tick) is not int
        or type(now) is not int or not 0 <= state.last_tick <= now
        or not _limits_valid(state.limits) or len(state.records) > state.limits.max_acceptances):
        return False
    identities = set()
    owners = {}
    analyses = {}
    initial_videos = set()
    for row in state.records:
        if not _row_valid(state, row):
            return False
        for identifier in (row.key.receipt_id, row.job_id, row.artifact_id):
            if identifier is not None:
                if not _id(identifier) or identifier in identities:
                    return False
                identities.add(identifier)
        if row.kind == "upload" and row.video_id is not None:
            if row.video_id in initial_videos:
                return False
            initial_videos.add(row.video_id)
        videos = ((row.video_id,) if row.video_id is not None else tuple(video for video, _ in row.members))
        for video in videos:
            if owners.setdefault(video, row.key.owner) != row.key.owner:
                return False
        for video, analysis in row.members:
            if analyses.setdefault(analysis, (row.key.owner, video)) != (row.key.owner, video):
                return False
    return True


def _limits_valid(limits: Limits) -> bool:
    return (type(limits) is Limits and limits.envelope_verified is True
            and all(_positive(value) for value in (limits.max_acceptances, limits.max_attempts,
                limits.tail_seconds, limits.reservation_seconds, limits.attempt_seconds,
                limits.max_archive_members, limits.intake_end))
            and limits.reservation_seconds <= limits.tail_seconds
            and limits.attempt_seconds <= limits.tail_seconds)


def _key_valid(key: Key) -> bool:
    return type(key) is Key and _id(key.owner) and _id(key.receipt_id) and _positive(key.generation)


def _find(state: Ledger, receipt_id: str) -> Work | None:
    return next((row for row in state.records if row.key.receipt_id == receipt_id), None)


def _known_id(state: Ledger, identifier: str) -> bool:
    return any(identifier in (row.key.receipt_id, row.job_id, row.artifact_id) for row in state.records)


def open_intake(state: Ledger, expected_generation: int, now: int, *, owner_authorized: bool,
                permit_verified: bool) -> tuple[Ledger, str]:
    if (not _clock(state, now) or type(expected_generation) is not int
        or expected_generation != state.generation or owner_authorized is not True
        or permit_verified is not True or state.accepting is not False
        or not _limits_valid(state.limits) or now >= state.limits.intake_end
        or len(state.records) >= state.limits.max_acceptances):
        return state, "denied"
    return replace(state, generation=state.generation + 1, accepting=True, last_tick=now), "opened"


def stop_intake(state: Ledger, expected_generation: int, now: int, *, authorized: bool) -> tuple[Ledger, str]:
    if (not _clock(state, now) or type(expected_generation) is not int
        or expected_generation != state.generation or authorized is not True):
        return state, "denied"
    if state.accepting is False:
        return state, "already_stopped"
    return replace(state, generation=state.generation + 1, accepting=False, last_tick=now), "stopped"


def _members_valid(members: object) -> bool:
    return (type(members) is tuple and all(type(pair) is tuple and len(pair) == 2
            and all(_id(x) for x in pair) for pair in members)
            and len({pair[0] for pair in members}) == len(members)
            and len({pair[1] for pair in members}) == len(members))


def _row_valid(state: Ledger, row: Work) -> bool:
    limits = state.limits
    if (type(row) is not Work or not _key_valid(row.key) or row.key.generation > state.generation
        or type(row.kind) is not str or row.kind not in {"upload", "reanalysis", "archive"}
        or type(row.phase) is not str or row.phase not in {"reserved", "verified", "queued", "running",
                                                            "retry_wait", "completed", "failed"}
        or type(row.accepted_at) is not int or not 0 <= row.accepted_at < limits.intake_end
        or row.accepted_at > state.last_tick or type(row.tail_until) is not int
        or row.tail_until != row.accepted_at + limits.tail_seconds
        or type(row.max_attempts) is not int or row.max_attempts != limits.max_attempts
        or type(row.attempt_seconds) is not int or row.attempt_seconds != limits.attempt_seconds
        or type(row.attempts) is not int or not 0 <= row.attempts <= row.max_attempts
        or not _members_valid(row.members)):
        return False
    if row.kind == "upload":
        if (type(row.reservation_until) is not int
            or row.reservation_until != row.accepted_at + limits.reservation_seconds or row.members):
            return False
    elif row.reservation_until is not None or row.phase in {"reserved", "verified"}:
        return False
    if row.phase == "reserved":
        if row.video_id is not None or row.source_until is not None:
            return False
    else:
        if not _positive(row.source_until) or row.source_until <= row.accepted_at:
            return False
        if row.kind == "archive":
            if row.video_id is not None or not 0 < len(row.members) <= limits.max_archive_members:
                return False
        elif not _id(row.video_id) or row.members:
            return False
    if row.phase in {"reserved", "verified"}:
        if row.job_id is not None:
            return False
    elif not _id(row.job_id):
        return False

    if row.phase == "running":
        if (row.attempts < 1 or not _id(row.lease_owner) or type(row.lease_started_at) is not int
            or not row.accepted_at <= row.lease_started_at <= state.last_tick
            or type(row.lease_until) is not int or row.settled_at is not None
            or row.lease_until != min(row.lease_started_at + row.attempt_seconds, row.tail_until, row.source_until)
            or row.lease_until <= row.lease_started_at):
            return False
    else:
        if any(value is not None for value in (row.lease_owner, row.lease_until, row.lease_started_at)):
            return False
        if row.phase in {"retry_wait", "completed", "failed"}:
            if (row.attempts < 1 or (row.phase == "retry_wait" and row.attempts >= row.max_attempts)
                or type(row.settled_at) is not int or not row.accepted_at <= row.settled_at <= state.last_tick
                or row.settled_at >= min(row.tail_until, row.source_until)):
                return False
        elif row.attempts != 0 or row.settled_at is not None:
            return False
    if row.kind == "archive" and row.phase == "completed":
        return _id(row.artifact_id) and _positive(row.artifact_until) and row.artifact_until > row.settled_at
    return row.artifact_id is None and row.artifact_until is None


def _subjects_owned(state: Ledger, owner: str, video_ids: tuple[str, ...]) -> bool:
    return not any(row.key.owner != owner and (row.video_id in video_ids
                   or any(video in video_ids for video, _ in row.members)) for row in state.records)


def _analysis_ids_match(state: Ledger, owner: str, members: tuple[tuple[str, str], ...]) -> bool:
    previous = {analysis: (row.key.owner, video) for row in state.records for video, analysis in row.members}
    return all(previous.get(analysis, (owner, video)) == (owner, video) for video, analysis in members)


def accept_work(state: Ledger, key: Key, kind: str, now: int, *, checks_verified: bool,
                permit_verified: bool = False,
                video_id: str | None = None, source_until: int | None = None,
                members: tuple[tuple[str, str], ...] = (), job_id: str | None = None) -> tuple[Ledger, str]:
    """Atomic admission under a conceptual lock; an old receipt is never a new grant."""
    if (not _clock(state, now) or not _key_valid(key) or checks_verified is not True
        or type(kind) is not str or kind not in {"upload", "reanalysis", "archive"}
        or not _members_valid(members) or type(permit_verified) is not bool):
        return state, "denied"
    if kind == "upload":
        if video_id is not None or source_until is not None or members or job_id is not None:
            return state, "denied"
    elif (not _id(job_id) or not _positive(source_until) or now >= source_until
          or (kind == "reanalysis" and (not _id(video_id) or members))
          or (kind == "archive" and (video_id is not None or not members))):
        return state, "denied"
    old = _find(state, key.receipt_id)
    if old:
        same = old.key == key and old.kind == kind
        # An upload starts without a video/job; those are assigned later. A lost
        # acceptance acknowledgement returns the original receipt only.
        if kind != "upload":
            same = same and (old.video_id, old.source_until, old.members, old.job_id) == (video_id, source_until, members, job_id)
        return state, "existing_receipt" if same else "denied"
    if (key.generation != state.generation or state.accepting is not True or permit_verified is not True
        or not _limits_valid(state.limits)
        or now >= state.limits.intake_end or len(state.records) >= state.limits.max_acceptances
        or _known_id(state, key.receipt_id)):
        return state, "denied"
    if kind == "upload":
        row = Work(key, kind, now, now + state.limits.tail_seconds, state.limits.max_attempts,
                   state.limits.attempt_seconds, "reserved", reservation_until=now + state.limits.reservation_seconds)
    else:
        subjects = (video_id,) if kind == "reanalysis" else tuple(video for video, _ in members)
        if (job_id == key.receipt_id or _known_id(state, job_id) or not _subjects_owned(state, key.owner, subjects)
            or not _analysis_ids_match(state, key.owner, members)
            or len(members) > state.limits.max_archive_members):
            return state, "denied"
        row = Work(key, kind, now, now + state.limits.tail_seconds, state.limits.max_attempts,
                   state.limits.attempt_seconds, "queued", video_id=video_id, source_until=source_until,
                   members=members, job_id=job_id)
    return replace(state, records=(*state.records, row), last_tick=now), "accepted"


def _owned(state: Ledger, key: Key, now: int, checks_verified: bool) -> Work | None:
    if not _clock(state, now) or not _key_valid(key) or checks_verified is not True:
        return None
    row = _find(state, key.receipt_id)
    return row if row and row.key == key else None


def _update(state: Ledger, row: Work, now: int, code: str, **fields) -> tuple[Ledger, str]:
    revised = replace(row, **fields)
    return replace(state, records=tuple(revised if old.key == row.key else old for old in state.records),
                   last_tick=now), code


def verify_upload(state: Ledger, key: Key, video_id: str, source_until: int, now: int,
                  *, checks_verified: bool) -> tuple[Ledger, str]:
    """Bind a generated video once, only to an already committed reservation."""
    row = _owned(state, key, now, checks_verified)
    if not row or row.kind != "upload" or not _id(video_id) or not _positive(source_until):
        return state, "denied"
    if row.video_id is not None:
        same = (row.video_id, row.source_until) == (video_id, source_until) and now < row.source_until
        return state, "existing_receipt" if same else "denied"
    if (row.phase != "reserved" or not now < min(row.reservation_until, row.tail_until, source_until)
        or any(old.video_id == video_id or any(video == video_id for video, _ in old.members) for old in state.records)):
        return state, "denied"
    return _update(state, row, now, "verified", video_id=video_id, source_until=source_until, phase="verified")


def queue_initial(state: Ledger, key: Key, video_id: str, job_id: str, now: int,
                  *, checks_verified: bool, capacity_available: bool) -> tuple[Ledger, str]:
    """Consume exactly once, together with the successful durable job admission."""
    row = _owned(state, key, now, checks_verified)
    if (not row or row.kind != "upload" or not _id(video_id) or row.video_id != video_id
        or not _id(job_id) or not now < row.source_until or type(capacity_available) is not bool):
        return state, "denied"
    if row.job_id is not None:
        return state, "existing_receipt" if row.job_id == job_id else "denied"
    if row.phase != "verified" or now >= row.tail_until or _known_id(state, job_id):
        return state, "denied"
    if not capacity_available:
        return state, "queue_full"
    return _update(state, row, now, "queued", job_id=job_id, phase="queued")


def _job(state: Ledger, key: Key, job_id: str, video_id: str | None,
         members: tuple[tuple[str, str], ...], now: int, checks_verified: bool) -> Work | None:
    row = _owned(state, key, now, checks_verified)
    if (not row or not _id(job_id) or not _members_valid(members) or row.source_until is None
        or (video_id is not None and not _id(video_id))
        or (row.job_id, row.video_id, row.members) != (job_id, video_id, members)
        or now >= min(row.tail_until, row.source_until)):
        return None
    return row


def claim_attempt(state: Ledger, key: Key, job_id: str, *, worker_id: str, attempt: int, now: int,
                  checks_verified: bool, video_id: str | None = None,
                  members: tuple[tuple[str, str], ...] = (), prior_stopped: bool = False) -> tuple[Ledger, str]:
    """Only a fresh bounded claim is authority to execute; duplicate claims are denied."""
    row = _job(state, key, job_id, video_id, members, now, checks_verified)
    if (not row or not _id(worker_id) or not _positive(attempt) or type(prior_stopped) is not bool
        or attempt != row.attempts + 1 or attempt > row.max_attempts):
        return state, "denied"
    if row.phase == "running":
        # Expiry fences publication but does not prove physical containment.
        if not prior_stopped or now < row.lease_until:
            return state, "denied"
    elif row.phase not in {"queued", "retry_wait"}:
        return state, "denied"
    lease_until = min(now + row.attempt_seconds, row.tail_until, row.source_until)
    return _update(state, row, now, "claimed", attempts=attempt, phase="running",
                   lease_owner=worker_id, lease_started_at=now, lease_until=lease_until, settled_at=None)


def settle_attempt(state: Ledger, key: Key, job_id: str, *, worker_id: str, attempt: int, now: int,
                   checks_verified: bool, outcome: str, video_id: str | None = None,
                   members: tuple[tuple[str, str], ...] = (), artifact_id: str | None = None,
                   artifact_until: int | None = None) -> tuple[Ledger, str]:
    """Current matching attempt only; normal publication/revocation checks still apply."""
    row = _job(state, key, job_id, video_id, members, now, checks_verified)
    if (not row or row.phase != "running" or not _id(worker_id) or not _positive(attempt)
        or (row.lease_owner, row.attempts) != (worker_id, attempt) or now >= row.lease_until
        or type(outcome) is not str or outcome not in {"completed", "retryable", "failed"}):
        return state, "denied"
    if row.kind == "archive" and outcome == "completed":
        if (not _id(artifact_id) or _known_id(state, artifact_id) or not _positive(artifact_until)
            or artifact_until <= now):
            return state, "denied"
    elif artifact_id is not None or artifact_until is not None:
        return state, "denied"
    phase = outcome if outcome != "retryable" else "retry_wait" if attempt < row.max_attempts else "failed"
    return _update(state, row, now, phase, phase=phase, lease_owner=None, lease_started_at=None,
                   lease_until=None, settled_at=now, artifact_id=artifact_id, artifact_until=artifact_until)


def may_continue_reservation(state: Ledger, key: Key, now: int, *, checks_verified: bool) -> bool:
    """Budget does not revoke a prior reservation; never issues a new write grant."""
    row = _owned(state, key, now, checks_verified)
    return bool(row and row.kind == "upload" and row.phase == "reserved"
                and now < min(row.reservation_until, row.tail_until))


def can_read_archive(state: Ledger, key: Key, job_id: str, artifact_id: str, now: int,
                     *, checks_verified: bool) -> bool:
    """Existing published artifact only, not a generation or access grant."""
    row = _owned(state, key, now, checks_verified)
    return bool(row and row.kind == "archive" and row.phase == "completed"
                and _id(job_id) and _id(artifact_id) and (row.job_id, row.artifact_id) == (job_id, artifact_id)
                and row.artifact_until is not None and now < row.artifact_until)


def independent_access(action: str, *, checks_verified: bool) -> bool:
    """Existing trusted-route classification, never an alternative authorization."""
    return checks_verified is True and type(action) is str and action in {
        "existing_read", "existing_download", "privacy_request", "deletion", "support", "cleanup",
    }
