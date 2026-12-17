"""Dashboard restart requests, and answers prepared during the quiet wait."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

from dh360_hi.application.answer_draft import AnswerDraft
from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.edge import remote_restart
from dh360_hi.edge.event_bus import EventBus


def test_a_restart_request_runs_once(monkeypatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(remote_restart.sys, "platform", "linux")
    monkeypatch.setattr(remote_restart.subprocess, "run", lambda argv, **_: ran.append(argv))
    remote_restart._handled.clear()
    command = {"id": "a1", "action": "reboot"}
    assert remote_restart.handle_command(command)
    assert not remote_restart.handle_command(command)
    assert ran == [["sudo", "-n", "systemctl", "reboot"]]


def test_an_unknown_request_runs_nothing(monkeypatch) -> None:
    monkeypatch.setattr(remote_restart.sys, "platform", "linux")
    monkeypatch.setattr(remote_restart.subprocess, "run", MagicMock(side_effect=AssertionError))
    assert not remote_restart.handle_command({"id": "a2", "action": "rm -rf /"})
    assert not remote_restart.handle_command("reboot")


class _Writer:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate_response_stream(self, prompt, **_kwargs):
        self.calls.append(prompt)
        yield "Drink plenty of water. "
        yield "Then rest."


class _Voice:
    def __init__(self) -> None:
        self.prepared: list[str] = []
        self.spoken: list[str] = []

    def prepare(self, sentence, language="bn") -> None:
        self.prepared.append(sentence)

    def speak_stream(self, sentences, language="bn", on_start=None) -> None:
        self.spoken.extend(sentences)

    def interrupt(self) -> None:
        pass


class _Ears:
    on_sentence_end = None

    def hold(self) -> None:
        pass

    def release(self) -> None:
        pass


def _listening() -> tuple[DialogueCoordinator, _Writer, _Voice, _Ears]:
    knowledge = MagicMock()
    knowledge.build_knowledge_context.return_value = "facts"
    knowledge.resolve_direct_kbcon_inquiry.return_value = None
    knowledge._person_service = None
    writer, voice, ears = _Writer(), _Voice(), _Ears()
    coordinator = DialogueCoordinator(
        event_bus=EventBus(),
        knowledge_service=knowledge,
        llm_provider=writer,  # type: ignore[arg-type]
        tts_provider=voice,  # type: ignore[arg-type]
        stt_provider=ears,  # type: ignore[arg-type]
        default_language="en",
    )
    coordinator._is_active_voice_session = True
    coordinator._robot_language = lambda: "en"  # type: ignore[method-assign]
    coordinator._set_state("listening")
    return coordinator, writer, voice, ears


def _wait_for(condition) -> None:
    deadline = time.monotonic() + 2
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert condition()


def test_the_early_answer_is_used_when_the_question_is_unchanged() -> None:
    coordinator, writer, voice, ears = _listening()
    ears.on_sentence_end("I have a fever")
    _wait_for(lambda: voice.prepared == ["Drink plenty of water."])
    turn = coordinator.handle_turn(
        user_text="I have a fever", language="en", speak_response=True, blocking_tts=True
    )
    assert writer.calls == ["I have a fever"]
    assert voice.spoken == ["Drink plenty of water.", "Then rest."]
    assert turn.text == "Drink plenty of water. Then rest."
    coordinator.close()


def test_the_early_answer_is_dropped_when_the_speaker_carries_on() -> None:
    coordinator, writer, _voice, ears = _listening()
    ears.on_sentence_end("I have a fever")
    _wait_for(lambda: writer.calls == ["I have a fever"])
    coordinator._on_speech_progress("I have a fever and a cough")
    assert coordinator._draft is None
    coordinator.handle_turn(
        user_text="I have a fever and a cough",
        language="en",
        speak_response=True,
        blocking_tts=True,
    )
    assert writer.calls == ["I have a fever", "I have a fever and a cough"]
    coordinator.close()


def test_a_failed_draft_reports_its_error_to_the_turn() -> None:
    def write():
        raise RuntimeError("no network")
        yield ""

    draft = AnswerDraft(("k",), write, lambda _text: True)
    try:
        list(draft.tokens())
    except RuntimeError as exc:
        assert str(exc) == "no network"
    else:
        raise AssertionError("expected the error")


def test_a_camera_question_is_also_prepared_early_with_the_picture() -> None:
    coordinator, writer, voice, ears = _listening()
    coordinator._frame_provider = lambda: b"jpeg"
    type(writer).accepts_images = True
    sent: list[bytes | None] = []

    def stream(prompt, image=None, **_kwargs):
        sent.append(image)
        yield "I can see a hand. "

    writer.generate_response_stream = stream  # type: ignore[method-assign]
    try:
        ears.on_sentence_end("What can you see")
        _wait_for(lambda: voice.prepared == ["I can see a hand."])
        coordinator.handle_turn(
            user_text="What can you see", language="en", speak_response=True, blocking_tts=True
        )
        assert sent == [b"jpeg"]
        assert voice.spoken == ["I can see a hand."]
    finally:
        del type(writer).accepts_images
        coordinator.close()


def test_a_public_answer_being_spoken_continues_after_a_signed_in_visitor_leaves() -> None:
    coordinator, writer, voice, _ears = _listening()
    present = MagicMock(is_active=True, is_authorized=True, person_id="p-1", display_name="Visitor")
    controller = MagicMock()
    controller.get_current.return_value = present
    coordinator._auth_controller = controller

    def stream(prompt, **_kwargs):
        yield "Drink plenty of water. "
        controller.get_current.return_value = None
        yield "Then rest."

    writer.generate_response_stream = stream  # type: ignore[method-assign]
    turn = coordinator.handle_turn(
        user_text="I have a fever", language="en", speak_response=True, blocking_tts=True
    )
    assert voice.spoken == ["Drink plenty of water.", "Then rest."]
    assert turn.metadata.get("error") is None
    coordinator.close()


def test_hesitations_are_spoken_but_not_shown() -> None:
    coordinator, writer, voice, _ears = _listening()

    def stream(prompt, **_kwargs):
        yield "Hmm, it depends on your subject. "
        yield "The umbrella course is, um, popular."

    writer.generate_response_stream = stream  # type: ignore[method-assign]
    coordinator.handle_turn(
        user_text="What should I study", language="en", speak_response=True, blocking_tts=True
    )
    assert voice.spoken[0].startswith("Hmm,")
    assert coordinator.display_snapshot()["last_robot_response"] == (
        "It depends on your subject. The umbrella course is, popular."
    )
    coordinator.close()


def _signed_in(coordinator: DialogueCoordinator) -> None:
    controller = MagicMock()
    controller.get_current.return_value = MagicMock(
        is_active=True, is_authorized=True, person_id="p-1", display_name="Visitor"
    )
    coordinator._auth_controller = controller


def test_a_signed_in_persons_public_question_is_prepared_early() -> None:
    coordinator, writer, voice, ears = _listening()
    _signed_in(coordinator)
    ears.on_sentence_end("I have a fever")
    _wait_for(lambda: voice.prepared == ["Drink plenty of water."])
    coordinator.handle_turn(
        user_text="I have a fever", language="en", speak_response=True, blocking_tts=True
    )
    assert writer.calls == ["I have a fever"], "the early answer is the one used"
    coordinator.close()


def test_a_question_using_the_profile_is_not_prepared_early() -> None:
    coordinator, writer, _voice, ears = _listening()
    _signed_in(coordinator)
    coordinator._knowledge_service.build_knowledge_context.return_value = (
        "Authorized Person Context:\nRole: Engineer"
    )
    ears.on_sentence_end("What is my role")
    time.sleep(0.2)
    assert writer.calls == []
    assert coordinator._draft is None
    coordinator.close()


def test_the_voice_of_a_one_sentence_answer_is_also_prepared_early() -> None:
    coordinator, writer, voice, ears = _listening()

    def stream(prompt, **_kwargs):
        yield "Drink plenty of water."

    writer.generate_response_stream = stream  # type: ignore[method-assign]
    ears.on_sentence_end("I have a fever")
    _wait_for(lambda: voice.prepared == ["Drink plenty of water."])
    coordinator.close()
