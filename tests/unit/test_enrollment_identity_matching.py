"""Comprehensive automated unit tests for identity matching and multi-face tracking during biometric enrollment.

Covers all 10 required verification scenarios:
1. A new person with no matching identity -> Enrollment allowed.
2. A face genuinely registered as Tanvir -> Hard identity conflict blocked.
3. Tanvir absent from the People UI (filtered by tenant_id) but present in the database -> Authoritative resolution.
4. Tanvir absent from SQLite but present in a stale gallery cache -> Verified gallery refresh.
5. A renamed identity -> Resolves to current authoritative display name via immutable person_id.
6. A deleted biometric identity -> Biometrics reset clears gallery; no conflict.
7. Two people visible in the same camera frame -> Rejected with MULTIPLE_FACES; no embeddings or duplicate check.
8. The intended person moving while another person remains in the background -> Target track maintained, background ignored or blocked.
9. The intended person temporarily losing tracking -> Target continuity preserved without silent jump to background face.
10. A valid single-person enrollment across front, right, and left stages -> Successfully completed and committed.
"""

from __future__ import annotations

import numpy as np

from dh360_hi.backend.database import DatabaseManager
from dh360_hi.backend.person_service import PersonService
from dh360_hi.backend.repository import SQLitePersonRepository
from dh360_hi.vision.aligner import AlignmentResult, BaseFaceAligner
from dh360_hi.vision.detector import BaseFaceDetector, DetectionResult, FaceDetection, FaceLandmarks
from dh360_hi.vision.embedder import (
    BaseFaceEmbedder,
    EmbeddingResult,
    normalize_l2,
)
from dh360_hi.vision.enrollment import (
    EnrollmentConfig,
    FaceEnrollmentController,
    SampleRejectionReason,
)
from dh360_hi.vision.frame import Frame
from dh360_hi.vision.quality_gate import (
    BaseFaceQualityGate,
    FaceQualityMetrics,
    FaceQualityResult,
    FaceQualityThresholds,
    HeadDirection,
)
from dh360_hi.vision.recognition import FaceRecognizer, GalleryEntry, InMemoryGallery
from dh360_hi.vision.tracker import TrackedFace


def _make_unit_vector(seed: int, dim: int = 128) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal(dim).astype(np.float32)
    return normalize_l2(v)


class DynamicMockDetector(BaseFaceDetector):
    def __init__(self, detections: list[FaceDetection] | None = None) -> None:
        self.detections = detections or []

    def set_detections(self, detections: list[FaceDetection]) -> None:
        self.detections = detections

    def detect(self, frame: Frame | np.ndarray, frame_id: int = 0) -> DetectionResult:
        fid = frame.frame_id if isinstance(frame, Frame) else frame_id
        return DetectionResult(
            detections=list(self.detections),
            frame_id=fid,
            latency_ms=1.0,
            input_size=(640, 480),
        )

    @property
    def input_size(self):
        return (640, 480)

    @property
    def confidence_threshold(self):
        return 0.60


class PermissiveQualityGate(BaseFaceQualityGate):
    def __init__(self) -> None:
        self._thresholds = FaceQualityThresholds()

    def evaluate(self, frame: Frame, face: FaceDetection) -> FaceQualityResult:
        metrics = FaceQualityMetrics(
            confidence=face.confidence,
            face_width=face.bbox[2],
            face_height=face.bbox[3],
            sharpness=100.0,
            roll_angle_deg=0.0,
            yaw_asymmetry=1.0,
            crop_valid=True,
        )
        return FaceQualityResult(
            is_acceptable=True,
            metrics=metrics,
            rejection_reasons=[],
            thresholds=self._thresholds,
        )

    @property
    def thresholds(self) -> FaceQualityThresholds:
        return self._thresholds


class MockAligner(BaseFaceAligner):
    def align(
        self,
        frame: Frame | np.ndarray,
        target: FaceDetection | TrackedFace | tuple[float, float, float, float],
        landmarks: FaceLandmarks | None = None,
    ) -> AlignmentResult:
        crop = np.zeros((112, 112, 3), dtype=np.uint8)
        return AlignmentResult(
            aligned_face=crop,
            transform_matrix=np.eye(2, 3),
            is_success=True,
            method="similarity_5pts",
            output_size=(112, 112),
        )

    @property
    def output_size(self) -> tuple[int, int]:
        return (112, 112)


class DynamicMockEmbedder(BaseFaceEmbedder):
    def __init__(self, vector: np.ndarray) -> None:
        self.vector = vector

    def set_vector(self, vector: np.ndarray) -> None:
        self.vector = vector

    def embed(self, aligned_face: AlignmentResult | np.ndarray) -> EmbeddingResult:
        return EmbeddingResult(
            embedding=self.vector.copy(),
            dimension=128,
            model_name="SFace",
            model_version="2021dec",
            is_normalized=True,
            latency_ms=1.0,
        )

    @property
    def model_name(self) -> str:
        return "SFace"

    @property
    def model_version(self) -> str:
        return "2021dec"

    @property
    def dimension(self) -> int:
        return 128

    @property
    def input_size(self) -> tuple[int, int]:
        return (112, 112)


def _build_test_harness():
    db = DatabaseManager(":memory:", auto_init=True)
    repo = SQLitePersonRepository(db)
    service = PersonService(repo)

    tanvir_vec = _make_unit_vector(101)
    dr_nehal_vec = _make_unit_vector(202)
    impostor_vec = _make_unit_vector(303)

    detector = DynamicMockDetector()
    aligner = MockAligner()
    embedder = DynamicMockEmbedder(dr_nehal_vec)
    quality_gate = PermissiveQualityGate()

    config = EnrollmentConfig(
        target_samples=30,
        minimum_samples=5,
        samples_per_direction=10,
        identity_conflict_threshold=0.65,
        identity_uncertain_threshold=0.55,
        min_sample_interval_seconds=0.0,
    )

    gallery = InMemoryGallery()
    recognizer = FaceRecognizer(gallery=gallery, model_name="SFace", model_version="2021dec")

    controller = FaceEnrollmentController(
        detector=detector,
        aligner=aligner,
        embedder=embedder,
        quality_gate=quality_gate,
        person_service=service,
        config=config,
        gallery=gallery,
        recognizer=recognizer,
    )

    return {
        "db": db,
        "repo": repo,
        "service": service,
        "detector": detector,
        "embedder": embedder,
        "gallery": gallery,
        "recognizer": recognizer,
        "controller": controller,
        "tanvir_vec": tanvir_vec,
        "dr_nehal_vec": dr_nehal_vec,
        "impostor_vec": impostor_vec,
    }


def _dummy_frame(fid: int = 1) -> Frame:
    return Frame(image=np.zeros((480, 640, 3), dtype=np.uint8), frame_id=fid, timestamp=float(fid))


def _front_landmarks(cx: float = 200.0, cy: float = 200.0) -> FaceLandmarks:
    return FaceLandmarks(
        right_eye=(cx - 20.0, cy - 20.0),
        left_eye=(cx + 20.0, cy - 20.0),
        nose_tip=(cx, cy),
        right_mouth_corner=(cx - 15.0, cy + 25.0),
        left_mouth_corner=(cx + 15.0, cy + 25.0),
    )


def test_scenario_1_new_person_no_matching_identity():
    """1. A new person with no matching identity -> Enrollment allowed and collects samples."""
    h = _build_test_harness()
    p = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(p.person_id)

    # Frontal face for Dr. Nehal
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason is None
    assert prog.samples_collected == 1
    assert prog.conflict_person_id is None
    h["controller"].cancel_session()


def test_scenario_2_face_genuinely_registered_as_tanvir():
    """2. A face genuinely registered as Tanvir -> Hard identity conflict blocked."""
    h = _build_test_harness()
    # Register Tanvir in DB and Gallery
    tanvir = h["service"].create_person("Tanvir", tenant_id="tenant-123")
    h["service"].add_person_embeddings(tanvir.person_id, [h["tanvir_vec"]])
    h["gallery"].add_entry(
        GalleryEntry(
            person_id=tanvir.person_id,
            display_name="Tanvir",
            embeddings=[h["tanvir_vec"]],
            model_name="SFace",
            model_version="2021dec",
        )
    )

    # Another person tries to register with Tanvir's face
    impostor = h["service"].create_person("Impostor", tenant_id="tenant-123")
    h["controller"].start_session(impostor.person_id)

    # Embedder returns Tanvir's vector
    h["embedder"].set_vector(h["tanvir_vec"])
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason == SampleRejectionReason.IDENTITY_CONFLICT
    assert prog.conflict_person_id == tanvir.person_id
    assert prog.conflict_display_name == "Tanvir"
    assert "Tanvir" in (prog.last_rejection_details or "")
    assert prog.samples_collected == 0
    h["controller"].cancel_session()


def test_scenario_3_tanvir_absent_from_people_ui_but_present_in_db():
    """3. Tanvir absent from the People UI (NULL tenant_id) but present in DB -> Correctly matched."""
    h = _build_test_harness()
    # Tanvir created with tenant_id=None (legacy or unassigned)
    tanvir = h["service"].create_person("Tanvir", tenant_id=None)
    h["service"].add_person_embeddings(tanvir.person_id, [h["tanvir_vec"]])
    h["gallery"].add_entry(
        GalleryEntry(
            person_id=tanvir.person_id,
            display_name="Tanvir",
            embeddings=[h["tanvir_vec"]],
            model_name="SFace",
            model_version="2021dec",
        )
    )

    # Admin's People UI query strictly excludes Tanvir
    ui_people = h["service"].list_people(tenant_id="tenant-admin-a")
    assert not any(p.display_name == "Tanvir" for p in ui_people)

    # But enrollment duplicate check still identifies Tanvir authoritatively
    dr_nehal = h["service"].create_person("Dr. Nehal", tenant_id="tenant-admin-a")
    h["controller"].start_session(dr_nehal.person_id)
    h["embedder"].set_vector(h["tanvir_vec"])
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason == SampleRejectionReason.IDENTITY_CONFLICT
    assert prog.conflict_display_name == "Tanvir"
    assert prog.conflict_person_id == tanvir.person_id
    h["controller"].cancel_session()


def test_scenario_4_tanvir_absent_from_sqlite_purged_gallery():
    """4. Tanvir absent from SQLite (deleted) but present in stale gallery cache -> Gallery reload clears conflict."""
    h = _build_test_harness()
    tanvir = h["service"].create_person("Tanvir", tenant_id="tenant-123")
    h["service"].add_person_embeddings(tanvir.person_id, [h["tanvir_vec"]])
    h["gallery"].add_entry(
        GalleryEntry(
            person_id=tanvir.person_id,
            display_name="Tanvir",
            embeddings=[h["tanvir_vec"]],
            model_name="SFace",
            model_version="2021dec",
        )
    )

    # Delete Tanvir from database
    h["service"].delete_person(tanvir.person_id)
    assert h["service"].get_person(tanvir.person_id) is None

    # Reload gallery from repository
    fresh_gallery = h["service"].load_recognition_gallery()
    h["recognizer"].replace_gallery(fresh_gallery)

    # Now enrolling with that vector does NOT collide with Tanvir because Tanvir was deleted
    dr_nehal = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(dr_nehal.person_id)
    h["embedder"].set_vector(h["tanvir_vec"])
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason != SampleRejectionReason.IDENTITY_CONFLICT
    assert prog.conflict_person_id is None
    h["controller"].cancel_session()


def test_scenario_5_renamed_identity_resolves_authoritative_display_name():
    """5. A renamed identity -> Resolves to current authoritative display name via immutable person_id."""
    h = _build_test_harness()
    p = h["service"].create_person("Old Name", tenant_id="tenant-123")
    h["service"].add_person_embeddings(p.person_id, [h["tanvir_vec"]])
    # Gallery was loaded with "Old Name"
    h["gallery"].add_entry(
        GalleryEntry(
            person_id=p.person_id,
            display_name="Old Name",
            embeddings=[h["tanvir_vec"]],
            model_name="SFace",
            model_version="2021dec",
        )
    )

    # Person was renamed to "Tanvir (Updated)" in database
    h["service"].update_person(p.person_id, display_name="Tanvir (Updated)")

    # Enrolling someone matching this face resolves current name from DB via immutable person_id
    candidate = h["service"].create_person("Candidate", tenant_id="tenant-123")
    h["controller"].start_session(candidate.person_id)
    h["embedder"].set_vector(h["tanvir_vec"])
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason == SampleRejectionReason.IDENTITY_CONFLICT
    assert prog.conflict_person_id == p.person_id
    assert prog.conflict_display_name == "Tanvir (Updated)"
    assert "Tanvir (Updated)" in (prog.last_rejection_details or "")
    h["controller"].cancel_session()


def test_scenario_6_deleted_biometric_identity():
    """6. A deleted biometric identity -> Biometrics reset clears embeddings, removing collision."""
    h = _build_test_harness()
    p = h["service"].create_person("Alice", tenant_id="tenant-123")
    h["service"].add_person_embeddings(p.person_id, [h["tanvir_vec"]])

    # Reset biometrics for Alice
    h["service"].delete_person_embeddings(p.person_id)
    fresh_gallery = h["service"].load_recognition_gallery()
    h["recognizer"].replace_gallery(fresh_gallery)

    # Collision no longer occurs
    candidate = h["service"].create_person("Bob", tenant_id="tenant-123")
    h["controller"].start_session(candidate.person_id)
    h["embedder"].set_vector(h["tanvir_vec"])
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 120.0, 120.0),
                confidence=0.92,
                landmarks=_front_landmarks(210.0, 210.0),
            )
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason != SampleRejectionReason.IDENTITY_CONFLICT
    h["controller"].cancel_session()


def test_scenario_7_two_people_in_same_frame():
    """7. Two people visible in the same camera frame -> Rejected with MULTIPLE_FACES; no embeddings extracted."""
    h = _build_test_harness()
    p = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(p.person_id)

    # Frame contains intended person in foreground (large) and second person in background (smaller)
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 140.0, 140.0),
                confidence=0.92,
                landmarks=_front_landmarks(220.0, 220.0),
            ),
            FaceDetection(
                bbox=(400.0, 100.0, 50.0, 50.0),
                confidence=0.88,
                landmarks=_front_landmarks(425.0, 125.0),
            ),
        ]
    )

    prog = h["controller"].process_frame(_dummy_frame(1))
    assert prog.last_rejection_reason == SampleRejectionReason.MULTIPLE_FACES
    assert prog.samples_collected == 0
    assert "distinct faces detected" in (prog.last_rejection_details or "")
    # Bounding box points to the intended primary person
    assert prog.face_bbox == (150.0, 150.0, 140.0, 140.0)
    h["controller"].cancel_session()


def test_scenario_8_intended_person_moving_while_background_person_present():
    """8. The intended person moving while another person remains in background -> Target lock preserved, rejects multi-face."""
    h = _build_test_harness()
    p = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(p.person_id)

    # Frame 1: Only Dr. Nehal alone -> Locks target
    h["embedder"].set_vector(_make_unit_vector(501))
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 140.0, 140.0),
                confidence=0.92,
                landmarks=_front_landmarks(220.0, 220.0),
            )
        ]
    )
    prog1 = h["controller"].process_frame(_dummy_frame(1))
    assert prog1.samples_collected == 1
    assert prog1.last_rejection_reason is None

    # Frame 2: Background person steps in while Dr. Nehal shifts slightly
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(155.0, 152.0, 138.0, 138.0),
                confidence=0.91,
                landmarks=_front_landmarks(224.0, 221.0),
            ),
            FaceDetection(
                bbox=(400.0, 100.0, 55.0, 55.0),
                confidence=0.89,
                landmarks=_front_landmarks(427.0, 127.0),
            ),
        ]
    )
    prog2 = h["controller"].process_frame(_dummy_frame(2))
    # Must reject due to multiple faces, NOT switch to the background person!
    assert prog2.last_rejection_reason == SampleRejectionReason.MULTIPLE_FACES
    assert prog2.samples_collected == 1
    # Bbox stays locked on Dr. Nehal
    assert prog2.face_bbox == (155.0, 152.0, 138.0, 138.0)

    # Frame 3: Background person steps out -> Collection resumes for Dr. Nehal
    h["embedder"].set_vector(_make_unit_vector(502))
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(156.0, 154.0, 138.0, 138.0),
                confidence=0.92,
                landmarks=_front_landmarks(225.0, 223.0),
            )
        ]
    )
    prog3 = h["controller"].process_frame(_dummy_frame(3))
    assert prog3.last_rejection_reason is None
    assert prog3.samples_collected == 2
    h["controller"].cancel_session()


def test_scenario_9_intended_person_temporarily_losing_tracking():
    """9. The intended person temporarily losing tracking -> Continuity preserved without silent jump to background face."""
    h = _build_test_harness()
    p = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(p.person_id)

    # Frame 1: Locks Dr. Nehal
    h["embedder"].set_vector(_make_unit_vector(601))
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(150.0, 150.0, 140.0, 140.0),
                confidence=0.92,
                landmarks=_front_landmarks(220.0, 220.0),
            )
        ]
    )
    prog1 = h["controller"].process_frame(_dummy_frame(1))
    assert prog1.samples_collected == 1

    # Frame 2: Dr. Nehal blinks/turns away momentarily, only a background face on the far right is detected
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(500.0, 300.0, 60.0, 60.0),
                confidence=0.75,
                landmarks=_front_landmarks(530.0, 330.0),
            )
        ]
    )
    prog2 = h["controller"].process_frame(_dummy_frame(2))
    # Must NOT jump to the background face! Reports NO_FACE for target
    assert prog2.last_rejection_reason == SampleRejectionReason.NO_FACE
    assert prog2.samples_collected == 1

    # Frame 3: Dr. Nehal returns
    h["embedder"].set_vector(_make_unit_vector(602))
    h["detector"].set_detections(
        [
            FaceDetection(
                bbox=(152.0, 149.0, 140.0, 140.0),
                confidence=0.92,
                landmarks=_front_landmarks(222.0, 219.0),
            )
        ]
    )
    prog3 = h["controller"].process_frame(_dummy_frame(3))
    assert prog3.last_rejection_reason is None
    assert prog3.samples_collected == 2
    h["controller"].cancel_session()


def test_scenario_10_valid_single_person_enrollment_across_stages():
    """10. A valid single-person enrollment across front, right, and left stages -> Completed successfully."""
    h = _build_test_harness()
    p = h["service"].create_person("Dr. Nehal", tenant_id="tenant-123")
    h["controller"].start_session(p.person_id)

    # Stage 1: Frontal (10 samples)
    front_lm = FaceLandmarks(
        right_eye=(180.0, 180.0),
        left_eye=(220.0, 180.0),
        nose_tip=(200.0, 200.0),
        right_mouth_corner=(185.0, 225.0),
        left_mouth_corner=(215.0, 225.0),
    )
    for f in range(1, 11):
        vec = _make_unit_vector(1000 + f)
        h["embedder"].set_vector(vec)
        h["detector"].set_detections(
            [FaceDetection(bbox=(150.0, 150.0, 120.0, 120.0), confidence=0.92, landmarks=front_lm)]
        )
        prog = h["controller"].process_frame(_dummy_frame(f))
        assert prog.samples_collected == f

    assert prog.current_direction == HeadDirection.RIGHT.value

    # Stage 2: Turn Right (yaw offset > 0.12)
    right_lm = FaceLandmarks(
        right_eye=(185.0, 180.0),
        left_eye=(215.0, 180.0),
        nose_tip=(188.0, 200.0),  # Nose shifted right toward right_eye
        right_mouth_corner=(188.0, 225.0),
        left_mouth_corner=(210.0, 225.0),
    )
    for f in range(11, 21):
        vec = _make_unit_vector(2000 + f)
        h["embedder"].set_vector(vec)
        h["detector"].set_detections(
            [FaceDetection(bbox=(150.0, 150.0, 120.0, 120.0), confidence=0.85, landmarks=right_lm)]
        )
        prog = h["controller"].process_frame(_dummy_frame(f))
        assert prog.samples_collected == f

    assert prog.current_direction == HeadDirection.LEFT.value

    # Stage 3: Turn Left (yaw offset < -0.12)
    left_lm = FaceLandmarks(
        right_eye=(185.0, 180.0),
        left_eye=(215.0, 180.0),
        nose_tip=(212.0, 200.0),  # Nose shifted left toward left_eye
        right_mouth_corner=(190.0, 225.0),
        left_mouth_corner=(212.0, 225.0),
    )
    for f in range(21, 31):
        vec = _make_unit_vector(3000 + f)
        h["embedder"].set_vector(vec)
        h["detector"].set_detections(
            [FaceDetection(bbox=(150.0, 150.0, 120.0, 120.0), confidence=0.85, landmarks=left_lm)]
        )
        prog = h["controller"].process_frame(_dummy_frame(f))
        assert prog.samples_collected == f

    assert prog.is_complete is True
    res = h["controller"].commit_session()
    assert res.is_success is True
    assert res.samples_enrolled == 30
