"""The conversation outlives the face session, and follow-ups and camera questions work."""

from __future__ import annotations

import pytest

from dh360_hi.application.conversation import (
    ConversationMemory,
    is_camera_question,
    is_follow_up,
    retrieval_query,
)
from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.contracts.dialogue import DialogueTurn
from dh360_hi.contracts.errors import LLMProviderError
from dh360_hi.contracts.events import (
    PersonIdentifiedEvent,
    SessionEndedEvent,
    SessionStartedEvent,
)
from dh360_hi.edge.event_bus import EventBus
from dh360_hi.integrations.eliva.adapters import ElivaGeminiAdapter


def _turn(text: str, role: str = "user") -> DialogueTurn:
    return DialogueTurn(role=role, text=text, language="en")


class RecordingLLM:
    accepts_images = True

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def generate_response(self, **kwargs) -> str:
        self.calls.append(kwargs)
        return "Noted."


def _coordinator(frame: bytes | None = None):
    bus, llm = EventBus(), RecordingLLM()
    coordinator = DialogueCoordinator(
        event_bus=bus,
        knowledge_service=KnowledgeService(),
        llm_provider=llm,
        frame_provider=(lambda: frame) if frame else None,
    )
    return bus, llm, coordinator


def test_a_name_is_remembered_after_the_face_session_ends() -> None:
    bus, llm, coordinator = _coordinator()
    bus.publish(SessionStartedEvent(session_id="one"))
    coordinator.handle_turn("My name is Ansari", language="en")
    bus.publish(SessionEndedEvent(session_id="one"))
    bus.publish(SessionStartedEvent(session_id="two"))
    coordinator.handle_turn("What is my name?", language="en")

    assert [t.text for t in llm.calls[-1]["session_history"]] == ["My name is Ansari", "Noted."]
    coordinator.close()


def test_a_different_recognised_person_starts_a_new_conversation() -> None:
    bus, llm, coordinator = _coordinator()
    for session, person in (("one", "alice"), ("two", "bob")):
        bus.publish(SessionStartedEvent(session_id=session))
        bus.publish(PersonIdentifiedEvent(session_id=session, person_id=person))
        coordinator.handle_turn(f"Hello from {person}", language="en")

    assert llm.calls[-1]["session_history"] == []
    coordinator.close()


def test_memory_fades_and_guards_private_answers() -> None:
    memory = ConversationMemory(seconds=60)
    memory.record(_turn("public"), _turn("a", "model"), now=0, person_id="p", private_owner=None)
    memory.record(_turn("secret"), _turn("b", "model"), now=1, person_id="p", private_owner="p")

    assert len(memory.recall(now=30, person_id=None, authorized_id="p")) == 4
    assert [t.text for t in memory.recall(now=30, person_id=None, authorized_id=None)] == [
        "public",
        "a",
    ]
    assert memory.recall(now=62, person_id=None, authorized_id="p") == []


@pytest.mark.parametrize(
    "question",
    ["Do you know any more information about him?", "Tell me more", "উনার সম্পর্কে আরও বলুন"],
)
def test_follow_up_is_looked_up_with_the_person_it_refers_to(question: str) -> None:
    history = [_turn("Who is the Vice Chancellor?"), _turn("Who is Mr. Aminul Islam?")]

    assert is_follow_up(question)
    query = retrieval_query(question, history)
    assert "aminul islam" in query and "chancellor" not in query


def test_a_new_question_is_looked_up_on_its_own() -> None:
    assert retrieval_query("Where is the library?", [_turn("Who is Aminul?")]) == (
        "Where is the library?"
    )


@pytest.mark.parametrize(
    "question",
    [
        "What can you see in your camera?",
        "Can you see me?",
        "Who am I?",
        "তুমি ক্যামেরায় কী দেখতে পাচ্ছ?",
        "আমাকে চিনতে পারছ?",
    ],
)
def test_camera_questions_are_recognised(question: str) -> None:
    assert is_camera_question(question)


@pytest.mark.parametrize(
    "question",
    ["Who is Aminul Islam?", "Where is the camera department?", "আমি কেন যাব?"],
)
def test_other_questions_do_not_use_the_camera(question: str) -> None:
    assert not is_camera_question(question)


def test_camera_question_sends_the_picture_and_the_recognised_name() -> None:
    bus, llm, coordinator = _coordinator(frame=b"jpeg")
    bus.publish(SessionStartedEvent(session_id="one", person_id="p", display_name="Apurbo"))
    coordinator.handle_turn("What can you see in your camera?", language="en")

    assert llm.calls[-1]["image"] == b"jpeg"
    assert "Apurbo" in llm.calls[-1]["filtered_context"]

    coordinator.handle_turn("Where is the library?", language="en")
    assert "image" not in llm.calls[-1]
    coordinator.close()


class _Models:
    def __init__(self, fail_with_search: bool) -> None:
        self.fail_with_search = fail_with_search
        self.tools: list = []

    def generate_content_stream(self, *, model, contents, config):
        self.tools.append(config.tools)
        if config.tools and self.fail_with_search:
            raise RuntimeError("search quota")
        return [type("Chunk", (), {"text": "Fine."})()]


@pytest.mark.parametrize("failing", [False, True])
def test_google_search_is_offered_and_dropped_if_it_fails(
    failing: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("google.genai")
    for name in ("FALLBACK", "BACKUP", "SECONDARY"):
        monkeypatch.delenv(f"GEMINI_{name}_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    client = type("Client", (), {"models": _Models(failing)})()
    adapter = ElivaGeminiAdapter(api_key="test", client=client)
    try:
        answer = "".join(adapter.generate_response_stream("Who won?", "", "en"))
    except LLMProviderError:
        pytest.fail("a failed search must not fail the answer")

    assert answer == "Fine."
    assert client.models.tools[0][0].google_search is not None
    assert len(client.models.tools) == (2 if failing else 1)


@pytest.mark.parametrize(
    "question",
    [
        "Can you tell me who is Mr. Aminul Islam?",
        "তুমি কি বলতে পারো আমিনুল ইসলাম কে?",
        "আমিনুল ইসলামের কাজ কি?",
        "What is the purpose of DNA?",
    ],
)
def test_questions_about_others_do_not_get_the_robots_introduction(question: str) -> None:
    assert KnowledgeService().resolve_direct_kbcon_inquiry(question, "en") is None


@pytest.mark.parametrize("question", ["Who are you?", "তুমি কে?", "What is your purpose?"])
def test_questions_about_the_robot_still_get_it(question: str) -> None:
    assert KnowledgeService().resolve_direct_kbcon_inquiry(question, "en") is not None


def test_recognition_is_told_the_names_in_the_public_facts() -> None:
    from dh360_hi.integrations.eliva import soniox

    terms = KnowledgeService().speech_terms()
    assert "KB" in terms and len(terms) == len(set(terms))
    assert sum(map(len, terms)) <= 2500

    config = soniox.make_soniox_config(api_key="test")
    assert config["model"] == "stt-rt-v6" and config["language_hints_strict"] is True
