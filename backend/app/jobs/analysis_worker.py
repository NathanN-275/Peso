from __future__ import annotations

import argparse
import json
import logging
import multiprocessing
import os
import queue
import signal
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from types import FrameType
from typing import Any, Protocol
from uuid import uuid4

from ..services.analysis_job_repository import AnalysisJobRepository
from ..services.phase_timing import record_queue_wait
from .process_memory import ProcessMemoryPeaks, process_tree_rss_bytes


logger = logging.getLogger(__name__)
DEFAULT_LEASE_SECONDS = 3600
DEFAULT_POLL_SECONDS = 2.0
DEFAULT_RECOVERY_SECONDS = 60.0
DEFAULT_NORMAL_TIMEOUT_SECONDS = 180
DEFAULT_MAX_TIMEOUT_SECONDS = 600
DEFAULT_LONG_CLIP_TIMEOUT_MULTIPLIER = 3.0
MEMORY_SAMPLE_SECONDS = 0.1
PUBLIC_ANALYSIS_STAGES = {"downloading", "pose", "barbell_tracking", "saving"}


def _positive_int_env(name: str, default: int) -> int:
  try:
    return max(1, int(os.getenv(name, str(default))))
  except ValueError:
    return default


def _positive_float_env(name: str, default: float) -> float:
  try:
    return max(0.1, float(os.getenv(name, str(default))))
  except ValueError:
    return default


def analysis_timeout_seconds(
  duration_ms: int | None,
  *,
  normal_timeout_seconds: int = DEFAULT_NORMAL_TIMEOUT_SECONDS,
  max_timeout_seconds: int = DEFAULT_MAX_TIMEOUT_SECONDS,
  long_clip_multiplier: float = DEFAULT_LONG_CLIP_TIMEOUT_MULTIPLIER,
) -> int:
  duration_seconds = float(duration_ms or 0) / 1000.0
  if duration_seconds <= 60.0:
    return normal_timeout_seconds
  scaled_timeout = int(round(duration_seconds * long_clip_multiplier))
  return min(max(scaled_timeout, normal_timeout_seconds), max_timeout_seconds)


def classify_analysis_failure(error_type: str, message: str) -> tuple[str, bool]:
  normalized = f"{error_type} {message}".lower()
  if any(
    marker in normalized
    for marker in (
      "unable to open uploaded video",
      "invalid video",
      "invalid_video",
      "unsupported video",
      "video duration",
      "was not found",
      "valid video stream",
      "contents do not match the selected video format",
      "unable to validate uploaded video contents",
    )
  ):
    return "invalid_video", False
  if "timeout" in normalized or "timed out" in normalized:
    return "analysis_timeout", False
  if any(
    marker in normalized
    for marker in (
      "storage",
      "network",
      "connection",
      "temporar",
      "rate limit",
      "service unavailable",
      "httpx",
      "supabase",
    )
  ):
    return "transient_infrastructure", True
  return "analysis_runtime", True


@dataclass(frozen=True)
class AnalysisRunOutcome:
  succeeded: bool
  error: str | None = None
  failure_class: str | None = None
  retryable: bool = False
  peak_rss_bytes: int = 0
  stage_peak_rss_bytes: dict[str, int] | None = None
  peak_rss_mb: float = 0.0
  stage_peak_rss_mb: dict[str, float] | None = None


class AnalysisRunner(Protocol):
  def run(
    self,
    video_id: str,
    *,
    job_id: str,
    worker_id: str,
    attempt_count: int,
    timeout_seconds: int,
    on_stage: Callable[[str], None],
    cancel_event: threading.Event,
  ) -> AnalysisRunOutcome: ...


class InlineAnalysisRunner:
  """Test seam for injected analyzers; production work uses a child process."""

  def __init__(self, analyzer: Callable[[str], None]) -> None:
    self.analyzer = analyzer

  def run(
    self,
    video_id: str,
    *,
    job_id: str,
    worker_id: str,
    attempt_count: int,
    timeout_seconds: int,
    on_stage: Callable[[str], None],
    cancel_event: threading.Event,
  ) -> AnalysisRunOutcome:
    del job_id, worker_id, attempt_count, timeout_seconds, on_stage
    if cancel_event.is_set():
      return AnalysisRunOutcome(False, "Analysis lease is unavailable.", "analysis_lease_lost", False)
    try:
      self.analyzer(video_id)
    except Exception as error:
      failure_class, retryable = classify_analysis_failure(type(error).__name__, str(error))
      return AnalysisRunOutcome(False, str(error), failure_class, retryable)
    if cancel_event.is_set():
      return AnalysisRunOutcome(False, "Analysis lease is unavailable.", "analysis_lease_lost", False)
    return AnalysisRunOutcome(True)


def _run_analysis_child(
  video_id: str, job_id: str, worker_id: str, attempt_count: int,
  messages: Any, startup: Any, deadline: float | None = None,
) -> None:
  if os.name == "posix":
    os.setsid()
  messages.put({"type": "ready", "pid": os.getpid(),
                "pgid": os.getpgrp() if os.name == "posix" else None})
  # Do not create subprocesses before the supervisor confirms our owned group.
  if not startup.wait(10):
    return
  from ..services.security_logging import configure_security_logging
  configure_security_logging()
  # Keep the worker supervisor small: import native analysis dependencies only
  # after the isolated child has started and a durable job has been claimed.
  from ..analysis.pipeline import analyze_video

  def report_stage(stage: str) -> None:
    messages.put({"type": "stage", "stage": stage, "job_id": job_id})

  try:
    analyze_video(
      video_id, job_id=job_id, worker_id=worker_id, attempt_count=attempt_count,
      progress_callback=report_stage, worker_deadline=deadline,
    )
  except BaseException as error:
    messages.put({
      "type": "failed",
      "job_id": job_id,
      "error_type": type(error).__name__,
      "error": str(error),
    })
  else:
    messages.put({"type": "completed", "job_id": job_id})


def _signal_owned_group(process: multiprocessing.Process, group: int, sig: int) -> None:
  # macOS can return EPERM while the child and orphaned descendants
  # are being reaped. Only retry after confirming the child has exited.
  retry_until = None
  while True:
    try:
      os.killpg(group, sig)
      return
    except PermissionError:
      if sys.platform != "darwin":
        raise
      if retry_until is None:
        process.join(timeout=0.25)
        if process.is_alive():
          raise
        retry_until = time.monotonic() + 0.25
      elif time.monotonic() >= retry_until:
        raise
      time.sleep(0.01)


class InterruptibleAnalysisRunner:
  """Run one analysis in a process that can be terminated at its hard deadline."""

  def __init__(
    self,
    *,
    poll_seconds: float = 0.25,
    memory_sample_seconds: float = MEMORY_SAMPLE_SECONDS,
    rss_reader: Callable[[int], int] = process_tree_rss_bytes,
  ) -> None:
    self.poll_seconds = max(0.05, poll_seconds)
    self.memory_sample_seconds = max(0.01, memory_sample_seconds)
    self.rss_reader = rss_reader

  def run(
    self,
    video_id: str,
    *,
    job_id: str,
    worker_id: str,
    attempt_count: int,
    timeout_seconds: int,
    on_stage: Callable[[str], None],
    cancel_event: threading.Event,
  ) -> AnalysisRunOutcome:
    if cancel_event.is_set():
      return AnalysisRunOutcome(False, "Analysis lease is unavailable.", "analysis_lease_lost", False)
    context = multiprocessing.get_context("spawn")
    messages = context.Queue()
    startup = context.Event()
    deadline = time.monotonic() + timeout_seconds
    process = context.Process(
      target=_run_analysis_child,
      args=(video_id, job_id, worker_id, attempt_count, messages, startup, deadline),
      name=f"analysis-{video_id}",
    )
    process.start()
    cancellation_finished = threading.Event()
    owned_group: int | None = None

    def signal_child(*, kill: bool = False) -> None:
      # The child owns this process group; FFmpeg descendants share it.
      if owned_group is not None:
        try:
          _signal_owned_group(process, owned_group, signal.SIGKILL if kill else signal.SIGTERM)
          return
        except ProcessLookupError:
          pass
      if process.is_alive():
        if kill:
          process.kill()
        else:
          process.terminate()

    def watch_cancellation() -> None:
      while not cancellation_finished.is_set():
        if cancel_event.wait(0.05):
          signal_child()
          if not cancellation_finished.wait(2.0):
            signal_child(kill=True)
          return

    cancellation_thread = threading.Thread(
      target=watch_cancellation, name=f"cancel-{job_id}", daemon=True)
    cancellation_thread.start()
    next_memory_sample_at = time.monotonic()
    outcome: AnalysisRunOutcome | None = None
    current_stage = "starting"
    memory_peaks = ProcessMemoryPeaks()

    def sample_memory() -> None:
      rss_bytes = max(0, int(self.rss_reader(process.pid or 0)))
      memory_peaks.record(current_stage, rss_bytes)

    def with_memory(result: AnalysisRunOutcome) -> AnalysisRunOutcome:
      peak_rss_mb, stage_peak_rss_mb = memory_peaks.as_megabytes()
      return AnalysisRunOutcome(
        succeeded=result.succeeded,
        error=result.error,
        failure_class=result.failure_class,
        retryable=result.retryable,
        peak_rss_bytes=memory_peaks.peak_rss_bytes,
        stage_peak_rss_bytes=dict(memory_peaks.stage_peak_rss_bytes),
        peak_rss_mb=peak_rss_mb,
        stage_peak_rss_mb=stage_peak_rss_mb,
      )

    try:
      while process.is_alive() and outcome is None:
        if cancel_event.is_set():
          return with_memory(AnalysisRunOutcome(
            False, "Analysis lease is unavailable.", "analysis_lease_lost", False))
        now = time.monotonic()
        if now >= next_memory_sample_at:
          sample_memory()
          next_memory_sample_at = now + self.memory_sample_seconds
        remaining = deadline - time.monotonic()
        if remaining <= 0:
          return with_memory(AnalysisRunOutcome(
            False,
            f"Analysis exceeded its {timeout_seconds}-second deadline.",
            "analysis_timeout",
            False,
          ))
        try:
          until_memory_sample = max(0.0, next_memory_sample_at - time.monotonic())
          message = messages.get(
            timeout=min(self.poll_seconds, remaining, until_memory_sample or self.memory_sample_seconds)
          )
        except queue.Empty:
          continue
        if message.get("type") == "ready":
          if message.get("pid") != process.pid:
            raise RuntimeError("Analysis child readiness did not match its process.")
          if os.name == "posix":
            if message.get("pgid") != process.pid or os.getpgid(process.pid) != process.pid:
              raise RuntimeError("Analysis child did not establish its owned process group.")
            owned_group = process.pid
          startup.set()
          continue
        if message.get("type") == "stage":
          current_stage = str(message.get("stage") or current_stage)
        outcome = self._handle_message(message, on_stage)
        if cancel_event.is_set():
          return with_memory(AnalysisRunOutcome(
            False, "Analysis lease is unavailable.", "analysis_lease_lost", False))

      if cancel_event.is_set():
        return with_memory(AnalysisRunOutcome(
          False, "Analysis lease is unavailable.", "analysis_lease_lost", False))
      sample_memory()
      process.join(timeout=2.0)
      while outcome is None:
        try:
          message = messages.get_nowait()
        except queue.Empty:
          break
        outcome = self._handle_message(message, on_stage)
      if cancel_event.is_set():
        return with_memory(AnalysisRunOutcome(
          False, "Analysis lease is unavailable.", "analysis_lease_lost", False))
      if outcome is not None:
        return with_memory(outcome)
      return with_memory(AnalysisRunOutcome(
        False,
        f"Analysis process exited with code {process.exitcode} without a completion result.",
        "worker_process_exit",
        True,
      ))
    finally:
      cancellation_finished.set()
      cancellation_thread.join(timeout=0.1)
      signal_child()
      process.join(timeout=2.0)
      # Escalate for a child or descendant that ignored termination.
      signal_child(kill=True)
      process.join(timeout=2.0)
      messages.close()
      messages.join_thread()

  @staticmethod
  def _handle_message(
    message: dict[str, Any],
    on_stage: Callable[[str], None],
  ) -> AnalysisRunOutcome | None:
    message_type = message.get("type")
    if message_type == "stage":
      stage = str(message.get("stage") or "")
      if stage in PUBLIC_ANALYSIS_STAGES:
        on_stage(stage)
      return None
    if message_type == "completed":
      return AnalysisRunOutcome(True)
    if message_type == "failed":
      error_type = str(message.get("error_type") or "RuntimeError")
      error = str(message.get("error") or "Unknown analysis failure.")
      failure_class, retryable = classify_analysis_failure(error_type, error)
      return AnalysisRunOutcome(False, error, failure_class, retryable)
    return None


class _LeaseHeartbeat:
  def __init__(
    self,
    *,
    jobs: AnalysisJobRepository,
    job_id: str,
    worker_id: str,
    attempt_count: int,
    lease_seconds: int,
  ) -> None:
    self.jobs = jobs
    self.job_id = job_id
    self.worker_id = worker_id
    self.attempt_count = attempt_count
    self.lease_seconds = lease_seconds
    self.interval_seconds = max(30.0, min(300.0, lease_seconds / 3))
    self.stop_event = threading.Event()
    self.cancel_event = threading.Event()
    self.thread = threading.Thread(target=self._run, name=f"lease-{job_id}", daemon=True)

  def start(self) -> None:
    self.thread.start()

  def stop(self) -> None:
    self.stop_event.set()
    self.thread.join(timeout=2.0)

  def _run(self) -> None:
    while not self.stop_event.wait(self.interval_seconds):
      try:
        renewed = self.jobs.renew(
          self.job_id,
          self.worker_id,
          attempt_count=self.attempt_count,
          lease_seconds=self.lease_seconds,
        )
        if not renewed:
          self.cancel_event.set()
          logger.error("Worker %s lost lease for analysis job %s.", self.worker_id, self.job_id)
          return
      except Exception:
        self.cancel_event.set()
        logger.exception("Unable to renew lease for analysis job %s.", self.job_id)
        return


class AnalysisWorker:
  def __init__(
    self,
    *,
    jobs: AnalysisJobRepository | None = None,
    analyzer: Callable[[str], None] | None = None,
    runner: AnalysisRunner | None = None,
    worker_id: str | None = None,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
    recovery_seconds: float = DEFAULT_RECOVERY_SECONDS,
    normal_timeout_seconds: int = DEFAULT_NORMAL_TIMEOUT_SECONDS,
    max_timeout_seconds: int = DEFAULT_MAX_TIMEOUT_SECONDS,
    long_clip_timeout_multiplier: float = DEFAULT_LONG_CLIP_TIMEOUT_MULTIPLIER,
  ) -> None:
    if worker_id is not None:
      if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("Worker ID must contain a nonblank name.")
      worker_id = worker_id.strip()
    self.jobs = jobs or AnalysisJobRepository()
    self.runner = runner or (
      InlineAnalysisRunner(analyzer) if analyzer is not None else InterruptibleAnalysisRunner()
    )
    self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"
    self.lease_seconds = max(60, lease_seconds)
    self.poll_seconds = max(0.1, poll_seconds)
    self.recovery_seconds = max(1.0, recovery_seconds)
    self.normal_timeout_seconds = max(1, normal_timeout_seconds)
    self.max_timeout_seconds = max(self.normal_timeout_seconds, max_timeout_seconds)
    self.long_clip_timeout_multiplier = max(1.0, long_clip_timeout_multiplier)
    self.stop_event = threading.Event()

  def stop(self) -> None:
    self.stop_event.set()

  def recover_expired(self) -> dict[str, int]:
    report = self.jobs.recover_expired()
    if report["retried_count"] or report["failed_count"]:
      logger.warning("Recovered expired analysis jobs: %s", report)
    return report

  def run_once(self) -> bool:
    job = self.jobs.claim(self.worker_id, lease_seconds=self.lease_seconds)
    if job is None:
      return False

    AnalysisJobRepository.validate_claim(job)
    job_id = job["id"]
    video_id = job["video_id"]
    attempt_count = job["attempt_count"]
    heartbeat = _LeaseHeartbeat(
      jobs=self.jobs,
      job_id=job_id,
      worker_id=self.worker_id,
      attempt_count=attempt_count,
      lease_seconds=self.lease_seconds,
    )
    logger.info("Worker %s claimed analysis job %s for video %s.", self.worker_id, job_id, video_id)
    timestamps = job.get("stage_timestamps")
    queued_at = timestamps.get("queued") if isinstance(timestamps, dict) else None
    record_queue_wait(queued_at or job.get("created_at"), video_id)
    heartbeat.start()
    try:
      duration_value = self.jobs.video_duration_ms(video_id)
      duration_ms = duration_value if isinstance(duration_value, int) else None
      timeout_seconds = analysis_timeout_seconds(
        duration_ms,
        normal_timeout_seconds=self.normal_timeout_seconds,
        max_timeout_seconds=self.max_timeout_seconds,
        long_clip_multiplier=self.long_clip_timeout_multiplier,
      )

      def report_stage(stage: str) -> None:
        if stage not in PUBLIC_ANALYSIS_STAGES or heartbeat.cancel_event.is_set():
          return
        try:
          if not self.jobs.progress(job_id, self.worker_id, stage, attempt_count=attempt_count):
            heartbeat.cancel_event.set()
            logger.error("Worker %s lost analysis job %s while reporting %s.", self.worker_id, job_id, stage)
        except Exception:
          heartbeat.cancel_event.set()
          logger.exception("Unable to persist stage %s for analysis job %s.", stage, job_id)

      report_stage("downloading")
      if heartbeat.cancel_event.is_set():
        return True
      outcome = self.runner.run(
        video_id,
        job_id=job_id,
        worker_id=self.worker_id,
        attempt_count=attempt_count,
        timeout_seconds=timeout_seconds,
        on_stage=report_stage,
        cancel_event=heartbeat.cancel_event,
      )
      logger.info(
        "Analysis process memory event=analysis_process_memory job_id=%s video_id=%s "
        "sample_interval_ms=%s peak_rss_bytes=%s peak_rss_mb=%.2f "
        "stage_peak_rss_bytes=%s stage_peak_rss_mb=%s "
        "authority=render_metrics_and_events",
        job_id,
        video_id,
        int(MEMORY_SAMPLE_SECONDS * 1000),
        outcome.peak_rss_bytes,
        outcome.peak_rss_mb,
        json.dumps(outcome.stage_peak_rss_bytes or {}, sort_keys=True, separators=(",", ":")),
        json.dumps(outcome.stage_peak_rss_mb or {}, sort_keys=True, separators=(",", ":")),
      )
      if heartbeat.cancel_event.is_set():
        logger.warning("Analysis stopped without updating job %s after lease uncertainty.", job_id)
        return True
      if not outcome.succeeded:
        next_status = self.jobs.fail(
          job_id,
          self.worker_id,
          outcome.error or "Unknown analysis failure.",
          attempt_count=attempt_count,
          failure_class=outcome.failure_class or "analysis_runtime",
          retryable=outcome.retryable,
        )
        logger.warning("Analysis job failure event=analysis_job_failure job_id=%s next_status=%s failure_class=%s", job_id, next_status or "unknown", outcome.failure_class)
        return True
    except Exception as error:
      logger.exception("Analysis worker failed while supervising job %s for video %s.", job_id, video_id)
      if heartbeat.cancel_event.is_set():
        return True
      failure_class, retryable = classify_analysis_failure(type(error).__name__, str(error))
      next_status = self.jobs.fail(
        job_id,
        self.worker_id,
        str(error),
        attempt_count=attempt_count,
        failure_class=failure_class,
        retryable=retryable,
      )
      logger.warning("Analysis job failure event=analysis_job_failure job_id=%s next_status=%s failure_class=%s", job_id, next_status or "unknown", failure_class)
    else:
      if heartbeat.cancel_event.is_set():
        return True
      if not self.jobs.complete(job_id, self.worker_id, attempt_count=attempt_count):
        logger.error("Analysis job %s completed work after losing its lease.", job_id)
      else:
        logger.info("Analysis job %s completed.", job_id)
    finally:
      heartbeat.stop()
    return True

  def run_forever(self) -> None:
    logger.info("Starting durable analysis worker %s.", self.worker_id)
    try:
      self.recover_expired()
    except Exception:
      logger.exception("Unable to perform initial expired-job recovery.")
    next_recovery_at = time.monotonic() + self.recovery_seconds
    while not self.stop_event.is_set():
      try:
        worked = self.run_once()
      except Exception:
        logger.exception("Analysis worker cycle failed; retrying after the poll interval.")
        worked = False

      if time.monotonic() >= next_recovery_at:
        try:
          self.recover_expired()
        except Exception:
          logger.exception("Unable to recover expired analysis jobs; the worker will retry.")
        next_recovery_at = time.monotonic() + self.recovery_seconds

      if not worked and self.stop_event.wait(self.poll_seconds):
        break
    logger.info("Stopped durable analysis worker %s.", self.worker_id)


def main() -> None:
  parser = argparse.ArgumentParser(
    description="Run the durable Peso video analysis worker.",
    allow_abbrev=False,
  )
  parser.add_argument("--once", action="store_true", help="Claim at most one available job and exit.")
  args = parser.parse_args()
  from ..services.security_logging import configure_security_logging
  configure_security_logging()
  worker = AnalysisWorker(
    lease_seconds=_positive_int_env("ANALYSIS_WORKER_LEASE_SECONDS", DEFAULT_LEASE_SECONDS),
    poll_seconds=_positive_float_env("ANALYSIS_WORKER_POLL_SECONDS", DEFAULT_POLL_SECONDS),
    recovery_seconds=_positive_float_env("ANALYSIS_WORKER_RECOVERY_SECONDS", DEFAULT_RECOVERY_SECONDS),
    normal_timeout_seconds=_positive_int_env(
      "ANALYSIS_NORMAL_TIMEOUT_SECONDS",
      DEFAULT_NORMAL_TIMEOUT_SECONDS,
    ),
    max_timeout_seconds=_positive_int_env(
      "ANALYSIS_MAX_TIMEOUT_SECONDS",
      DEFAULT_MAX_TIMEOUT_SECONDS,
    ),
    long_clip_timeout_multiplier=_positive_float_env(
      "ANALYSIS_LONG_CLIP_TIMEOUT_MULTIPLIER",
      DEFAULT_LONG_CLIP_TIMEOUT_MULTIPLIER,
    ),
  )

  def stop_worker(_signal: int, _frame: FrameType | None) -> None:
    worker.stop()

  signal.signal(signal.SIGINT, stop_worker)
  signal.signal(signal.SIGTERM, stop_worker)
  if args.once:
    worker.recover_expired()
    worker.run_once()
    return
  worker.run_forever()


if __name__ == "__main__":
  main()
