"""Robot-side capture loop for a guided face enrollment session.

The loop feeds camera frames to the existing enrollment controller on the robot and
commits once every sample has been accepted, so no per-frame request crosses the
network. Operators only read progress. Frames and embeddings are never retained or
logged here; the run keeps counts, timings and rejection reasons.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from dh360_hi.contracts.dto import EnrollmentProgressDTO, EnrollmentResultDTO
from dh360_hi.contracts.errors import ConflictAppError
from dh360_hi.vision.frame import Frame

logger = logging.getLogger(__name__)

# Cancel when the operator's dashboard stops reading progress for this long, so
# nobody is captured or enrolled after the supervising operator has gone.
OPERATOR_LEASE_SECONDS = 20.0
CAMERA_STALL_SECONDS = 10.0
COMMIT_ATTEMPTS = 3
COMMIT_RETRY_SECONDS = 1.0
_IDLE_WAIT_SECONDS = 0.05
_PAUSING_REASONS = ("identity_conflict", "uncertain_identity")
_ACTIVE_PHASES = ("capturing", "paused", "saving")


class EnrollmentCaptureRun:
    """One background capture run bound to a single enrollment session.

    Phases: capturing <-> paused -> saving -> completed, or failed / cancelled.
    """

    def __init__(
        self,
        initial: EnrollmentProgressDTO,
        *,
        next_frame: Callable[[], Frame | None],
        process: Callable[[str, Frame], EnrollmentProgressDTO | None],
        commit: Callable[[], EnrollmentResultDTO],
        has_session: Callable[[str], bool],
        discard: Callable[[str], None],
        attempt_interval_seconds: float,
        lease_seconds: float = OPERATOR_LEASE_SECONDS,
        stall_seconds: float = CAMERA_STALL_SECONDS,
    ) -> None:
        self.person_id = initial.person_id
        self.session_id = initial.session_id
        self.mode = initial.mode
        self._next_frame = next_frame
        self._process = process
        self._commit = commit
        self._has_session = has_session
        self._discard = discard
        self._attempt_interval = attempt_interval_seconds
        self._lease_seconds = lease_seconds
        self._stall_seconds = stall_seconds

        self._state_lock = threading.Lock()
        self._cancel = threading.Event()
        self._cancel_reason = "Cancelled"
        self._progress = initial
        self._phase = "capturing"
        self._error: str | None = None
        self._error_code: str | None = None
        self._conflict_display_name: str | None = None
        self._samples_enrolled = 0
        self._started = time.monotonic()
        self._finished: float | None = None
        self._last_seen = self._started
        self._frames = 0
        self._processing_seconds = 0.0
        self._thread = threading.Thread(
            target=self._run, name="dh360-enrollment-capture", daemon=True
        )

    # ------------------------------------------------------------------
    # Operator-facing controls
    # ------------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        if self._thread.is_alive():
            self._thread.join(timeout)

    def owns_current_thread(self) -> bool:
        return threading.current_thread() is self._thread

    @property
    def phase(self) -> str:
        with self._state_lock:
            return self._phase

    @property
    def is_active(self) -> bool:
        return self.phase in _ACTIVE_PHASES

    @property
    def progress(self) -> EnrollmentProgressDTO:
        with self._state_lock:
            return self._progress

    def touch(self) -> None:
        """Record that the supervising dashboard is still connected."""
        with self._state_lock:
            self._last_seen = time.monotonic()

    def pause(self) -> None:
        with self._state_lock:
            if self._phase == "capturing":
                self._phase = "paused"

    def resume(self, progress: EnrollmentProgressDTO) -> None:
        with self._state_lock:
            if self._phase == "paused":
                self._progress = progress
                self._phase = "capturing"

    def request_cancel(self, reason: str) -> bool:
        """Ask the loop to stop. Returns False once saving has started."""
        with self._state_lock:
            if self._phase == "saving":
                return False
            if self._phase in _ACTIVE_PHASES:
                self._cancel_reason = reason
                self._cancel.set()
                self._phase = "cancelled"
                self._error = reason
                self._progress = replace(self._progress, state="cancelled")
            return True

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            end = self._finished if self._finished is not None else time.monotonic()
            return {
                "phase": self._phase,
                "error": self._error,
                "error_code": self._error_code,
                "conflict_display_name": self._conflict_display_name,
                "samples_enrolled": self._samples_enrolled,
                "elapsed_seconds": round(end - self._started, 1),
            }

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run(self) -> None:
        try:
            self._capture()
        except Exception:
            logger.exception("Enrollment capture failed unexpectedly")
            self._fail("Enrollment capture failed on the robot. Please try again.")
        finally:
            self._close()

    def _capture(self) -> None:
        last_frame_id: int | None = None
        last_frame_at = time.monotonic()
        while not self._cancel.is_set():
            now = time.monotonic()
            with self._state_lock:
                phase = self._phase
                unattended = now - self._last_seen > self._lease_seconds
            if unattended:
                self.request_cancel("Dashboard connection was lost; enrollment cancelled.")
                return
            if phase == "paused":
                last_frame_at = now
                self._cancel.wait(_IDLE_WAIT_SECONDS)
                continue

            frame = self._next_frame()
            if frame is None or frame.frame_id == last_frame_id:
                if now - last_frame_at > self._stall_seconds:
                    self._fail("The robot camera stopped delivering frames.")
                    return
                self._cancel.wait(_IDLE_WAIT_SECONDS)
                continue
            last_frame_id = frame.frame_id
            last_frame_at = now

            progress = self._process(self.session_id, frame)
            elapsed = time.monotonic() - now
            if progress is None:
                self.request_cancel("The enrollment session was closed.")
                return
            self._frames += 1
            self._processing_seconds += elapsed

            with self._state_lock:
                if self._phase == "cancelled":
                    return
                self._progress = progress
                if progress.last_rejection_reason in _PAUSING_REASONS:
                    self._phase = "paused"

            if progress.state == "completed":
                self._save()
                return
            if progress.state != "collecting":
                self._fail(progress.last_rejection_details or "Enrollment did not complete.")
                return
            # Paced so the controller's attempt budget lasts its whole timeout.
            self._cancel.wait(max(_IDLE_WAIT_SECONDS, self._attempt_interval - elapsed))

    def _save(self) -> None:
        with self._state_lock:
            if self._phase == "cancelled":
                return
            self._phase = "saving"

        for attempt in range(1, COMMIT_ATTEMPTS + 1):
            try:
                result = self._commit()
            except Exception as exc:
                # Retry only while nothing has been consumed or written.
                if attempt < COMMIT_ATTEMPTS and self._has_session(self.session_id):
                    time.sleep(COMMIT_RETRY_SECONDS)
                    continue
                self._fail_commit(exc)
                return
            if result.is_success:
                with self._state_lock:
                    self._phase = "completed"
                    self._samples_enrolled = result.samples_enrolled
            else:
                self._fail(result.error_message or "Enrollment could not be saved.")
            return

    def _fail_commit(self, exc: Exception) -> None:
        details = exc.details if isinstance(exc, ConflictAppError) else {}
        self._fail(
            str(getattr(exc, "message", exc)),
            error_code=details.get("error_code"),
            conflict_display_name=details.get("conflict_display_name"),
        )

    def _fail(
        self,
        message: str,
        *,
        error_code: str | None = None,
        conflict_display_name: str | None = None,
    ) -> None:
        with self._state_lock:
            if self._phase == "cancelled":
                return
            self._phase = "failed"
            self._error = message
            self._error_code = error_code
            self._conflict_display_name = conflict_display_name
            self._progress = replace(self._progress, state="failed", is_complete=False)

    def _close(self) -> None:
        with self._state_lock:
            self._finished = time.monotonic()
            phase = self._phase
            progress = self._progress
        if phase != "completed":
            try:
                self._discard(self.session_id)
            except Exception:
                logger.exception("Could not discard the unfinished enrollment session")
        # Warning level so the summary reaches the robot journal.
        logger.warning(
            "Enrollment capture %s: outcome=%s samples=%d/%d poses=%s attempts=%d "
            "rejections=%s duration=%.1fs mean_frame=%.0fms",
            self.session_id[:8],
            phase,
            progress.samples_collected,
            progress.target_samples,
            progress.direction_counts,
            progress.total_attempts,
            {k: v for k, v in progress.rejection_counts.items() if v},
            self._finished - self._started,
            1000 * self._processing_seconds / self._frames if self._frames else 0.0,
        )
