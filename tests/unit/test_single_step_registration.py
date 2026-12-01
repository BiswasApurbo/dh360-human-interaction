"""Single-step registration and full profile editing through the persons API."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_enrollment_identity_matching import (
    DynamicMockDetector,
    DynamicMockEmbedder,
    MockAligner,
    PermissiveQualityGate,
    _dummy_frame,
    _make_unit_vector,
)

from dh360_hi.api.app import create_app
from dh360_hi.application import service as service_module
from dh360_hi.application.factory import create_interaction_service
from dh360_hi.backend.database import DatabaseManager
from dh360_hi.vision.detector import FaceDetection, FaceLandmarks
from dh360_hi.vision.enrollment import EnrollmentConfig, FaceEnrollmentController

TOKEN = "test-operator-token"
SCOPES = (
    "persons:read,persons:create,persons:update,persons:delete,"
    "biometrics:reset,enrollment:manage,consent:manage"
)
ADMIN_A = {"Authorization": f"Bearer {TOKEN}", "X-Tenant-ID": "admin-a", "X-User-ID": "admin-a"}
ADMIN_B = {"Authorization": f"Bearer {TOKEN}", "X-Tenant-ID": "admin-b", "X-User-ID": "admin-b"}

# Nose offsets that the controller reads as front, right and left head directions.
STAGE_NOSE_X = (200.0, 188.0, 212.0)


@pytest.fixture
def setup(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[dict[str, Any]]:
    monkeypatch.setenv("DH360_HI_API__OPERATOR_TOKEN", TOKEN)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", getattr(request, "param", SCOPES))
    service = create_interaction_service(
        db_manager=DatabaseManager(":memory:"), enable_perception=False
    )
    detector = DynamicMockDetector()
    embedder = DynamicMockEmbedder(_make_unit_vector(1))
    service._enrollment_controller = FaceEnrollmentController(
        detector=detector,
        aligner=MockAligner(),
        embedder=embedder,
        quality_gate=PermissiveQualityGate(),
        person_service=service._person_service,
        recognizer=service._recognizer,
        config=EnrollmentConfig(
            target_samples=6,
            minimum_samples=3,
            samples_per_direction=2,
            identity_conflict_threshold=0.65,
            identity_uncertain_threshold=0.55,
            min_sample_interval_seconds=0.0,
        ),
    )
    with TestClient(create_app(service=service)) as client:
        yield {"client": client, "service": service, "detector": detector, "embedder": embedder}


def _register(client: TestClient, name: str, headers: dict[str, str] = ADMIN_A, **extra: Any):
    body = {"display_name": name, "face_registration": True, "consent_confirmed": True, **extra}
    return client.post("/persons", headers=headers, json=body)


def _capture_face(setup: dict[str, Any], person_id: str, seed: int, mode: str = "replace") -> None:
    """Drive a full guided capture of one synthetic face, without committing."""
    service = setup["service"]
    service.start_enrollment(person_id=person_id, mode=mode)
    base = _make_unit_vector(seed)
    frame_id = 0
    for nose_x in STAGE_NOSE_X:
        for _ in range(2):
            frame_id += 1
            noise = _make_unit_vector(seed * 100 + frame_id)
            vector = base + 0.25 * noise
            setup["embedder"].set_vector((vector / ((vector**2).sum() ** 0.5)).astype("float32"))
            landmarks = FaceLandmarks(
                right_eye=(185.0, 180.0),
                left_eye=(215.0, 180.0),
                nose_tip=(nose_x, 200.0),
                right_mouth_corner=(188.0, 225.0),
                left_mouth_corner=(212.0, 225.0),
            )
            setup["detector"].set_detections(
                [
                    FaceDetection(
                        bbox=(150.0, 150.0, 120.0, 120.0), confidence=0.9, landmarks=landmarks
                    )
                ]
            )
            service.process_enrollment_frame(_dummy_frame(frame_id))


def _listed(client: TestClient, headers: dict[str, str] = ADMIN_A) -> list[str]:
    return [p["display_name"] for p in client.get("/persons", headers=headers).json()]


def test_registration_needs_only_a_name_and_appears_after_face_enrollment(setup) -> None:
    client = setup["client"]
    created = _register(client, "Only A Name")
    assert created.status_code == 201
    person = created.json()
    assert person["consent_status"] == "granted"
    assert _listed(client) == []

    _capture_face(setup, person["person_id"], seed=11)
    assert _listed(client) == []
    assert setup["service"].commit_enrollment().is_success

    assert _listed(client) == ["Only A Name"]
    history = client.get(f"/persons/{person['person_id']}/consent-history", headers=ADMIN_A).json()
    assert [entry["new_status"] for entry in history] == ["granted"]
    # A completed person can never be removed through the abandon route.
    refused = client.delete(f"/persons/{person['person_id']}/registration", headers=ADMIN_A)
    assert refused.status_code == 409
    assert _listed(client) == ["Only A Name"]


@pytest.mark.parametrize("name", ["", "   "])
def test_registration_requires_a_name(setup, name: str) -> None:
    assert _register(setup["client"], name).status_code == 422


def test_registration_requires_confirmed_consent(setup) -> None:
    response = _register(setup["client"], "No Consent", consent_confirmed=False)
    assert response.status_code == 422
    assert setup["service"]._person_service.list_people() == []


@pytest.mark.parametrize("setup", ["persons:read,persons:create"], indirect=True)
def test_registration_requires_consent_scope(setup) -> None:
    assert _register(setup["client"], "No Scope").status_code == 403
    assert setup["service"]._person_service.list_people() == []


def test_abandon_removes_unfinished_registration_and_its_capture(setup) -> None:
    client = setup["client"]
    person_id = _register(client, "Gave Up").json()["person_id"]
    _capture_face(setup, person_id, seed=12)

    other_admin = client.delete(f"/persons/{person_id}/registration", headers=ADMIN_B)
    assert other_admin.status_code == 404

    assert client.delete(f"/persons/{person_id}/registration", headers=ADMIN_A).status_code == 204
    assert setup["service"].get_person(person_id) is None
    assert not setup["service"]._enrollment_controller.is_active


def test_abandon_refuses_a_profile_created_without_registration(setup) -> None:
    client = setup["client"]
    person_id = client.post("/persons", headers=ADMIN_A, json={"display_name": "Legacy"}).json()[
        "person_id"
    ]
    assert client.delete(f"/persons/{person_id}/registration", headers=ADMIN_A).status_code == 409
    assert _listed(client) == ["Legacy"]


def test_duplicate_face_is_still_rejected_and_leaves_no_person(setup) -> None:
    client = setup["client"]
    first = _register(client, "Original").json()["person_id"]
    _capture_face(setup, first, seed=13)
    assert setup["service"].commit_enrollment().is_success

    second = _register(client, "Copy").json()["person_id"]
    _capture_face(setup, second, seed=13)
    progress = setup["service"]._enrollment_controller.current_progress
    assert progress.samples_collected == 0
    assert progress.conflict_person_id == first

    assert client.delete(f"/persons/{second}/registration", headers=ADMIN_A).status_code == 204
    assert _listed(client) == ["Original"]


def test_stale_registrations_are_discarded_by_the_next_one(setup, monkeypatch) -> None:
    client = setup["client"]
    stale = _register(client, "Closed Browser").json()["person_id"]
    other_tenant = _register(client, "Other Tenant", headers=ADMIN_B).json()["person_id"]

    _register(client, "Too Soon")
    assert setup["service"].get_person(stale) is not None

    monkeypatch.setattr(service_module, "STALE_REGISTRATION_AGE", service_module.timedelta(0))
    _register(client, "Later")
    assert setup["service"].get_person(stale) is None
    assert setup["service"].get_person(other_tenant) is not None


def test_edit_all_fields_in_one_save_then_clear_optional_ones(setup) -> None:
    client = setup["client"]
    person_id = client.post(
        "/persons",
        headers=ADMIN_A,
        json={"display_name": "Before", "robot_id": "robot-1", "role": "Old role"},
    ).json()["person_id"]

    changes = {
        "display_name": "After",
        "preferred_name": "Aft",
        "role": "Lecturer",
        "department": "CSE",
        "office_room": "D-204",
        "working_hours": "9-5",
        "profile_description": "Teaches robotics",
        "qa_pairs": [{"question": "Where?", "answer": "D-204"}],
        "robot_id": "robot-2",
    }
    assert client.patch(f"/persons/{person_id}", headers=ADMIN_A, json=changes).status_code == 200
    details = client.get(f"/persons/{person_id}/details", headers=ADMIN_A).json()
    assert {key: details[key] for key in changes} == changes

    cleared = {
        "preferred_name": "",
        "role": "",
        "department": "",
        "office_room": "",
        "working_hours": "",
        "profile_description": "",
        "qa_pairs": [],
        "robot_id": "",
    }
    assert client.patch(f"/persons/{person_id}", headers=ADMIN_A, json=cleared).status_code == 200
    details = client.get(f"/persons/{person_id}/details", headers=ADMIN_A).json()
    assert details["display_name"] == "After"
    assert details["qa_pairs"] == []
    for key in cleared:
        if key != "qa_pairs":
            assert details.get(key) is None, key


def test_partial_edit_keeps_other_fields(setup) -> None:
    client = setup["client"]
    person_id = client.post(
        "/persons",
        headers=ADMIN_A,
        json={"display_name": "Keep", "preferred_name": "K", "robot_id": "robot-1", "role": "R"},
    ).json()["person_id"]
    client.patch(f"/persons/{person_id}", headers=ADMIN_A, json={"department": "EEE"})
    details = client.get(f"/persons/{person_id}/details", headers=ADMIN_A).json()
    assert (details["preferred_name"], details["role"], details["robot_id"]) == (
        "K",
        "R",
        "robot-1",
    )


@pytest.mark.parametrize(
    "changes",
    [{"display_name": "  "}, {"preferred_name": "   "}, {"office_room": "x" * 101}],
)
def test_edit_rejects_invalid_input(setup, changes: dict[str, str]) -> None:
    client = setup["client"]
    person_id = client.post("/persons", headers=ADMIN_A, json={"display_name": "Valid"}).json()[
        "person_id"
    ]
    response = client.patch(f"/persons/{person_id}", headers=ADMIN_A, json=changes)
    assert response.status_code in (400, 422)


def test_details_and_edits_are_limited_to_the_owning_admin(setup) -> None:
    client = setup["client"]
    person_id = client.post("/persons", headers=ADMIN_A, json={"display_name": "Mine"}).json()[
        "person_id"
    ]
    assert client.get(f"/persons/{person_id}/details", headers=ADMIN_B).status_code == 404
    denied = client.patch(f"/persons/{person_id}", headers=ADMIN_B, json={"role": "x"})
    assert denied.status_code == 404


def test_face_replacement_keeps_old_samples_until_commit(setup) -> None:
    client, service = setup["client"], setup["service"]
    person_id = _register(client, "Replace Me").json()["person_id"]
    _capture_face(setup, person_id, seed=14)
    assert service.commit_enrollment().is_success
    original = service._person_service.get_person_embedding_vectors(person_id)

    _capture_face(setup, person_id, seed=15)
    service.cancel_enrollment()
    kept = service._person_service.get_person_embedding_vectors(person_id)
    assert all((a == b).all() for a, b in zip(original, kept, strict=True))
    assert _listed(client) == ["Replace Me"]
