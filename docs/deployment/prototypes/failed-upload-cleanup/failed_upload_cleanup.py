"""Inactive single-upload transaction model. No database, application, or provider I/O."""
from dataclasses import dataclass, replace
from uuid import UUID


@dataclass(frozen=True)
class Binding:
    owner_id: str
    video_id: str
    reservation_id: str
    acceptance_generation: int  # Original committed generation, not the current gate.
    provider: str
    bucket: str
    source_path: str


@dataclass(frozen=True)
class Observation:
    binding: Binding
    observation_id: str
    outcome: str


@dataclass(frozen=True)
class CompletionProof:
    binding: Binding
    observation_ids: tuple[str, ...]
    evidence_id: str
    provider_absence_verified: bool
    existing_fences_clear_verified: bool


@dataclass(frozen=True)
class Receipt:
    binding: Binding
    observations: tuple[Observation, ...] = ()
    proof: CompletionProof | None = None


@dataclass(frozen=True)
class Snapshot:
    video: Binding
    reservation: Binding
    video_status: str
    save_state: str
    is_saved: bool
    discarded: bool
    reservation_state: str
    video_paths: tuple[str, ...]  # Exact deduplicated, nonempty field snapshot.
    accepted_jobs: tuple[str, ...]  # Any accepted Analysis Job, including terminal history.
    other_dependencies: bool  # Generated/archive/other outbox or ambiguous resource scope.
    owner_active: bool
    pending_write_records: int  # Current existing completion predicate, not only dispatching rows.
    receipt: Receipt | None = None


def _id(value: object) -> bool:
    if type(value) is not str:
        return False
    try:
        return str(UUID(value)) == value and UUID(value).int != 0
    except ValueError:
        return False


def _binding(value: Binding) -> bool:
    if (type(value) is not Binding
        or not all(_id(v) for v in (value.owner_id, value.video_id, value.reservation_id))
        or type(value.acceptance_generation) is not int or value.acceptance_generation <= 0
        or type(value.provider) is not str or value.provider != "supabase"
        or type(value.bucket) is not str or value.bucket != "videos"
        or type(value.source_path) is not str):
        return False
    # Only the exact current Supabase-reserved source shape. No prefix sweeps.
    base = f"{value.owner_id}/source/{value.reservation_id}"
    return value.source_path in tuple(base + ext for ext in (".mp4", ".mov", ".m4v", ".webm"))


def _observation(value: Observation, binding: Binding) -> bool:
    return (type(value) is Observation and _binding(value.binding) and value.binding == binding
            and _id(value.observation_id) and type(value.outcome) is str
            and value.outcome in {"remove_acknowledged", "failed", "unknown"})


def _proof(value: CompletionProof, receipt: Receipt, pending: int) -> bool:
    return (type(value) is CompletionProof and _binding(value.binding) and value.binding == receipt.binding
            and type(value.observation_ids) is tuple and all(_id(i) for i in value.observation_ids)
            and value.observation_ids == tuple(o.observation_id for o in receipt.observations)
            and _id(value.evidence_id) and value.evidence_id not in value.observation_ids
            and value.provider_absence_verified is True and value.existing_fences_clear_verified is True
            and pending == 0)


def _receipt(value: Receipt, pending: int) -> bool:
    return (type(value) is Receipt and _binding(value.binding) and type(value.observations) is tuple
            and all(_observation(o, value.binding) for o in value.observations)
            and len({o.observation_id for o in value.observations}) == len(value.observations)
            and (value.proof is None or _proof(value.proof, value, pending)))


def _snapshot(state: Snapshot) -> bool:
    if (type(state) is not Snapshot or not _binding(state.video) or not _binding(state.reservation)
        or state.video != state.reservation or type(state.video_status) is not str
        or type(state.save_state) is not str or type(state.reservation_state) is not str
        or not all(type(v) is bool for v in (state.is_saved, state.discarded,
                                            state.other_dependencies, state.owner_active))
        or type(state.pending_write_records) is not int or state.pending_write_records < 0
        or type(state.video_paths) is not tuple
        or not all(type(path) is str and bool(path) for path in state.video_paths)
        or len(set(state.video_paths)) != len(state.video_paths)
        or type(state.accepted_jobs) is not tuple or not all(_id(j) for j in state.accepted_jobs)
        or len(set(state.accepted_jobs)) != len(state.accepted_jobs)):
        return False
    if state.receipt is None:
        return True
    return (_receipt(state.receipt, state.pending_write_records) and state.receipt.binding == state.video
            and state.video_status == "failed" and state.discarded is True
            and state.save_state == "pending" and state.is_saved is False
            and state.reservation_state == "verified" and not state.accepted_jobs
            and state.other_dependencies is False and state.video_paths == (state.video.source_path,))


def _matches(state: Snapshot, binding: Binding, checks_verified: bool) -> bool:
    # These are authoritative, current, serialized readbacks in the model, not client flags.
    return (_snapshot(state) and _binding(binding) and state.video == binding
            and state.owner_active is True and checks_verified is True)


def _unaccepted(state: Snapshot) -> bool:
    return (state.receipt is None and state.video_status == "uploaded"
            and state.save_state == "pending" and state.is_saved is False and state.discarded is False
            and state.reservation_state == "verified" and not state.accepted_jobs
            and state.other_dependencies is False and state.video_paths == (state.video.source_path,))


def acknowledge_abandonment(state: Snapshot, binding: Binding, *,
                            checks_verified: bool, abandonment_authorized: bool) -> tuple[Snapshot, str]:
    """Atomically commit a tombstone and exact pending receipt, never a Storage action."""
    if abandonment_authorized is not True or not _matches(state, binding, checks_verified):
        return state, "denied"
    if state.receipt is not None:
        # A lost acknowledgement returns the exact committed state, not new work.
        return state, "existing_receipt"
    if not _unaccepted(state):
        return state, "denied"
    return replace(state, video_status="failed", discarded=True,
                   receipt=Receipt(binding)), "cleanup_recorded"


def read_cleanup_status(state: Snapshot, binding: Binding, *, checks_verified: bool) -> dict | None:
    """Truthful exact-source status; never a charge-release/account-erasure authorization."""
    if not _matches(state, binding, checks_verified) or state.receipt is None:
        return None
    r = state.receipt
    return {"access_revoked": True, "cleanup_state": "source_verified" if r.proof else "pending",
            "storage_observation": r.observations[-1].outcome if r.observations else "not_observed",
            "source_cleanup_verified": r.proof is not None,
            "charge_release_authorized": False}


def accept_initial_analysis(state: Snapshot, binding: Binding, job_id: str, *,
                            checks_verified: bool, capacity_available: bool) -> tuple[Snapshot, str]:
    """Competing initial acceptance under the same conceptual transaction lock."""
    if (not _matches(state, binding, checks_verified) or not _id(job_id)
        or type(capacity_available) is not bool or state.receipt is not None):
        return state, "denied"
    if (state.accepted_jobs == (job_id,) and state.reservation_state == "consumed"
        and state.discarded is False and state.video_status in {"queued", "processing", "completed", "failed"}):
        return state, "existing_job"
    if not _unaccepted(state):
        return state, "denied"
    if not capacity_available:
        return state, "queue_full"
    return replace(state, video_status="queued", reservation_state="consumed",
                   accepted_jobs=(job_id,)), "analysis_accepted"


def record_storage_observation(state: Snapshot, binding: Binding, observation: Observation, *,
                               checks_verified: bool) -> tuple[Snapshot, str]:
    """Record an already-observed exact outcome, never dispatch or schedule provider I/O."""
    if (not _matches(state, binding, checks_verified) or state.receipt is None
        or not _observation(observation, binding)):
        return state, "denied"
    r = state.receipt
    for old in r.observations:
        if old.observation_id == observation.observation_id:
            return state, "existing_observation" if old == observation else "denied"
    if r.proof is not None:
        return state, "denied"
    return replace(state, receipt=replace(r, observations=(*r.observations, observation))), "observation_recorded"


def settle_exact_source(state: Snapshot, binding: Binding, proof: CompletionProof, *,
                        checks_verified: bool) -> tuple[Snapshot, str]:
    """Commit a positive exact-source evidence receipt only while existing fences permit."""
    if (not _matches(state, binding, checks_verified) or state.receipt is None
        or not _proof(proof, state.receipt, state.pending_write_records)):
        return state, "denied"
    r = state.receipt
    if r.proof is not None:
        return state, "existing_settlement" if r.proof == proof else "denied"
    return replace(state, receipt=replace(r, proof=proof)), "source_verified"
