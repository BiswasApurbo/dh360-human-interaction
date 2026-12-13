"""The voice chosen on the dashboard applies to both languages."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend.robot_registry import RobotRecord
from dh360_hi.edge.event_bus import EventBus
from dh360_hi.integrations.eliva import ElivaGoogleTTSAdapter


@pytest.mark.parametrize(("gender", "speaker"), [("female", "Aoede"), ("male", "Charon")])
def test_a_chosen_voice_speaks_both_languages(gender: str, speaker: str) -> None:
    record = RobotRecord.from_dict({"id": "Kb-001", "config": {"voiceGender": gender}})
    assert RobotRecord.from_dict(record.to_dict()).voice_gender == gender
    tts = ElivaGoogleTTSAdapter(client=MagicMock())
    coordinator = DialogueCoordinator(
        event_bus=EventBus(), knowledge_service=MagicMock(), tts_provider=tts
    )
    coordinator.sync_robot_assignment(record)
    assert tts._resolve_voice("bn")[0] == f"bn-IN-Chirp3-HD-{speaker}"
    assert tts._resolve_voice("en")[0] == f"en-US-Chirp3-HD-{speaker}"
    coordinator.close()


def test_an_unset_voice_keeps_the_previous_defaults() -> None:
    assert RobotRecord.from_dict({"config": {"voiceGender": "robotic"}}).voice_gender == ""
    tts = ElivaGoogleTTSAdapter(client=MagicMock())
    assert tts._resolve_voice("bn")[0] == tts.voice_bn
    assert tts._resolve_voice("en")[0] == tts.voice_en
