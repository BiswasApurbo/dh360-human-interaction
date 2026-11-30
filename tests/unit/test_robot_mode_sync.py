"""The robot's persisted knowledgeModeId drives retrieval, persona and mode APIs."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from dh360_hi.api.app import create_app
from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend import robot_registry
from dh360_hi.backend.database import DatabaseManager
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.backend.person_service import PersonService
from dh360_hi.backend.repository import SQLitePersonRepository
from dh360_hi.backend.robot_registry import RobotRecord, RobotRegistry
from dh360_hi.edge.event_bus import EventBus


def _robot(mode_id: str | None, category: str = "healthcare") -> RobotRecord:
    return RobotRecord.from_dict(
        {"id": "Kb-001", "category": category, "knowledgeModeId": mode_id, "language": "en"}
    )


def _mode_ids(ks: KnowledgeService) -> set[str | None]:
    return {f.mode_id for f in ks._public_facts} - {"general", None}


@pytest.fixture
def person_service() -> PersonService:
    repo = SQLitePersonRepository(DatabaseManager(":memory:", auto_init=True))
    repo.ensure_builtin_knowledge_seeded()
    service = PersonService(repo)
    # The stale global setting found on the robot
    service.set_setting("knowledge_mode_id", "univ-buhs")
    return service


@pytest.fixture
def knowledge(person_service: PersonService, tmp_path) -> KnowledgeService:
    return KnowledgeService(person_service=person_service, csv_path=tmp_path / "k.csv")


@pytest.mark.parametrize(
    ("category", "first", "second"),
    [
        ("healthcare", "hosp-greenlife", "hosp-square"),
        ("institution", "univ-ewu", "univ-bup"),
    ],
)
def test_retrieval_follows_assignment(knowledge, category, first, second) -> None:
    assert knowledge.active_mode_id == "univ-buhs"
    for mode_id in (first, second, first):
        assert knowledge.apply_robot_assignment(_robot(mode_id, category))
        assert knowledge.active_mode_id == mode_id
        assert _mode_ids(knowledge) == {mode_id}
    assert knowledge.apply_robot_assignment(_robot(first, category)) is False


@pytest.mark.parametrize("mode_id", [None, "univ-buhs", "does-not-exist"])
def test_unset_incompatible_or_unknown_assignment_has_no_mode(knowledge, mode_id) -> None:
    knowledge.apply_robot_assignment(_robot(mode_id, "healthcare"))
    assert knowledge.active_mode_id is None
    assert knowledge.institution_type == "clinic"
    assert knowledge.institution_name == ""
    # In particular, an empty mode filter must not expose every institution's documents
    assert _mode_ids(knowledge) == set()


def test_unprovisioned_device_leaves_settings_alone(knowledge) -> None:
    assert knowledge.apply_robot_assignment(RobotRecord(robot_id="UNPROVISIONED")) is False
    assert knowledge.is_robot_bound is False
    assert knowledge.active_mode_id == "univ-buhs"


def test_assignment_survives_restart(knowledge, person_service, tmp_path) -> None:
    knowledge.apply_robot_assignment(_robot("hosp-greenlife"))
    restarted = KnowledgeService(person_service=person_service, csv_path=tmp_path / "k.csv")
    assert restarted.active_mode_id == "hosp-greenlife"
    assert _mode_ids(restarted) == {"hosp-greenlife"}


class _PersonaLLM:
    instruction = ""

    def update_system_instruction(self, instruction: str) -> None:
        self.instruction = instruction


def test_registry_change_reaches_runtime_without_touching_other_robots(
    knowledge, tmp_path, monkeypatch
) -> None:
    cache = tmp_path / "robot_config.json"
    identity = tmp_path / "robot.json"
    identity.write_text(json.dumps({"robot_id": "Kb-001"}), encoding="utf-8")
    monkeypatch.setattr(robot_registry, "OFFLINE_CONFIG_CACHE_CANDIDATES", [cache])
    monkeypatch.setattr(robot_registry, "ROBOT_ID_FILE_CANDIDATES", [identity])

    llm = _PersonaLLM()
    coord = DialogueCoordinator(event_bus=EventBus(), knowledge_service=knowledge, llm_provider=llm)
    registry = RobotRegistry.get_instance()
    registry.add_change_listener(coord.sync_robot_assignment)
    other = _robot("univ-ewu", "institution")

    registry.set_active_robot(_robot("hosp-greenlife"))
    assert knowledge.active_mode_id == "hosp-greenlife"
    assert "Green Life" in llm.instruction

    registry.set_active_robot(_robot("hosp-square"))
    assert knowledge.active_mode_id == "hosp-square"
    assert "Square" in llm.instruction
    assert other.knowledge_mode_id == "univ-ewu"

    # A fresh process reading the offline cache restores the same assignment
    RobotRegistry.reset_instance()
    assert RobotRegistry.get_instance().get_active_robot().knowledge_mode_id == "hosp-square"
    coord.close()


@pytest.fixture
def client(knowledge, monkeypatch) -> TestClient:
    monkeypatch.setenv("DH360_HI_API__OPERATOR_TOKEN", "test-token")
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", "knowledge:manage,settings:manage")
    monkeypatch.delenv("DH360_HI_CONFIG_FILE", raising=False)
    monkeypatch.delenv("DH360_HI_CONFIG_PATH", raising=False)
    app = create_app(knowledge_service=knowledge)
    return TestClient(app, headers={"Authorization": "Bearer test-token"})


def test_no_second_mechanism_can_override_assignment(knowledge, client) -> None:
    knowledge.apply_robot_assignment(_robot("hosp-greenlife"))

    assert client.post("/knowledge/modes/hosp-square/activate").status_code == 409
    assert client.post("/knowledge/modes/univ-buhs/activate").status_code == 409
    response = client.put(
        "/settings/institution",
        json={"institution_type": "university", "institution_name": "Elsewhere"},
    )
    assert response.status_code == 409
    assert knowledge.active_mode_id == "hosp-greenlife"

    listing = client.get("/knowledge/modes").json()
    assert listing["active_mode_id"] == "hosp-greenlife"
    assert [m["mode_id"] for m in listing["modes"] if m["is_active"]] == ["hosp-greenlife"]
