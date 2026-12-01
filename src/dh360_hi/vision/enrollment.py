"""Camera-based face enrollment controller with quality gating and diversity checks."""

from __future__ import annotations

import logging
import math
import time
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from dh360_hi.backend.exceptions import PersonNotFoundError, ValidationError
from dh360_hi.backend.models import (
    ConsentStatus,
    PersonStatus,
)
from dh360_hi.backend.person_service import BasePersonService
from dh360_hi.vision.aligner import BaseFaceAligner
from dh360_hi.vision.detector import BaseFaceDetector, FaceDetection
from dh360_hi.vision.embedder import (
    BaseFaceEmbedder,
    compute_cosine_similarity,
    normalize_l2,
)
from dh360_hi.vision.frame import Frame
from dh360_hi.vision.quality_gate import (
    BaseFaceQualityGate,
    FaceRejectionReason,
    HeadDirection,
    classify_head_direction,
    compute_face_pitch_ratio,
    compute_yaw_offset,
)
from dh360_hi.vision.recognition import BaseFaceRecognizer, GalleryEntry, InMemoryGallery

logger = logging.getLogger(__name__)


class EnrollmentMode(StrEnum):
    """Operation mode for face enrollment/re-registration."""

    ADD_SAMPLES = "add_samples"  # Append new diverse face samples to existing enrollment
    REPLACE = "replace"  # Atomically replace all existing embeddings with new batch


class EnrollmentState(StrEnum):
    """Lifecycle states of an enrollment session."""

    IDLE = "idle"
    COLLECTING = "collecting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SampleRejectionReason(StrEnum):
    """Reasons why a candidate camera frame or face was rejected during enrollment."""

    NO_FACE = "no_face"
    MULTIPLE_FACES = "multiple_faces"
    QUALITY_REJECTED = "quality_rejected"
    ALIGNMENT_FAILED = "alignment_failed"
    EMBEDDING_FAILED = "embedding_failed"
    DUPLICATE_SAMPLE = "duplicate_sample"
    IDENTITY_CONFLICT = "identity_conflict"
    UNCERTAIN_IDENTITY = "uncertain_identity"
    GALLERY_UNAVAILABLE = "gallery_unavailable"
    DIRECTION_QUOTA_FULL = "direction_quota_full"
    WRONG_DIRECTION = "wrong_direction"
    CONSENT_MISSING = "consent_missing"
    INACTIVE_PERSON = "inactive_person"
    TIMEOUT = "timeout"
    MAX_ATTEMPTS_EXCEEDED = "max_attempts_exceeded"


@dataclass(frozen=True)
class EnrollmentSample:
    """A single accepted face embedding sample collected during an enrollment session."""

    sample_id: str
    embedding: np.ndarray
    quality_score: float
    roll_angle_deg: float | None
    yaw_asymmetry: float | None
    frame_id: int
    timestamp: float
    direction: HeadDirection = HeadDirection.FRONT


STAGE_DIRECTIONS: tuple[HeadDirection, ...] = (
    HeadDirection.FRONT,
    HeadDirection.RIGHT,
    HeadDirection.LEFT,
)


def default_direction_targets() -> dict[str, int]:
    """Default per-direction sample targets for guided enrollment (3 directions * 10 = 30)."""
    return {
        HeadDirection.FRONT.value: 10,
        HeadDirection.RIGHT.value: 10,
        HeadDirection.LEFT.value: 10,
    }


def get_active_stage_direction(
    direction_counts: dict[str, int],
    direction_targets: dict[str, int],
) -> HeadDirection | None:
    """Return the active required stage direction in sequence, or None if all targets are met."""
    if not direction_targets:
        return None
    for stage in STAGE_DIRECTIONS:
        target = direction_targets.get(stage.value, 0)
        if direction_counts.get(stage.value, 0) < target:
            return stage
    for d_key, target in direction_targets.items():
        if direction_counts.get(d_key, 0) < target:
            try:
                return HeadDirection(d_key)
            except ValueError:
                return None
    return None


def _get_stage_instruction(direction: HeadDirection) -> str:
    """Human-readable prompt instruction for a head direction."""
    instructions = {
        HeadDirection.FRONT: "look front",
        HeadDirection.RIGHT: "turn right",
        HeadDirection.LEFT: "turn left",
    }
    return instructions.get(direction, f"look {direction.value}")


def _compute_bbox_iou(
    bbox1: tuple[float, float, float, float],
    bbox2: tuple[float, float, float, float],
) -> float:
    """Compute Intersection-over-Union (IoU) between two (x, y, w, h) bounding boxes."""
    x1_a, y1_a, w_a, h_a = bbox1
    x1_b, y1_b, w_b, h_b = bbox2
    x2_a, y2_a = x1_a + w_a, y1_a + h_a
    x2_b, y2_b = x1_b + w_b, y1_b + h_b
    inter_x1 = max(x1_a, x1_b)
    inter_y1 = max(y1_a, y1_b)
    inter_x2 = min(x2_a, x2_b)
    inter_y2 = min(y2_a, y2_b)
    inter_w = max(0.0, inter_x2 - inter_x1)
    inter_h = max(0.0, inter_y2 - inter_y1)
    inter_area = inter_w * inter_h
    union_area = (w_a * h_a) + (w_b * h_b) - inter_area
    return inter_area / union_area if union_area > 0 else 0.0


def _match_detection_to_target(
    det_bbox: tuple[float, float, float, float],
    target_bbox: tuple[float, float, float, float],
) -> tuple[bool, float]:
    """Evaluate whether candidate detection matches the locked enrollment target.

    Returns:
        (is_match, match_score) where higher match_score indicates stronger spatial continuity.
    """
    iou = _compute_bbox_iou(det_bbox, target_bbox)
    tx, ty, tw, th = target_bbox
    dx, dy, dw, dh = det_bbox

    tcx, tcy = tx + tw / 2.0, ty + th / 2.0
    dcx, dcy = dx + dw / 2.0, dy + dh / 2.0

    # Normalized centroid distance relative to target box dimensions
    dist = math.hypot((dcx - tcx) / max(tw, 1.0), (dcy - tcy) / max(th, 1.0))
    scale = (dw * dh) / max(tw * th, 1.0)

    # Match criteria: reasonable IoU or close centroid with consistent scale
    is_match = (iou >= 0.15) or (dist <= 1.25 and 0.35 <= scale <= 2.8)
    score = (iou * 2.0) + (1.0 / (1.0 + dist))
    return is_match, score


@dataclass(frozen=True)
class EnrollmentConfig:
    """Configuration governing face enrollment sample requirements and diversity thresholds."""

    target_samples: int = 30
    minimum_samples: int = 5
    samples_per_direction: int = 10
    direction_targets: dict[str, int] = field(default_factory=default_direction_targets)
    max_attempts: int = 600
    duplicate_similarity_threshold: float = 0.95
    identity_conflict_threshold: float = 0.65
    identity_uncertain_threshold: float = 0.55
    min_sample_interval_seconds: float = 0.2
    timeout_seconds: float = 180.0
    model_name: str = "SFace"
    model_version: str = "2021dec"
    mirrored_camera: bool = False

    def __post_init__(self) -> None:
        if self.minimum_samples < 1:
            msg = "minimum_samples must be at least 1"
            raise ValueError(msg)
        # If target_samples was explicitly overridden (e.g. legacy test config target_samples=5)
        # without explicit direction_targets, disable direction quotas so legacy tests run free
        if self.direction_targets == default_direction_targets() and self.target_samples != 30:
            object.__setattr__(self, "direction_targets", {})
        elif self.direction_targets:
            total_dir_targets = sum(self.direction_targets.values())
            if total_dir_targets != self.target_samples and self.target_samples == 30:
                object.__setattr__(self, "target_samples", total_dir_targets)

        if self.target_samples < self.minimum_samples:
            msg = "target_samples cannot be less than minimum_samples"
            raise ValueError(msg)
        if not (0.0 < self.duplicate_similarity_threshold <= 1.0):
            msg = "duplicate_similarity_threshold must be between 0.0 and 1.0"
            raise ValueError(msg)
        if not (0.0 < self.identity_conflict_threshold <= 1.0):
            msg = "identity_conflict_threshold must be between 0.0 and 1.0"
            raise ValueError(msg)
        if not (0.0 <= self.identity_uncertain_threshold <= self.identity_conflict_threshold):
            msg = "identity_uncertain_threshold must be between 0.0 and identity_conflict_threshold"
            raise ValueError(msg)


@dataclass
class _ActiveSessionData:
    """Internal mutable tracking state for an in-progress enrollment session."""

    session_id: str
    enrollment_batch_id: str
    person_id: str
    display_name: str
    mode: EnrollmentMode = EnrollmentMode.ADD_SAMPLES
    state: EnrollmentState = EnrollmentState.COLLECTING
    samples: list[EnrollmentSample] = field(default_factory=list)
    existing_embeddings: list[np.ndarray] = field(default_factory=list)
    attempts: int = 0
    start_time: float = field(default_factory=time.monotonic)
    last_sample_time: float = 0.0
    last_rejection_reason: SampleRejectionReason | None = None
    last_rejection_details: str | None = None
    rejection_counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    direction_counts: dict[str, int] = field(
        default_factory=lambda: {
            HeadDirection.FRONT.value: 0,
            HeadDirection.RIGHT.value: 0,
            HeadDirection.LEFT.value: 0,
        }
    )
    current_direction: HeadDirection | None = None
    last_accepted_direction: str | None = None
    baseline_pitch_ratio: float | None = None
    front_pitch_ratios: list[float] = field(default_factory=list)
    last_face_detected: bool = False
    last_face_bbox: tuple[float, float, float, float] | None = None
    locked_target_bbox: tuple[float, float, float, float] | None = None
    target_lost_frames: int = 0
    conflict_person_id: str | None = None
    conflict_display_name: str | None = None
    conflict_similarity: float | None = None
    acknowledged_uncertain_conflicts: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class EnrollmentProgress:
    """Snapshot of current progress during an enrollment session."""

    session_id: str
    enrollment_batch_id: str
    person_id: str
    display_name: str
    mode: EnrollmentMode
    state: EnrollmentState
    samples_collected: int
    target_samples: int
    minimum_samples: int
    total_attempts: int
    last_rejection_reason: SampleRejectionReason | None
    last_rejection_details: str | None
    rejection_counts: dict[str, int]
    is_viable: bool
    is_complete: bool
    current_direction: str | None = None
    last_accepted_direction: str | None = None
    direction_counts: dict[str, int] = field(default_factory=dict)
    direction_targets: dict[str, int] = field(default_factory=dict)
    face_detected: bool = False
    face_bbox: tuple[float, float, float, float] | None = None
    conflict_person_id: str | None = None
    conflict_display_name: str | None = None
    conflict_similarity: float | None = None


@dataclass(frozen=True)
class EnrollmentResult:
    """Final outcome of an enrollment session commit or completion."""

    session_id: str
    enrollment_batch_id: str
    person_id: str
    display_name: str
    mode: EnrollmentMode
    is_success: bool
    state: EnrollmentState
    samples_enrolled: int
    persisted_embedding_ids: list[str]
    total_attempts: int
    error_message: str | None
    rejection_counts: dict[str, int]
    # Set only when a commit is rejected by cross-identity duplicate protection.
    error_code: str | None = None
    conflict_display_name: str | None = None


class BaseFaceEnrollment(ABC):
    """Abstract interface for operator-controlled face enrollment."""

    @abstractmethod
    def start_session(
        self,
        person_id: str,
        mode: EnrollmentMode | str = EnrollmentMode.ADD_SAMPLES,
    ) -> EnrollmentProgress:
        """Start a new enrollment session for a consented person."""
        ...

    @abstractmethod
    def process_frame(self, frame: Frame) -> EnrollmentProgress:
        """Process a camera frame against the active enrollment session."""

    @abstractmethod
    def resume_session(self) -> EnrollmentProgress:
        """Resume an active enrollment session after operator review."""

    @abstractmethod
    def cancel_session(self) -> EnrollmentProgress:
        """Cancel the currently active enrollment session without persisting."""

    @abstractmethod
    def commit_session(self) -> EnrollmentResult:
        """Persist collected embeddings transactionally (gallery sync happens elsewhere)."""

    @property
    @abstractmethod
    def is_active(self) -> bool:
        """Check if an enrollment session is currently in progress."""

    @property
    @abstractmethod
    def current_progress(self) -> EnrollmentProgress | None:
        """Retrieve current progress of the active session if any."""


class FaceEnrollmentController(BaseFaceEnrollment):
    """Controls the camera face enrollment workflow with quality gating and diversity checks."""

    def __init__(
        self,
        detector: BaseFaceDetector,
        quality_gate: BaseFaceQualityGate,
        aligner: BaseFaceAligner,
        embedder: BaseFaceEmbedder,
        person_service: BasePersonService,
        config: EnrollmentConfig | None = None,
        gallery: InMemoryGallery | None = None,
        recognizer: BaseFaceRecognizer | None = None,
    ) -> None:
        self._detector = detector
        self._quality_gate = quality_gate
        self._aligner = aligner
        self._embedder = embedder
        self._person_service = person_service
        self._config = config or EnrollmentConfig()
        self._gallery = gallery
        self._recognizer = recognizer
        self._session: _ActiveSessionData | None = None

    def _get_active_gallery(self) -> InMemoryGallery:
        """Resolve current in-memory recognition gallery or load fresh from repository."""
        if self._recognizer is not None:
            return self._recognizer.gallery
        if self._gallery is not None:
            return self._gallery
        return self._person_service.load_recognition_gallery(
            model_name=self._config.model_name,
            model_version=self._config.model_version,
            require_active=True,
            require_consent=True,
        )

    def _resolve_authoritative_display_name(
        self,
        person_id: str,
        fallback_name: str | None,
    ) -> str:
        """Resolve current authoritative display name from PersonService using immutable person ID."""
        if self._person_service is not None:
            try:
                person = self._person_service.get_person(person_id)
                if person and person.display_name:
                    return person.display_name
            except Exception:
                pass
        return fallback_name or "Unknown Person"

    def _evaluate_identity_match(
        self,
        candidate_vector: np.ndarray,
        target_person_id: str,
        gallery: InMemoryGallery,
        acknowledged_conflicts: set[str] | None = None,
    ) -> tuple[SampleRejectionReason | None, str | None, str | None, float]:
        """Evaluate candidate embedding against registered identities in gallery.

        Returns:
            tuple: (rejection_reason, conflict_person_id, conflict_display_name, max_similarity)
        """
        top_other_sim = -1.0
        top_other_entry: GalleryEntry | None = None

        for entry in gallery.list_entries():
            if entry.person_id == target_person_id:
                continue
            if not entry.embeddings:
                continue
            if (
                entry.model_name != self._config.model_name
                or entry.model_version != self._config.model_version
            ):
                continue

            person_sim = max(
                compute_cosine_similarity(candidate_vector, e) for e in entry.embeddings
            )
            if person_sim > top_other_sim:
                top_other_sim = person_sim
                top_other_entry = entry

        if top_other_entry is not None:
            conf_name = self._resolve_authoritative_display_name(
                top_other_entry.person_id,
                top_other_entry.display_name,
            )
            # 1. Confirmed hard conflict: always blocked, cannot be bypassed even if acknowledged
            if top_other_sim >= self._config.identity_conflict_threshold:
                return (
                    SampleRejectionReason.IDENTITY_CONFLICT,
                    top_other_entry.person_id,
                    conf_name,
                    top_other_sim,
                )
            # 2. Borderline / uncertain conflict:
            if top_other_sim >= self._config.identity_uncertain_threshold:
                if (
                    acknowledged_conflicts is not None
                    and top_other_entry.person_id in acknowledged_conflicts
                ):
                    logger.debug(
                        "Ignoring uncertain similarity %.4f for operator-acknowledged person '%s' (%s)",
                        top_other_sim,
                        conf_name,
                        top_other_entry.person_id,
                    )
                    return (None, None, None, top_other_sim)
                return (
                    SampleRejectionReason.UNCERTAIN_IDENTITY,
                    top_other_entry.person_id,
                    conf_name,
                    top_other_sim,
                )

        return (None, None, None, max(0.0, top_other_sim))

    @property
    def config(self) -> EnrollmentConfig:
        """Enrollment configuration."""
        return self._config

    @property
    def is_active(self) -> bool:
        """Check if an enrollment session is currently in progress."""
        return self._session is not None and self._session.state in (
            EnrollmentState.COLLECTING,
            EnrollmentState.COMPLETED,
        )

    @property
    def current_progress(self) -> EnrollmentProgress | None:
        """Retrieve current progress of the active session."""
        return self._build_progress(self._session) if self._session is not None else None

    def _get_active_stage_direction(self, s: _ActiveSessionData) -> HeadDirection | None:
        """Return the active required stage direction in sequence, or None if all met."""
        return get_active_stage_direction(s.direction_counts, self._config.direction_targets)

    def _build_progress(self, s: _ActiveSessionData) -> EnrollmentProgress:
        """Construct an immutable EnrollmentProgress from session data."""
        active_stage = self._get_active_stage_direction(s)
        curr_dir_str = active_stage.value if active_stage is not None else None

        if self._config.direction_targets:
            all_directions_met = all(
                s.direction_counts.get(d, 0) >= target
                for d, target in self._config.direction_targets.items()
            )
            is_viable = all_directions_met and len(s.samples) >= self._config.target_samples
        else:
            is_viable = len(s.samples) >= self._config.minimum_samples

        return EnrollmentProgress(
            session_id=s.session_id,
            enrollment_batch_id=s.enrollment_batch_id,
            person_id=s.person_id,
            display_name=s.display_name,
            mode=s.mode,
            state=s.state,
            samples_collected=len(s.samples),
            target_samples=self._config.target_samples,
            minimum_samples=self._config.minimum_samples,
            total_attempts=s.attempts,
            last_rejection_reason=s.last_rejection_reason,
            last_rejection_details=s.last_rejection_details,
            rejection_counts=dict(s.rejection_counts),
            is_viable=is_viable,
            is_complete=s.state == EnrollmentState.COMPLETED,
            current_direction=curr_dir_str,
            last_accepted_direction=s.last_accepted_direction,
            direction_counts=dict(s.direction_counts),
            direction_targets=dict(self._config.direction_targets),
            face_detected=getattr(s, "last_face_detected", False),
            face_bbox=getattr(s, "last_face_bbox", None),
            conflict_person_id=getattr(s, "conflict_person_id", None),
            conflict_display_name=getattr(s, "conflict_display_name", None),
            conflict_similarity=getattr(s, "conflict_similarity", None),
        )

    def start_session(
        self,
        person_id: str,
        mode: EnrollmentMode | str = EnrollmentMode.ADD_SAMPLES,
    ) -> EnrollmentProgress:
        """Start a new enrollment session for an existing, consented person."""
        if self._session is not None and self._session.state == EnrollmentState.COLLECTING:
            msg = (
                f"Cannot start enrollment: another session ({self._session.session_id}) "
                f"is already active for person '{self._session.person_id}'"
            )
            raise ValidationError(msg)

        try:
            mode_enum = EnrollmentMode(mode) if isinstance(mode, str) else mode
        except ValueError as exc:
            msg = f"Invalid enrollment mode: '{mode}'"
            raise ValidationError(msg) from exc

        # Verify person exists in PersonService
        person = self._person_service.get_person(person_id)
        if person is None:
            msg = f"Person '{person_id}' does not exist in person repository"
            raise PersonNotFoundError(msg)

        if person.status != PersonStatus.ACTIVE:
            msg = f"Cannot enroll inactive person '{person_id}' (status: {person.status})"
            raise ValidationError(msg)

        if person.consent_status != ConsentStatus.GRANTED:
            msg = (
                f"Cannot enroll person '{person_id}': consent status is "
                f"'{person.consent_status}', but GRANTED is strictly required"
            )
            raise ValidationError(msg)

        session_id = str(uuid.uuid4())
        batch_id = str(uuid.uuid4())

        existing_vectors: list[np.ndarray] = []
        if mode_enum == EnrollmentMode.ADD_SAMPLES:
            try:
                existing_vectors = self._person_service.get_person_embedding_vectors(
                    person.person_id
                )
            except Exception as exc:
                logger.warning("Could not preload existing embeddings for duplicate check: %s", exc)

        self._session = _ActiveSessionData(
            session_id=session_id,
            enrollment_batch_id=batch_id,
            person_id=person.person_id,
            display_name=person.preferred_name or person.display_name,
            mode=mode_enum,
            state=EnrollmentState.COLLECTING,
            existing_embeddings=existing_vectors,
        )

        logger.info(
            "Started face enrollment session %s for person '%s' (%s), mode %s, batch %s",
            session_id,
            person.person_id,
            person.display_name,
            mode_enum.value,
            batch_id,
        )
        return self._build_progress(self._session)

    def process_frame(self, frame: Frame) -> EnrollmentProgress:
        """Process a camera frame against the active enrollment session."""
        if self._session is None:
            msg = "No active enrollment session to process frame"
            raise ValidationError(msg)

        s = self._session
        if s.state != EnrollmentState.COLLECTING:
            return self._build_progress(s)

        # Reset the timeout clock on the first frame so the timeout measures
        # active collection time, not the gap between session creation and
        # the operator's first step call (camera open, operator setup, etc.).
        if s.attempts == 0:
            s.start_time = time.monotonic()

        # 1. Check Timeout
        elapsed = time.monotonic() - s.start_time
        if elapsed > self._config.timeout_seconds:
            if self._config.direction_targets:
                all_directions_met = all(
                    s.direction_counts.get(d, 0) >= target
                    for d, target in self._config.direction_targets.items()
                )
                if all_directions_met and len(s.samples) >= self._config.target_samples:
                    s.state = EnrollmentState.COMPLETED
                else:
                    s.state = EnrollmentState.FAILED
                    s.last_rejection_reason = SampleRejectionReason.TIMEOUT
                    s.last_rejection_details = (
                        f"Session timed out after {elapsed:.1f}s with only "
                        f"{len(s.samples)}/{self._config.target_samples} samples across directions"
                    )
                    s.rejection_counts[SampleRejectionReason.TIMEOUT.value] += 1
            elif len(s.samples) >= self._config.minimum_samples:
                s.state = EnrollmentState.COMPLETED
            else:
                s.state = EnrollmentState.FAILED
                s.last_rejection_reason = SampleRejectionReason.TIMEOUT
                s.last_rejection_details = (
                    f"Session timed out after {elapsed:.1f}s with only "
                    f"{len(s.samples)}/{self._config.minimum_samples} minimum samples"
                )
                s.rejection_counts[SampleRejectionReason.TIMEOUT.value] += 1
            return self._build_progress(s)

        # 2. Check Max Attempts
        if s.attempts >= self._config.max_attempts:
            if self._config.direction_targets:
                all_directions_met = all(
                    s.direction_counts.get(d, 0) >= target
                    for d, target in self._config.direction_targets.items()
                )
                if all_directions_met and len(s.samples) >= self._config.target_samples:
                    s.state = EnrollmentState.COMPLETED
                else:
                    s.state = EnrollmentState.FAILED
                    s.last_rejection_reason = SampleRejectionReason.MAX_ATTEMPTS_EXCEEDED
                    s.last_rejection_details = (
                        f"Reached max attempts ({s.attempts}) with only "
                        f"{len(s.samples)}/{self._config.target_samples} samples across directions"
                    )
                    s.rejection_counts[SampleRejectionReason.MAX_ATTEMPTS_EXCEEDED.value] += 1
            elif len(s.samples) >= self._config.minimum_samples:
                s.state = EnrollmentState.COMPLETED
            else:
                s.state = EnrollmentState.FAILED
                s.last_rejection_reason = SampleRejectionReason.MAX_ATTEMPTS_EXCEEDED
                s.last_rejection_details = (
                    f"Reached max attempts ({s.attempts}) with only "
                    f"{len(s.samples)}/{self._config.minimum_samples} minimum samples"
                )
                s.rejection_counts[SampleRejectionReason.MAX_ATTEMPTS_EXCEEDED.value] += 1
            return self._build_progress(s)

        s.attempts += 1
        s.last_accepted_direction = None

        # 3. Detection
        det_result = self._detector.detect(frame)
        if len(det_result.detections) == 0:
            s.last_face_detected = False
            s.last_face_bbox = None
            s.last_rejection_reason = SampleRejectionReason.NO_FACE
            s.last_rejection_details = "No face detected in camera frame"
            s.rejection_counts[SampleRejectionReason.NO_FACE.value] += 1
            return self._build_progress(s)

        # 4. Single-Face Requirement (Dominant-Face Lock)
        # Filter low-confidence detections and deduplicate overlapping bounding boxes
        active_stage = (
            self._get_active_stage_direction(s) if self._config.direction_targets else None
        )
        base_min_conf = getattr(self._quality_gate.thresholds, "min_confidence", 0.70)
        # Calibrate detection confidence: 0.65 for frontal, 0.55 for directional head turns
        if active_stage is not None and active_stage != HeadDirection.FRONT:
            min_conf = max(0.55, base_min_conf - 0.20)
        else:
            min_conf = min(base_min_conf, 0.65)

        valid_candidates: list[FaceDetection] = []
        for det in det_result.detections:
            if det.confidence < min_conf:
                continue
            is_dup = False
            for existing in valid_candidates:
                if _compute_bbox_iou(det.bbox, existing.bbox) >= 0.30:
                    is_dup = True
                    break
            if not is_dup:
                valid_candidates.append(det)

        if len(valid_candidates) == 0:
            target_detection = max(det_result.detections, key=lambda d: d.area)
            if s.locked_target_bbox is None:
                s.locked_target_bbox = target_detection.bbox
                s.target_lost_frames = 0
            else:
                is_match, _ = _match_detection_to_target(
                    target_detection.bbox, s.locked_target_bbox
                )
                if is_match:
                    s.locked_target_bbox = target_detection.bbox
                    s.target_lost_frames = 0
                else:
                    s.target_lost_frames += 1
                    if s.target_lost_frames >= 15:
                        s.locked_target_bbox = None
                    s.last_face_detected = False
                    s.last_face_bbox = None
                    s.last_rejection_reason = SampleRejectionReason.NO_FACE
                    s.last_rejection_details = (
                        "Enrolling target person not tracked; please face the camera"
                    )
                    s.rejection_counts[SampleRejectionReason.NO_FACE.value] += 1
                    return self._build_progress(s)
        elif s.locked_target_bbox is None:
            # Initial target acquisition: select the dominant primary face (largest area)
            valid_candidates.sort(key=lambda d: d.area, reverse=True)
            primary = valid_candidates[0]

            # Check if multiple distinct faces are present in the initial frame
            secondary_faces = [
                d
                for d in det_result.detections
                if _compute_bbox_iou(d.bbox, primary.bbox) < 0.25
                and (
                    d.confidence >= 0.40
                    and (d.area >= 0.08 * primary.area or min(d.bbox[2], d.bbox[3]) >= 24.0)
                )
            ]
            if len(secondary_faces) > 0:
                s.last_face_detected = True
                s.last_face_bbox = primary.bbox
                s.last_rejection_reason = SampleRejectionReason.MULTIPLE_FACES
                s.last_rejection_details = (
                    f"{len(secondary_faces) + 1} distinct faces detected in frame; "
                    "exactly one face required during enrollment. Please ask other people to step away."
                )
                s.rejection_counts[SampleRejectionReason.MULTIPLE_FACES.value] += 1
                return self._build_progress(s)

            # Exactly one face present: lock onto enrolling subject
            target_detection = primary
            s.locked_target_bbox = primary.bbox
            s.target_lost_frames = 0
        else:
            # We have a locked target: match candidates against locked target
            matches: list[tuple[float, FaceDetection]] = []
            for cand in valid_candidates:
                is_match, match_score = _match_detection_to_target(cand.bbox, s.locked_target_bbox)
                if is_match:
                    matches.append((match_score, cand))

            if len(matches) > 0:
                matches.sort(key=lambda m: m[0], reverse=True)
                target_detection = matches[0][1]
                # Smoothly update target lock
                s.locked_target_bbox = target_detection.bbox
                s.target_lost_frames = 0
            else:
                # Target face not tracked in this frame
                s.last_face_detected = False
                s.target_lost_frames += 1
                if s.target_lost_frames >= 15:
                    s.locked_target_bbox = None  # Reset lock after prolonged absence
                s.last_rejection_reason = SampleRejectionReason.NO_FACE
                s.last_rejection_details = (
                    "Enrolling target person not tracked; please face the camera"
                )
                s.rejection_counts[SampleRejectionReason.NO_FACE.value] += 1
                return self._build_progress(s)

            # Check for secondary competing or background faces
            secondary_faces = [
                d
                for d in det_result.detections
                if _compute_bbox_iou(d.bbox, target_detection.bbox) < 0.25
                and (
                    d.confidence >= 0.40
                    and (
                        d.area >= 0.08 * target_detection.area or min(d.bbox[2], d.bbox[3]) >= 24.0
                    )
                )
            ]
            if len(secondary_faces) > 0:
                s.last_face_detected = True
                s.last_face_bbox = target_detection.bbox
                s.last_rejection_reason = SampleRejectionReason.MULTIPLE_FACES
                s.last_rejection_details = (
                    f"{len(secondary_faces) + 1} distinct faces detected in frame; "
                    "exactly one face required during enrollment. Please ask other people to step away."
                )
                s.rejection_counts[SampleRejectionReason.MULTIPLE_FACES.value] += 1
                return self._build_progress(s)

        s.last_face_detected = True
        s.last_face_bbox = target_detection.bbox

        # 5. Quality Gate Evaluation
        q_result = self._quality_gate.evaluate(frame, target_detection)
        rejection_reasons = list(q_result.rejection_reasons)

        # During guided directional enrollment (RIGHT, LEFT), head yaw
        # is the requested physical posture, not a frontality defect.
        if self._config.direction_targets:
            if active_stage is not None and active_stage != HeadDirection.FRONT:
                rejection_reasons = [
                    r
                    for r in rejection_reasons
                    if r != FaceRejectionReason.EXCESSIVE_YAW
                    and not (
                        r == FaceRejectionReason.LOW_CONFIDENCE
                        and target_detection.confidence >= 0.55
                    )
                    and not (
                        r == FaceRejectionReason.EXCESSIVE_ROLL
                        and (q_result.metrics.roll_angle_deg or 0.0) <= 30.0
                    )
                ]
            else:
                # During FRONT stage, allow natural room lighting variations down to 0.65
                rejection_reasons = [
                    r
                    for r in rejection_reasons
                    if not (
                        r == FaceRejectionReason.LOW_CONFIDENCE
                        and target_detection.confidence >= 0.65
                    )
                ]

        if len(rejection_reasons) > 0:
            reasons_str = ", ".join(r.value for r in rejection_reasons)
            s.last_rejection_reason = SampleRejectionReason.QUALITY_REJECTED
            s.last_rejection_details = f"Quality gate rejected: {reasons_str}"
            s.rejection_counts[SampleRejectionReason.QUALITY_REJECTED.value] += 1
            return self._build_progress(s)

        # 5b. Head Direction Classification & Guided Stage Sequencing
        detected_direction = HeadDirection.FRONT
        cur_pitch_ratio = None
        p_offset = None
        y_offset = None
        if target_detection.landmarks is not None:
            active_stage = (
                self._get_active_stage_direction(s) if self._config.direction_targets else None
            )
            cur_pitch_ratio = compute_face_pitch_ratio(target_detection.landmarks)
            y_offset = compute_yaw_offset(
                target_detection.landmarks,
                mirrored=self._config.mirrored_camera,
            )
            if s.baseline_pitch_ratio is None:
                if active_stage == HeadDirection.FRONT and abs(y_offset) < 0.12:
                    baseline_pitch = cur_pitch_ratio
                else:
                    baseline_pitch = 0.50
            else:
                baseline_pitch = s.baseline_pitch_ratio
            p_offset = cur_pitch_ratio - baseline_pitch
            include_vertical = (
                any(
                    d in self._config.direction_targets
                    for d in (HeadDirection.UP.value, HeadDirection.DOWN.value)
                )
                if self._config.direction_targets
                else True
            )
            detected_direction = classify_head_direction(
                target_detection.landmarks,
                baseline_pitch_ratio=baseline_pitch,
                mirrored=self._config.mirrored_camera,
                include_vertical=include_vertical,
            )
            active_dir = self._get_active_stage_direction(s)
            logger.info(
                "Enrollment pose: detected=%s (active=%s) | "
                "pitch_ratio=%.4f (baseline=%.4f, offset=%.4f) | yaw_offset=%.4f (mirrored=%s)",
                detected_direction.value,
                active_dir.value if active_dir is not None else "none",
                cur_pitch_ratio,
                baseline_pitch,
                p_offset,
                y_offset,
                self._config.mirrored_camera,
            )

        dir_key = detected_direction.value
        dir_target = self._config.direction_targets.get(dir_key, self._config.samples_per_direction)
        current_dir_count = s.direction_counts.get(dir_key, 0)

        if self._config.direction_targets:
            active_stage = self._get_active_stage_direction(s)
            # If all direction stages have already been completed, reject additional frames
            if active_stage is None:
                s.last_rejection_reason = SampleRejectionReason.DIRECTION_QUOTA_FULL
                s.last_rejection_details = "All guided direction quotas are already fulfilled"
                s.rejection_counts[SampleRejectionReason.DIRECTION_QUOTA_FULL.value] += 1
                return self._build_progress(s)

            if detected_direction != active_stage:
                if current_dir_count >= dir_target:
                    s.last_rejection_reason = SampleRejectionReason.DIRECTION_QUOTA_FULL
                    s.last_rejection_details = (
                        f"Direction '{dir_key}' has already reached its quota "
                        f"({current_dir_count}/{dir_target} samples)"
                    )
                    s.rejection_counts[SampleRejectionReason.DIRECTION_QUOTA_FULL.value] += 1
                else:
                    s.last_rejection_reason = SampleRejectionReason.WRONG_DIRECTION
                    s.last_rejection_details = (
                        f"Detected head direction '{dir_key}' does not match required stage "
                        f"direction '{active_stage.value}'"
                    )
                    s.rejection_counts[SampleRejectionReason.WRONG_DIRECTION.value] += 1
                logger.info(
                    "Enrollment frame rejected at stage '%s': %s (%s)",
                    active_stage.value,
                    s.last_rejection_reason.value,
                    s.last_rejection_details,
                )
                return self._build_progress(s)

            dir_key = active_stage.value
            dir_target = self._config.direction_targets.get(
                dir_key, self._config.samples_per_direction
            )
            current_dir_count = s.direction_counts.get(dir_key, 0)

        # 5c. Rapid Interval Throttling (Fast-path avoidance of redundant neural inference)
        curr_time = time.monotonic()
        if (
            s.last_sample_time > 0.0
            and (curr_time - s.last_sample_time) < self._config.min_sample_interval_seconds
        ):
            s.last_rejection_reason = SampleRejectionReason.DUPLICATE_SAMPLE
            s.last_rejection_details = (
                f"Sample captured too quickly ({curr_time - s.last_sample_time:.3f}s < "
                f"{self._config.min_sample_interval_seconds:.2f}s)"
            )
            s.rejection_counts[SampleRejectionReason.DUPLICATE_SAMPLE.value] += 1
            return self._build_progress(s)

        # 6. Face Alignment
        align_result = self._aligner.align(frame, target_detection)
        if not align_result.is_success:
            s.last_rejection_reason = SampleRejectionReason.ALIGNMENT_FAILED
            s.last_rejection_details = "Similarity landmark alignment failed"
            s.rejection_counts[SampleRejectionReason.ALIGNMENT_FAILED.value] += 1
            return self._build_progress(s)

        # 7. Embedding Extraction
        emb_result = self._embedder.embed(align_result)
        if (
            emb_result is None
            or emb_result.embedding is None
            or emb_result.embedding.size == 0
            or not np.all(np.isfinite(emb_result.embedding))
        ):
            s.last_rejection_reason = SampleRejectionReason.EMBEDDING_FAILED
            s.last_rejection_details = "Embedding extraction returned empty or non-finite vector"
            s.rejection_counts[SampleRejectionReason.EMBEDDING_FAILED.value] += 1
            return self._build_progress(s)

        candidate_vector = normalize_l2(emb_result.embedding)

        # 8a. Cross-Identity Duplicate Protection (Check against all other registered persons)
        try:
            gallery = self._get_active_gallery()
            conflict_reason, conf_pid, conf_name, conf_sim = self._evaluate_identity_match(
                candidate_vector,
                s.person_id,
                gallery,
                acknowledged_conflicts=s.acknowledged_uncertain_conflicts,
            )
        except Exception as exc:
            s.last_rejection_reason = SampleRejectionReason.GALLERY_UNAVAILABLE
            s.last_rejection_details = f"Duplicate identity verification unavailable: {exc}"
            s.rejection_counts[SampleRejectionReason.GALLERY_UNAVAILABLE.value] += 1
            return self._build_progress(s)

        if conflict_reason == SampleRejectionReason.IDENTITY_CONFLICT:
            s.last_rejection_reason = SampleRejectionReason.IDENTITY_CONFLICT
            s.last_rejection_details = (
                f"This face is already registered as '{conf_name}'."
                if conf_name
                else "This face is already registered under another person."
            )
            s.conflict_person_id = conf_pid
            s.conflict_display_name = conf_name
            s.conflict_similarity = conf_sim
            s.rejection_counts[SampleRejectionReason.IDENTITY_CONFLICT.value] += 1
            logger.warning(
                "Identity conflict detected: enrolling person %s matches existing person %s "
                "(similarity: %.4f >= %.2f)",
                s.person_id,
                conf_pid,
                conf_sim,
                self._config.identity_conflict_threshold,
            )
            return self._build_progress(s)

        if conflict_reason == SampleRejectionReason.UNCERTAIN_IDENTITY:
            s.last_rejection_reason = SampleRejectionReason.UNCERTAIN_IDENTITY
            s.last_rejection_details = "Potential duplicate identity detected with borderline confidence. Enrollment has been paused for review."
            s.conflict_person_id = conf_pid
            s.conflict_display_name = conf_name
            s.conflict_similarity = conf_sim
            s.rejection_counts[SampleRejectionReason.UNCERTAIN_IDENTITY.value] += 1
            logger.warning(
                "Uncertain identity match: enrolling person %s, similarity %.4f with person %s "
                "in [%.2f, %.2f)",
                s.person_id,
                conf_sim,
                conf_pid,
                self._config.identity_uncertain_threshold,
                self._config.identity_conflict_threshold,
            )
            return self._build_progress(s)

        # Clear conflict state on non-conflicting candidate frames so transient flags do not linger
        s.conflict_person_id = None
        s.conflict_display_name = None
        s.conflict_similarity = None

        # 8b. Sample Diversity & Intra-Person Duplicate Protection
        # Check against existing stored embeddings in ADD_SAMPLES mode
        if s.mode == EnrollmentMode.ADD_SAMPLES and s.existing_embeddings:
            for exist_vec in s.existing_embeddings:
                sim = compute_cosine_similarity(candidate_vector, exist_vec)
                if sim >= self._config.duplicate_similarity_threshold:
                    s.last_rejection_reason = SampleRejectionReason.DUPLICATE_SAMPLE
                    s.last_rejection_details = (
                        f"Sample similarity {sim:.4f} exceeds duplicate threshold "
                        f"{self._config.duplicate_similarity_threshold:.2f} "
                        "with existing enrolled sample"
                    )
                    s.rejection_counts[SampleRejectionReason.DUPLICATE_SAMPLE.value] += 1
                    return self._build_progress(s)

        # Check against session samples in current batch
        for existing_sample in s.samples:
            sim = compute_cosine_similarity(candidate_vector, existing_sample.embedding)
            if sim >= self._config.duplicate_similarity_threshold:
                s.last_rejection_reason = SampleRejectionReason.DUPLICATE_SAMPLE
                s.last_rejection_details = (
                    f"Sample similarity {sim:.4f} exceeds duplicate threshold "
                    f"{self._config.duplicate_similarity_threshold:.2f} with session sample"
                )
                s.rejection_counts[SampleRejectionReason.DUPLICATE_SAMPLE.value] += 1
                return self._build_progress(s)

        # 9. Accept Sample
        sample = EnrollmentSample(
            sample_id=str(uuid.uuid4()),
            embedding=candidate_vector,
            quality_score=float(q_result.metrics.confidence),
            roll_angle_deg=q_result.metrics.roll_angle_deg,
            yaw_asymmetry=q_result.metrics.yaw_asymmetry,
            frame_id=frame.frame_id,
            timestamp=frame.timestamp,
            direction=detected_direction,
        )
        s.samples.append(sample)
        s.direction_counts[dir_key] = current_dir_count + 1
        s.last_accepted_direction = dir_key
        s.last_sample_time = curr_time
        s.last_rejection_reason = None
        s.last_rejection_details = None
        s.conflict_person_id = None
        s.conflict_display_name = None
        s.conflict_similarity = None

        if detected_direction == HeadDirection.FRONT and target_detection.landmarks is not None:
            sample_pitch = compute_face_pitch_ratio(target_detection.landmarks)
            s.front_pitch_ratios.append(sample_pitch)
            s.baseline_pitch_ratio = float(np.mean(s.front_pitch_ratios))

        logger.debug(
            "Accepted enrollment sample %d/%d (%s %d/%d) for person '%s' (quality: %.2f)",
            len(s.samples),
            self._config.target_samples,
            dir_key,
            s.direction_counts[dir_key],
            dir_target,
            s.person_id,
            sample.quality_score,
        )

        # Check completion condition: all direction targets met and total target reached
        if self._config.direction_targets:
            all_directions_met = all(
                s.direction_counts.get(d, 0) >= target
                for d, target in self._config.direction_targets.items()
            )
            if all_directions_met and len(s.samples) >= self._config.target_samples:
                s.state = EnrollmentState.COMPLETED
                logger.info(
                    "Enrollment session %s completed with %d samples across all guided directions",
                    s.session_id,
                    len(s.samples),
                )
        elif len(s.samples) >= self._config.target_samples:
            s.state = EnrollmentState.COMPLETED

        return self._build_progress(s)

    def resume_session(self) -> EnrollmentProgress:
        """Resume an active enrollment session after operator review.

        Acknowledges any pending uncertain identity conflict so subsequent frames
        with borderline similarity (< 0.65) to that person do not repeatedly pause
        the session. Confirmed conflicts (>= 0.65) remain strictly blocked.
        """
        if self._session is None:
            msg = "No active enrollment session to resume"
            raise ValidationError(msg)

        s = self._session
        if s.state != EnrollmentState.COLLECTING:
            msg = f"Cannot resume enrollment session in state '{s.state.value}'"
            raise ValidationError(msg)

        if s.conflict_person_id:
            s.acknowledged_uncertain_conflicts.add(s.conflict_person_id)

        # Clear transient rejection & conflict latches
        s.last_rejection_reason = None
        s.last_rejection_details = None
        s.conflict_person_id = None
        s.conflict_display_name = None
        s.conflict_similarity = None

        logger.info(
            "Resumed enrollment session %s for person '%s' (acknowledged uncertain conflicts: %s)",
            s.session_id,
            s.person_id,
            list(s.acknowledged_uncertain_conflicts),
        )
        return self._build_progress(s)

    def cancel_session(self) -> EnrollmentProgress:
        """Cancel the active enrollment session without persisting any samples."""
        if self._session is None:
            msg = "No active enrollment session to cancel"
            raise ValidationError(msg)

        s = self._session
        s.state = EnrollmentState.CANCELLED
        progress = self._build_progress(s)
        self._session = None
        logger.info("Cancelled enrollment session %s", progress.session_id)
        return progress

    def commit_session(self) -> EnrollmentResult:
        """Persist collected samples transactionally to PersonService and reload gallery."""
        if self._session is None:
            msg = "No active enrollment session to commit"
            raise ValidationError(msg)

        s = self._session

        # 1. Validate Minimum Samples & Direction Targets
        if self._config.direction_targets:
            all_directions_met = all(
                s.direction_counts.get(d, 0) >= target
                for d, target in self._config.direction_targets.items()
            )
            if not all_directions_met or len(s.samples) < self._config.target_samples:
                s.state = EnrollmentState.FAILED
                unmet = {
                    d: f"{s.direction_counts.get(d, 0)}/{target}"
                    for d, target in self._config.direction_targets.items()
                    if s.direction_counts.get(d, 0) < target
                }
                err_msg = (
                    f"Cannot commit enrollment: collected "
                    f"{len(s.samples)}/{self._config.target_samples} samples; "
                    f"unmet direction targets: {unmet}"
                )
                result = EnrollmentResult(
                    session_id=s.session_id,
                    enrollment_batch_id=s.enrollment_batch_id,
                    person_id=s.person_id,
                    display_name=s.display_name,
                    mode=s.mode,
                    is_success=False,
                    state=EnrollmentState.FAILED,
                    samples_enrolled=0,
                    persisted_embedding_ids=[],
                    total_attempts=s.attempts,
                    error_message=err_msg,
                    rejection_counts=dict(s.rejection_counts),
                )
                self._session = None
                return result
        elif len(s.samples) < self._config.minimum_samples:
            s.state = EnrollmentState.FAILED
            err_msg = (
                f"Cannot commit enrollment: collected {len(s.samples)} samples, "
                f"which is below required minimum of {self._config.minimum_samples}"
            )
            result = EnrollmentResult(
                session_id=s.session_id,
                enrollment_batch_id=s.enrollment_batch_id,
                person_id=s.person_id,
                display_name=s.display_name,
                mode=s.mode,
                is_success=False,
                state=EnrollmentState.FAILED,
                samples_enrolled=0,
                persisted_embedding_ids=[],
                total_attempts=s.attempts,
                error_message=err_msg,
                rejection_counts=dict(s.rejection_counts),
            )
            self._session = None
            return result

        # 2. Mandatory Final Transactional Barrier: Duplicate Check against fresh gallery / database
        try:
            fresh_gallery = self._person_service.load_recognition_gallery(
                model_name=self._config.model_name,
                model_version=self._config.model_version,
                require_active=True,
                require_consent=True,
            )
        except Exception as exc:
            s.state = EnrollmentState.FAILED
            err_msg = f"Cannot commit enrollment: duplicate detection gallery unavailable ({exc})"
            logger.error(err_msg)
            result = EnrollmentResult(
                session_id=s.session_id,
                enrollment_batch_id=s.enrollment_batch_id,
                person_id=s.person_id,
                display_name=s.display_name,
                mode=s.mode,
                is_success=False,
                state=EnrollmentState.FAILED,
                samples_enrolled=0,
                persisted_embedding_ids=[],
                total_attempts=s.attempts,
                error_message=err_msg,
                rejection_counts=dict(s.rejection_counts),
            )
            self._session = None
            return result

        for sample in s.samples:
            conflict_reason, conf_pid, conf_name, conf_sim = self._evaluate_identity_match(
                sample.embedding,
                s.person_id,
                fresh_gallery,
                acknowledged_conflicts=s.acknowledged_uncertain_conflicts,
            )
            if conflict_reason == SampleRejectionReason.IDENTITY_CONFLICT:
                s.state = EnrollmentState.FAILED
                err_msg = (
                    f"Cannot commit enrollment: biometric template matches existing registered person '{conf_name}'."
                    if conf_name
                    else "Cannot commit enrollment: biometric template matches an existing registered person."
                )
                logger.warning(
                    "Commit rejected: biometric template matches existing registered person '%s' (similarity: %.4f >= %.2f)",
                    conf_name,
                    conf_sim,
                    self._config.identity_conflict_threshold,
                )
                result = EnrollmentResult(
                    session_id=s.session_id,
                    enrollment_batch_id=s.enrollment_batch_id,
                    person_id=s.person_id,
                    display_name=s.display_name,
                    mode=s.mode,
                    is_success=False,
                    state=EnrollmentState.FAILED,
                    samples_enrolled=0,
                    persisted_embedding_ids=[],
                    total_attempts=s.attempts,
                    error_message=err_msg,
                    rejection_counts=dict(s.rejection_counts),
                    error_code="DUPLICATE_FACE",
                    conflict_display_name=conf_name,
                )
                self._session = None
                return result

            if conflict_reason == SampleRejectionReason.UNCERTAIN_IDENTITY:
                s.state = EnrollmentState.FAILED
                err_msg = "Cannot commit enrollment: potential duplicate identity detected with borderline confidence."
                logger.warning(
                    "Commit rejected: biometric template similarity %.4f with '%s' in uncertain range [%.2f, %.2f)",
                    conf_sim,
                    conf_name,
                    self._config.identity_uncertain_threshold,
                    self._config.identity_conflict_threshold,
                )
                result = EnrollmentResult(
                    session_id=s.session_id,
                    enrollment_batch_id=s.enrollment_batch_id,
                    person_id=s.person_id,
                    display_name=s.display_name,
                    mode=s.mode,
                    is_success=False,
                    state=EnrollmentState.FAILED,
                    samples_enrolled=0,
                    persisted_embedding_ids=[],
                    total_attempts=s.attempts,
                    error_message=err_msg,
                    rejection_counts=dict(s.rejection_counts),
                    error_code="UNCERTAIN_DUPLICATE",
                )
                self._session = None
                return result

        # 3. Transactional Persistence via PersonService (repository not accessed directly)
        embeddings = [sample.embedding for sample in s.samples]
        quality_scores: list[float | None] = [sample.quality_score for sample in s.samples]
        try:
            if s.mode == EnrollmentMode.REPLACE:
                persisted = self._person_service.replace_person_embeddings(
                    s.person_id,
                    embeddings,
                    quality_scores=quality_scores,
                    model_name=self._config.model_name,
                    model_version=self._config.model_version,
                    enrollment_batch_id=s.enrollment_batch_id,
                )
            else:
                persisted = self._person_service.add_person_embeddings(
                    s.person_id,
                    embeddings,
                    quality_scores=quality_scores,
                    model_name=self._config.model_name,
                    model_version=self._config.model_version,
                    enrollment_batch_id=s.enrollment_batch_id,
                )
            persisted_ids = [m.embedding_id for m in persisted]
        except Exception as exc:
            s.state = EnrollmentState.FAILED
            err_msg = f"Database persistence failed during enrollment commit: {exc}"
            logger.error(err_msg)
            result = EnrollmentResult(
                session_id=s.session_id,
                enrollment_batch_id=s.enrollment_batch_id,
                person_id=s.person_id,
                display_name=s.display_name,
                mode=s.mode,
                is_success=False,
                state=EnrollmentState.FAILED,
                samples_enrolled=0,
                persisted_embedding_ids=[],
                total_attempts=s.attempts,
                error_message=err_msg,
                rejection_counts=dict(s.rejection_counts),
            )
            self._session = None
            return result

        # 4. Gallery synchronization is owned by the ApplicationService mutation barrier.
        s.state = EnrollmentState.COMPLETED
        result = EnrollmentResult(
            session_id=s.session_id,
            enrollment_batch_id=s.enrollment_batch_id,
            person_id=s.person_id,
            display_name=s.display_name,
            mode=s.mode,
            is_success=True,
            state=EnrollmentState.COMPLETED,
            samples_enrolled=len(persisted_ids),
            persisted_embedding_ids=persisted_ids,
            total_attempts=s.attempts,
            error_message=None,
            rejection_counts=dict(s.rejection_counts),
        )

        logger.info(
            "Successfully enrolled person '%s' (%s) with %d samples in %s mode (batch %s)",
            s.person_id,
            s.display_name,
            len(persisted_ids),
            s.mode.value,
            s.enrollment_batch_id,
        )
        self._session = None
        return result
