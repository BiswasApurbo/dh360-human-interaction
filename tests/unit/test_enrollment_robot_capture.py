"""Robot-side enrollment capture: the loop, its outcomes and its HTTP surface.

Runs the real enrollment controller, perception runtime and an in-memory database.
Only the camera and the face models are synthetic.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_enrollment_duplicate_protection import (
    MockAligner,
    MockDetector,
    MockEmbedder,
    MockQualityGate,
)

from dh360_hi.api import preview_flow, preview_stream
from dh360_hi.api.app import create_app
from dh360_hi.api.preview_flow import START_TIER, STARTING_FRAMES_IN_FLIGHT, TIERS
from dh360_hi.api.routers import enrollment as enrollment_router
from dh360_hi.application.config import HumanInteractionConfig
from dh360_hi.application.factory import create_interaction_service
from dh360_hi.application.service import HumanInteractionService
from dh360_hi.backend.models import ConsentStatus, PersonStatus
from dh360_hi.contracts.errors import ConflictAppError
from dh360_hi.vision.detector import DetectionResult, FaceDetection, FaceLandmarks
from dh360_hi.vision.embedder import EmbeddingResult, normalize_l2
from dh360_hi.vision.enrollment import EnrollmentConfig
from dh360_hi.vision.frame import Frame, SyntheticFrameSource

# Nose position between eyes at x=120 and x=160 for each requested head pose.
_NOSE_X = {"front": 140.0, "right": 130.0, "left": 150.0}


def _vector(seed: int) -> np.ndarray:
    return normalize_l2(np.random.default_rng(seed).standard_normal(128).astype(np.float32))


class PosedDetector(MockDetector):
    """Presents whichever head pose the active session asks for."""

    def __init__(self) -> None:
        super().__init__()
        self.pose: Callable[[], str] = lambda: "front"
        self.face_visible = True

    def detect(self, frame: Frame | np.ndarray, frame_id: int = 0) -> DetectionResult:
        faces = []
        if self.face_visible:
            landmarks = FaceLandmarks(
                right_eye=(120.0, 130.0),
                left_eye=(160.0, 130.0),
                nose_tip=(_NOSE_X[self.pose()], 150.0),
                right_mouth_corner=(125.0, 175.0),
                left_mouth_corner=(155.0, 175.0),
            )
            faces = [FaceDetection(bbox=self._bbox, confidence=0.95, landmarks=landmarks)]
        return DetectionResult(
            detections=faces, frame_id=frame_id, latency_ms=1.0, input_size=(640, 480)
        )


class DistinctEmbedder(MockEmbedder):
    """A different embedding per call, unless a test pins one face."""

    def __init__(self) -> None:
        super().__init__(_vector(1))
        self.pinned: np.ndarray | None = None
        self._seed = 1000

    def embed(self, alignment: Any) -> EmbeddingResult:
        self._seed += 1
        self.set_vector(self.pinned if self.pinned is not None else _vector(self._seed))
        return super().embed(alignment)


class Rig:
    def __init__(self) -> None:
        self.detector = PosedDetector()
        self.embedder = DistinctEmbedder()
        self.service: HumanInteractionService = create_interaction_service(
            config=HumanInteractionConfig(
                enrollment=EnrollmentConfig(min_sample_interval_seconds=0.0, max_attempts=100_000)
            ),
            frame_source=SyntheticFrameSource(num_frames=10_000_000),
            detector=self.detector,
            embedder=self.embedder,
            quality_gate=MockQualityGate(),
            aligner=MockAligner(),
        )
        self.detector.pose = self._requested_pose
        self.service.start()

    def _requested_pose(self) -> str:
        progress = self.service.get_enrollment_progress()
        return (progress.current_direction if progress else None) or "front"

    def person(self, name: str) -> str:
        return self.service._person_service.create_person(
            display_name=name,
            status=PersonStatus.ACTIVE,
            consent_status=ConsentStatus.GRANTED,
        ).person_id

    def saved(self, person_id: str) -> int:
        return len(self.service._person_service.get_person_embedding_vectors(person_id))

    def wait(self, person_id: str, phase: str, timeout: float = 15.0) -> tuple[Any, dict]:
        deadline = time.monotonic() + timeout
        while True:
            progress, capture = self.service.get_enrollment_capture(person_id)
            if capture["phase"] == phase:
                run = self.service._capture_run
                if phase not in ("capturing", "paused", "saving"):
                    run.join(5.0)
                return progress, capture
            assert time.monotonic() < deadline, (phase, capture, progress)
            time.sleep(0.02)

    def wait_samples(self, person_id: str, count: int) -> None:
        deadline = time.monotonic() + 10.0
        while self.service.get_enrollment_capture(person_id)[0].samples_collected < count:
            assert time.monotonic() < deadline
            time.sleep(0.01)

    def assert_recognition_running(self) -> None:
        assert self.service.runtime.is_running
        before = self.service.runtime.latest_frame.frame_id
        deadline = time.monotonic() + 5.0
        while self.service.runtime.latest_frame.frame_id == before:
            assert time.monotonic() < deadline
            time.sleep(0.02)


@pytest.fixture
def rig() -> Iterator[Rig]:
    instance = Rig()
    yield instance
    instance.service.stop()


def test_captures_thirty_samples_in_three_poses_and_commits_itself(rig: Rig) -> None:
    person_id = rig.person("New Person")
    rig.service.start_enrollment_capture(person_id, "replace")

    progress, capture = rig.wait(person_id, "completed")

    assert progress.direction_counts == {"front": 10, "right": 10, "left": 10}
    assert progress.samples_collected == 30
    assert capture["samples_enrolled"] == 30
    assert rig.saved(person_id) == 30
    assert rig.service.get_enrollment_progress() is None
    entries = rig.service._recognizer.gallery.list_entries()
    assert person_id in {entry.person_id for entry in entries}
    rig.assert_recognition_running()


def test_add_samples_appends_and_replace_overwrites(rig: Rig) -> None:
    person_id = rig.person("Returning Person")
    for mode, expected in (("replace", 30), ("add_samples", 60), ("replace", 30)):
        rig.service.start_enrollment_capture(person_id, mode)
        rig.wait(person_id, "completed")
        assert rig.saved(person_id) == expected, mode


def test_rejected_frames_are_reported_and_capture_recovers(rig: Rig) -> None:
    person_id = rig.person("Patient Person")
    rig.detector.face_visible = False
    rig.service.start_enrollment_capture(person_id, "replace")
    deadline = time.monotonic() + 5.0
    while True:
        progress, _ = rig.service.get_enrollment_capture(person_id)
        if progress.last_rejection_reason == "no_face":
            break
        assert time.monotonic() < deadline
        time.sleep(0.02)

    rig.detector.face_visible = True
    rig.detector.pose = lambda: "front"  # never turns, so the right stage rejects
    deadline = time.monotonic() + 5.0
    while True:
        progress, _ = rig.service.get_enrollment_capture(person_id)
        if progress.rejection_counts.get("direction_quota_full"):
            break
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert rig.saved(person_id) == 0

    rig.detector.pose = rig._requested_pose
    progress, _ = rig.wait(person_id, "completed")
    assert progress.rejection_counts["no_face"] > 0
    assert rig.saved(person_id) == 30


def test_another_persons_face_pauses_and_is_never_saved(rig: Rig) -> None:
    existing = rig.person("Registered Person")
    rig.service._person_service.add_person_embeddings(existing, [_vector(7)])
    rig.service.reload_gallery()
    person_id = rig.person("Impostor")
    rig.embedder.pinned = _vector(7)

    rig.service.start_enrollment_capture(person_id, "replace")
    progress, _ = rig.wait(person_id, "paused")
    assert progress.last_rejection_reason == "identity_conflict"

    # A confirmed conflict stays blocked even after the operator resumes.
    rig.service.resume_enrollment()
    progress, _ = rig.wait(person_id, "paused")
    assert progress.samples_collected == 0

    rig.service.cancel_enrollment()
    rig.wait(person_id, "cancelled")
    assert rig.saved(person_id) == 0
    assert rig.saved(existing) == 1


def test_cancel_discards_everything_and_a_new_start_works(rig: Rig) -> None:
    person_id = rig.person("Changed Mind")
    rig.service.start_enrollment_capture(person_id, "replace")
    rig.wait_samples(person_id, 3)

    assert rig.service.cancel_enrollment()
    rig.wait(person_id, "cancelled")
    assert rig.saved(person_id) == 0
    assert rig.service.get_enrollment_progress() is None

    rig.service.start_enrollment_capture(person_id, "replace")
    rig.wait(person_id, "completed")
    assert rig.saved(person_id) == 30


def test_pause_holds_samples_and_resume_finishes(rig: Rig) -> None:
    person_id = rig.person("Paused Person")
    rig.service.start_enrollment_capture(person_id, "replace")
    rig.wait_samples(person_id, 2)
    rig.service.pause_enrollment_capture()
    time.sleep(0.2)
    held = rig.service.get_enrollment_capture(person_id)[0].samples_collected
    time.sleep(0.3)
    assert rig.service.get_enrollment_capture(person_id)[0].samples_collected == held

    rig.service.resume_enrollment()
    rig.wait(person_id, "completed")
    assert rig.saved(person_id) == 30


def test_lost_dashboard_cancels_without_saving(rig: Rig) -> None:
    person_id = rig.person("Disconnected")
    rig.detector.face_visible = False
    rig.service.start_enrollment_capture(person_id, "replace")
    run = rig.service._capture_run
    run._lease_seconds = 0.2

    run.join(5.0)  # nobody reads progress

    assert run.phase == "cancelled"
    assert "connection" in run.status()["error"]
    assert rig.saved(person_id) == 0
    assert rig.service.get_enrollment_progress() is None
    rig.assert_recognition_running()


def test_stalled_camera_fails_without_saving(rig: Rig) -> None:
    person_id = rig.person("No Camera")
    rig.service.runtime.pause()
    rig.detector.face_visible = False
    rig.service.start_enrollment_capture(person_id, "replace")
    rig.service._capture_run._stall_seconds = 0.2

    _, capture = rig.wait(person_id, "failed")

    assert "camera" in capture["error"]
    assert rig.saved(person_id) == 0
    rig.service.runtime.resume()


def test_duplicate_submissions_and_manual_stepping_are_refused(rig: Rig) -> None:
    person_id = rig.person("First")
    other = rig.person("Second")
    rig.detector.face_visible = False
    first = rig.service.start_enrollment_capture(person_id, "replace")
    again = rig.service.start_enrollment_capture(person_id, "replace")

    assert again.session_id == first.session_id
    with pytest.raises(ConflictAppError):
        rig.service.start_enrollment_capture(other, "replace")
    with pytest.raises(ConflictAppError):
        rig.service.step_enrollment()
    with pytest.raises(ConflictAppError):
        rig.service.commit_enrollment()
    assert rig.service.get_enrollment_progress().session_id == first.session_id


def test_stopping_the_service_cancels_an_unfinished_capture(rig: Rig) -> None:
    person_id = rig.person("Interrupted")
    rig.detector.face_visible = False
    rig.service.start_enrollment_capture(person_id, "replace")
    run = rig.service._capture_run

    rig.service.stop()

    assert run.phase == "cancelled"


@pytest.mark.parametrize("scopes", ["enrollment:manage,persons:read", "enrollment:manage"])
def test_dashboard_starts_once_then_only_reads_progress(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, scopes: str
) -> None:
    token = secrets.token_urlsafe(32)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_TOKEN", token)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", scopes)
    monkeypatch.delenv("DH360_HI_CONFIG_FILE", raising=False)
    monkeypatch.delenv("DH360_HI_CONFIG_PATH", raising=False)
    existing = rig.person("Registered Person")
    rig.service._person_service.add_person_embeddings(existing, [_vector(7)])
    rig.service.reload_gallery()
    person_id = rig.person("Dashboard Person")
    url = f"/persons/{person_id}/enrollment/sessions"
    headers = {"Authorization": f"Bearer {token}"}
    rig.embedder.pinned = _vector(7)

    client = TestClient(create_app(service=rig.service))
    started = client.post(url, json={"mode": "replace", "auto_capture": True}, headers=headers)
    assert started.status_code == 201, started.text
    rig.wait(person_id, "paused")
    body = client.get(url, headers=headers).json()
    assert body["capture"]["phase"] == "paused"
    assert body["error_code"] == "DUPLICATE_FACE"
    expected_name = "Registered Person" if "persons:read" in scopes else None
    assert body["conflict_display_name"] == expected_name
    assert "embedding" not in str(body).lower()

    rig.embedder.pinned = None
    assert client.post(f"{url}/resume", headers=headers).status_code == 200
    rig.wait(person_id, "completed")
    body = client.get(url, headers=headers).json()
    assert body["capture"] == body["capture"] | {"phase": "completed", "samples_enrolled": 30}
    assert body["samples_collected"] == 30
    assert client.post(f"{url}/pause", headers=headers).status_code == 404


def _preview_client(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict]:
    token = secrets.token_urlsafe(32)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_TOKEN", token)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", "enrollment:manage")
    monkeypatch.delenv("DH360_HI_CONFIG_FILE", raising=False)
    monkeypatch.delenv("DH360_HI_CONFIG_PATH", raising=False)
    return TestClient(create_app(service=rig.service)), {"Authorization": f"Bearer {token}"}


def test_preview_is_small_rate_limited_and_ends_with_its_session(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(enrollment_router, "PREVIEW_STREAM_IDLE_SECONDS", 0.3)
    client, headers = _preview_client(rig, monkeypatch)
    person_id = rig.person("Previewed")
    rig.detector.face_visible = False
    rig.service.start_enrollment_capture(person_id, "replace")
    threading.Timer(1.0, rig.service.cancel_enrollment).start()

    started = time.monotonic()
    body = client.get(f"/persons/{person_id}/enrollment/sessions/stream", headers=headers).content
    elapsed = time.monotonic() - started

    frames = body.count(b"--frame")
    # Nothing confirms in this test, so only the starting allowance is ever sent.
    assert 3 <= frames <= STARTING_FRAMES_IN_FLIGHT
    assert 1.2 <= elapsed < 5.0
    start = body.index(b"\r\n\r\n") + 4
    length = int(body.split(b"Content-Length: ")[1].split(b"\r\n")[0])
    image = cv2.imdecode(np.frombuffer(body[start : start + length], np.uint8), cv2.IMREAD_COLOR)
    assert image.shape[1] == TIERS[START_TIER].width
    ack = f"/persons/{person_id}/enrollment/sessions/preview-ack"
    confirmed = client.post(f"{ack}?viewer=&seq=1&pv_fps=9.5", headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    assert client.post(f"{ack}?viewer=nobody&seq=1", headers=headers).status_code == 404


def test_a_newer_preview_replaces_older_ones() -> None:
    app = SimpleNamespace(state=SimpleNamespace())
    first = preview_stream.register_viewer(app, "a")
    again = preview_stream.register_viewer(app, "a")
    assert first.replaced and not again.replaced

    other = preview_stream.register_viewer(app, "b")
    third = preview_stream.register_viewer(app, "c")
    assert again.replaced and not other.replaced and not third.replaced
    assert len(app.state.preview_viewers) == preview_stream.PREVIEW_STREAM_MAX_VIEWERS


def test_preview_that_stops_being_read_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preview_stream, "PREVIEW_STREAM_SEND_TIMEOUT_SECONDS", 0.1)

    async def frames() -> Any:
        while True:
            yield b"frame"

    async def stalled_send(message: Any) -> None:
        if message["type"] == "http.response.body":
            await asyncio.sleep(60)

    response = preview_stream.PreviewStreamingResponse(frames())
    asyncio.run(asyncio.wait_for(response.stream_response(stalled_send), 3))


def test_authorization_preview_is_small_rate_limited_and_replaceable(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers = _preview_client(rig, monkeypatch)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", "authorization:manage")
    client = TestClient(create_app(service=rig.service))
    camera = SyntheticFrameSource(width=640, height=480)
    camera.open()
    monkeypatch.setattr(rig.service, "get_latest_camera_frame", camera.read)
    # The same viewer opening again is what ends the stream.
    threading.Timer(1.0, preview_stream.register_viewer, (client.app, "authorization:tab")).start()

    started = time.monotonic()
    body = client.get("/authorization/sessions/stream?viewer=tab", headers=headers).content
    elapsed = time.monotonic() - started

    assert (
        3 <= body.count(b"--frame") <= elapsed * preview_flow.TIERS[preview_flow.START_TIER].fps + 1
    )
    assert elapsed < 5.0
    jpeg = body.split(b"\r\n\r\n", 1)[1].split(b"\r\n--frame")[0]
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert image.shape[:2] == (240, preview_flow.TIERS[preview_flow.START_TIER].width)


def test_authorization_preview_waits_for_the_browser_and_accepts_confirmations(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, headers = _preview_client(rig, monkeypatch)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", "authorization:manage")
    client = TestClient(create_app(service=rig.service))
    camera = SyntheticFrameSource(width=640, height=480)
    camera.open()
    monkeypatch.setattr(rig.service, "get_latest_camera_frame", camera.read)
    ack = "/authorization/sessions/preview-ack"

    assert client.post(f"{ack}?viewer=nobody&seq=1", headers=headers).status_code == 404
    flow = preview_stream.register_viewer(client.app, "authorization:tab")
    sequence = flow.sent()
    assert client.post(f"{ack}?viewer=tab&seq={sequence}", headers=headers).json() == {"ok": True}
    assert not flow.is_silent()
