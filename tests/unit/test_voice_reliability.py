"""Regression tests for the voice conversation loop and response language."""

import json
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.backend.robot_registry import RobotRecord, RobotRegistry
from dh360_hi.edge.event_bus import EventBus
from dh360_hi.integrations.audio.shared_capture import SharedMicrophoneCapture
from dh360_hi.integrations.audio.wake_detector import WakeWordDetector, WakeWordEvent
from dh360_hi.integrations.eliva import soniox
from dh360_hi.integrations.eliva.adapters import build_kbcon_system_instruction

TIMEOUT = 0.3
LONG_QUESTION = (
    "Tell me about the engineering faculty. Which labs does it have? And how do I apply?"
)


class FakeSTT:
    """Plays scripted utterances. Each one takes `duration` and reports partial words."""

    def __init__(self, script: list[tuple[float, str]]) -> None:
        self.script = list(script)
        self.hints: list[str] = []
        self.held = False

    def listen_utterance(self, language_hint="bn", on_partial_text=None) -> str:
        self.hints.append(language_hint)
        if not self.script:
            time.sleep(0.02)
            return ""
        duration, text = self.script.pop(0)
        words = text.split()
        for i in range(len(words)):
            time.sleep(duration / len(words))
            if self.held:  # A held microphone loses the rest of the utterance.
                return ""
            if on_partial_text is not None:
                on_partial_text(" ".join(words[: i + 1]))
        return text

    def hold(self) -> None:
        self.held = True

    def release(self) -> None:
        self.held = False

    def interrupt(self) -> None:
        self.held = True


class FakeTTS:
    def __init__(self, duration: float = 0.02) -> None:
        self.duration = duration
        self.spoken: list[tuple[str, str]] = []
        self.interrupts = 0
        self.during_speak = None

    def speak(self, text, language="bn", blocking=True) -> None:
        self.spoken.append((text, language))
        if self.during_speak is not None:
            self.during_speak()
        time.sleep(self.duration)

    def interrupt(self) -> None:
        self.interrupts += 1


class FakeLLM:
    """Answers in the requested language and records every request."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls: list[tuple[str, str]] = []
        self.replies: list[str] = []
        self.during_generation = None

    def generate_response(self, prompt, filtered_context, language, session_history=None) -> str:
        self.calls.append((prompt, language))
        if self.during_generation is not None:
            self.during_generation()
        time.sleep(self.delay)
        if self.replies:
            return self.replies.pop(0)
        number = len(self.calls)
        return f"উত্তর নম্বর {number}" if language == "bn" else f"Answer number {number}"


@pytest.fixture
def registry() -> Iterator[SimpleNamespace]:
    holder = SimpleNamespace(robot=RobotRecord(robot_id="UNPROVISIONED", language="bn"))
    RobotRegistry.set_instance(SimpleNamespace(get_active_robot=lambda: holder.robot))
    yield holder
    RobotRegistry.reset_instance()


def _coordinator(stt, tts, llm, language="bn") -> DialogueCoordinator:
    coord = DialogueCoordinator(
        event_bus=EventBus(),
        knowledge_service=KnowledgeService(institution_type="education"),
        llm_provider=llm,
        stt_provider=stt,
        tts_provider=tts,
        default_language=language,
        shared_capture=SharedMicrophoneCapture(wake_detector=WakeWordDetector(cooldown_seconds=0)),
        inactivity_timeout_seconds=TIMEOUT,
    )
    coord._set_state("idle")
    return coord


def _wait_for(condition, timeout=3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def _wake(coord) -> None:
    coord.on_wake_word_detected(WakeWordEvent(detected=True, phrase="hey kb"))


# --- Conversation loop -------------------------------------------------------


def test_short_question_is_shown_and_spoken_then_listens_then_idles(registry) -> None:
    stt, tts, llm = FakeSTT([(0.05, "What is a robot?")]), FakeTTS(), FakeLLM()
    coord = _coordinator(stt, tts, llm)
    states: list[str] = []
    coord.register_state_callback(lambda s, _m: states.append(s))
    try:
        _wake(coord)
        assert _wait_for(lambda: tts.spoken and coord.current_state == "listening")
        assert tts.spoken[0][0] == coord.last_robot_response
        assert _wait_for(lambda: coord.current_state == "idle")
        order = [s for i, s in enumerate(states) if i == 0 or s != states[i - 1]]
        assert order == ["listening", "thinking", "answering", "listening", "idle"]
    finally:
        coord.close()


def test_long_question_outlasting_the_inactivity_timeout_is_not_discarded(registry) -> None:
    stt, tts, llm = FakeSTT([(TIMEOUT * 3, LONG_QUESTION)]), FakeTTS(), FakeLLM()
    coord = _coordinator(stt, tts, llm)
    try:
        _wake(coord)
        assert _wait_for(lambda: bool(tts.spoken)), "long question was dropped"
        assert llm.calls[0][0] == LONG_QUESTION
    finally:
        coord.close()


def test_follow_up_is_captured_after_a_slow_answer(registry) -> None:
    stt = FakeSTT([(0.05, "First question"), (0.05, "Second question")])
    tts, llm = FakeTTS(duration=TIMEOUT * 2), FakeLLM(delay=TIMEOUT)
    coord = _coordinator(stt, tts, llm)
    try:
        _wake(coord)
        assert _wait_for(lambda: len(tts.spoken) == 2, timeout=5), "follow-up was missed"
        assert [c[0] for c in llm.calls] == ["First question", "Second question"]
        assert tts.spoken[1][0] == coord.last_robot_response
        assert coord.display_snapshot()["last_user_query"] == "Second question"
        assert _wait_for(lambda: coord.current_state == "idle")
    finally:
        coord.close()


def test_a_new_wake_word_after_idle_starts_listening_again(registry) -> None:
    stt, tts, llm = FakeSTT([]), FakeTTS(), FakeLLM()
    coord = _coordinator(stt, tts, llm)
    try:
        _wake(coord)
        assert _wait_for(lambda: coord.current_state == "idle")
        stt.script.append((0.05, "Are you there?"))
        _wake(coord)
        assert _wait_for(lambda: bool(tts.spoken))
    finally:
        coord.close()


# --- Answers must be spoken --------------------------------------------------


def _face_session_changes(coord) -> None:
    """A face session starts while the answer is being prepared."""
    from dh360_hi.contracts.dialogue import DialogueSessionState

    with coord._state_lock:
        coord._session_state = DialogueSessionState(
            session_id="face-session", person_id=None, display_name=None, is_authorized=False
        )


def test_anonymous_answer_survives_face_session_change(registry) -> None:
    tts, llm = FakeTTS(), FakeLLM()
    coord = _coordinator(FakeSTT([]), tts, llm)
    llm.during_generation = lambda: _face_session_changes(coord)
    try:
        turn = coord.handle_turn(user_text="What is a robot?", blocking_tts=True)
        assert "error" not in turn.metadata
        assert tts.spoken == [(turn.text, "bn")]
        assert coord.last_robot_response == turn.text
        assert coord.current_state == "listening"
    finally:
        coord.close()


@pytest.mark.parametrize("handler", ["_on_person_lost_identity", "_on_session_ended"])
def test_face_tracking_loss_does_not_silence_a_public_answer(registry, handler) -> None:
    tts = FakeTTS()
    coord = _coordinator(FakeSTT([]), tts, FakeLLM())

    def lose_face() -> None:
        getattr(coord, handler)(SimpleNamespace(session_id=coord.active_session_id))

    tts.during_speak = lose_face
    try:
        coord.handle_turn(user_text="What is a robot?", blocking_tts=True)
        assert tts.interrupts == 0
    finally:
        tts.during_speak = None
        coord.close()


def test_face_tracking_loss_still_silences_a_private_answer(registry) -> None:
    tts = FakeTTS()
    coord = _coordinator(FakeSTT([]), tts, FakeLLM())
    try:
        coord._speaking_turn_id, coord._speaking_is_private = "turn", True
        coord._session_state = None
        coord._abort_private_speech()
        assert tts.interrupts == 1
    finally:
        coord.close()


# --- Microphone capture ------------------------------------------------------


def test_interrupt_without_playback_keeps_the_question_being_captured() -> None:
    capture = SharedMicrophoneCapture(wake_detector=WakeWordDetector())
    audio = capture.begin_active_session()
    for _ in range(10):
        capture.feed_simulated_chunk(b"\x01\x00" * 480)
    capture.resume_after_playback()  # What a TTS interrupt calls when nothing is playing.
    assert audio.qsize() == 10


def test_audio_is_kept_while_speech_service_is_still_connecting() -> None:
    capture = SharedMicrophoneCapture(wake_detector=WakeWordDetector())
    audio = capture.begin_active_session()
    for _ in range(400):  # 12 seconds of 30 ms chunks.
        capture.feed_simulated_chunk(b"\x01\x00" * 480)
    assert audio.qsize() == 400


def _recognise(timeline: list[tuple[float, list[dict]]], **kwargs) -> str:
    """Run the Soniox receiver against messages delivered at the given delays."""
    pending = list(timeline)

    def recv(timeout=0.3):
        if not pending:
            time.sleep(0.05)
            raise TimeoutError
        delay, tokens = pending.pop(0)
        time.sleep(delay)
        return json.dumps({"tokens": tokens})

    ws = MagicMock()
    ws.recv.side_effect = recv
    result = {"text": ""}
    soniox._stop_event.clear()
    soniox._dispatch_event.clear()
    soniox.ws_receiver(ws, result, **kwargs)
    return result["text"].replace("<end>", "").strip()


def _final(text: str) -> list[dict]:
    return [{"text": text, "is_final": True}]


def test_pause_between_sentences_does_not_cut_the_question() -> None:
    text = _recognise(
        [
            (0.0, _final("First sentence.")),
            (0.1, _final("<end>")),
            (0.1, []),  # Previously ended the utterance here.
            (0.5, _final(" Second sentence.")),
            (0.1, _final("<end>")),
            (0.1, []),
        ]
    )
    assert "First sentence." in text and "Second sentence." in text


def test_endpoint_still_finishes_promptly() -> None:
    started = time.monotonic()
    text = _recognise([(0.0, _final("Short question?")), (0.05, _final("<end>"))])
    assert text == "Short question?"
    assert time.monotonic() - started < soniox.POST_SPEECH_TIMEOUT_SECONDS + 0.5


def test_repeated_messages_without_new_words_do_not_postpone_the_end() -> None:
    same = [{"text": "hello", "is_final": False}]
    started = time.monotonic()
    assert _recognise([(0.2, same)] * 40, post_speech_timeout=0.6) == "hello"
    assert time.monotonic() - started < 2.0


def test_utterance_limit_is_not_a_short_recording_cap() -> None:
    assert soniox.MAX_UTTERANCE_SECONDS >= 60


# --- Response language -------------------------------------------------------


@pytest.mark.parametrize("question", ["What is a robot?", "রোবট কী?"])
def test_bangla_robot_answers_and_speaks_bangla(registry, question) -> None:
    stt, tts, llm = FakeSTT([(0.05, question)]), FakeTTS(), FakeLLM()
    coord = _coordinator(stt, tts, llm)
    try:
        _wake(coord)
        assert _wait_for(lambda: bool(tts.spoken))
        assert llm.calls[0][1] == "bn"
        assert tts.spoken[0] == (coord.last_robot_response, "bn")
        assert stt.hints[0] == "bn"
    finally:
        coord.close()


def test_voice_turns_follow_a_language_changed_after_startup(registry) -> None:
    stt, tts, llm = FakeSTT([(0.05, "What is a robot?")]), FakeTTS(), FakeLLM()
    coord = _coordinator(stt, tts, llm, language="en")  # Started while set to English.
    registry.robot = RobotRecord(robot_id="Kb-test", language="bn")
    try:
        _wake(coord)
        assert _wait_for(lambda: bool(tts.spoken))
        assert llm.calls[0][1] == "bn"
        assert tts.spoken[0][1] == "bn"
    finally:
        coord.close()


def test_words_like_in_english_do_not_switch_a_bangla_robot(registry) -> None:
    tts, llm = FakeTTS(), FakeLLM()
    coord = _coordinator(FakeSTT([]), tts, llm)
    try:
        turn = coord.handle_turn(
            user_text="Who is famous in English literature?", language="bn", blocking_tts=True
        )
        assert turn.language == "bn"
        assert tts.spoken[0][1] == "bn"
        explicit = coord.handle_turn(
            user_text="Please answer in English", language="bn", blocking_tts=True
        )
        assert explicit.language == "en"
    finally:
        coord.close()


def test_english_reply_to_a_bangla_robot_is_regenerated(registry) -> None:
    tts, llm = FakeTTS(), FakeLLM()
    llm.replies = ["A robot is a programmable machine.", "রোবট হলো একটি প্রোগ্রামযোগ্য যন্ত্র।"]
    coord = _coordinator(FakeSTT([]), tts, llm)
    try:
        turn = coord.handle_turn(user_text="What is a robot?", blocking_tts=True)
        assert turn.text == "রোবট হলো একটি প্রোগ্রামযোগ্য যন্ত্র।"
        assert tts.spoken == [(turn.text, "bn")]
        assert coord.last_robot_response == turn.text
    finally:
        coord.close()


def test_bangla_reply_keeping_proper_nouns_is_not_regenerated(registry) -> None:
    llm = FakeLLM()
    llm.replies = ["ইস্ট ওয়েস্ট ইউনিভার্সিটিতে CSE এবং EEE বিভাগ আছে।"]
    coord = _coordinator(FakeSTT([]), FakeTTS(), llm)
    try:
        coord.handle_turn(user_text="Which departments are there?", blocking_tts=True)
        assert len(llm.calls) == 1
    finally:
        coord.close()


@pytest.mark.parametrize("institution", ["university", "hospital"])
def test_bangla_instruction_offers_no_english_alternative(institution) -> None:
    text = build_kbcon_system_instruction(institution_type=institution, target_language="bn")
    assert "In English reply" not in text
    assert "answer in English" not in text


def test_language_change_alone_refreshes_the_model_instruction(registry) -> None:
    llm = FakeLLM()
    llm.update_system_instruction = MagicMock()
    coord = _coordinator(FakeSTT([]), FakeTTS(), llm, language="en")
    try:
        robot = RobotRecord(robot_id="Kb-test", language="en")
        coord.sync_robot_assignment(robot)
        llm.update_system_instruction.reset_mock()
        coord.sync_robot_assignment(replace(robot, language="bn"))
        assert "selected BANGLA" in llm.update_system_instruction.call_args.args[0]
    finally:
        coord.close()


@pytest.mark.parametrize("configured, other", [("bn", "en"), ("en", "bn")])
def test_speech_recognition_accepts_both_languages(configured, other) -> None:
    assert soniox.language_hints_for(configured) == [configured, other]


# --- Speech output -----------------------------------------------------------


def test_long_answers_are_split_below_the_speech_service_limit() -> None:
    from dh360_hi.integrations.eliva.adapters import split_for_synthesis

    text = " ".join(["এটি একটি দীর্ঘ বাংলা বাক্য যা বারবার লেখা হয়েছে।"] * 120)
    chunks = split_for_synthesis(text)
    assert len(chunks) > 1
    assert all(len(c.encode("utf-8")) <= 4500 for c in chunks)
    assert " ".join(chunks).split() == text.split()


def test_failed_audio_player_is_reported_not_ignored(monkeypatch) -> None:
    from dh360_hi.contracts.errors import HardwareUnavailableError
    from dh360_hi.integrations.eliva import adapters

    class FailingPlayer:
        returncode = 1

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, input=None):
            return b"", b""

        def poll(self):
            return 1

    monkeypatch.setattr(adapters.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(adapters.subprocess, "Popen", FailingPlayer)
    adapter = adapters.ElivaGoogleTTSAdapter()
    with pytest.raises(HardwareUnavailableError):
        adapter._play_audio(b"audio", blocking=True)


# --- Robot config cache ------------------------------------------------------


def test_config_cache_is_never_observed_half_written(tmp_path, monkeypatch) -> None:
    cache = tmp_path / "robot_config.json"
    registry = RobotRegistry()
    monkeypatch.setattr(registry, "_get_cache_path", lambda: cache)
    registry._save_cached_config(RobotRecord(robot_id="Kb-test", language="bn"))
    stop, bad = threading.Event(), []

    def read() -> None:
        while not stop.is_set():
            try:
                json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                bad.append(1)

    reader = threading.Thread(target=read)
    reader.start()
    for _ in range(300):
        registry._save_cached_config(RobotRecord(robot_id="Kb-test", language="bn"))
    stop.set()
    reader.join()
    assert not bad


def _recognised_but_unauthorized(coord, history=()) -> None:
    """The camera recognised the speaker; recognition alone grants no private access."""
    from dh360_hi.contracts.dialogue import DialogueSessionState

    state = DialogueSessionState(
        session_id="recognised", person_id="p-1", display_name="Visitor", is_authorized=False
    )
    for turn in history:
        state.add_turn(turn)
    with coord._state_lock:
        coord._session_state = state


def _end_session(coord) -> None:
    with coord._state_lock:
        coord._session_state = None


@pytest.mark.parametrize("change", [_end_session, _face_session_changes])
def test_recognised_speakers_public_answer_survives_face_session_change(registry, change) -> None:
    tts, llm = FakeTTS(), FakeLLM()
    coord = _coordinator(FakeSTT([]), tts, llm)
    _recognised_but_unauthorized(coord)
    llm.during_generation = lambda: change(coord)
    tts.during_speak = lambda: coord._abort_private_speech()
    try:
        turn = coord.handle_turn(user_text="What is a robot?", blocking_tts=True)
        assert "error" not in turn.metadata
        assert tts.spoken == [(turn.text, "bn")]
        assert tts.interrupts == 0
        assert coord.current_state == "listening"
    finally:
        tts.during_speak = None
        coord.close()


def test_answer_drawing_on_private_history_is_still_withheld(registry) -> None:
    from dh360_hi.contracts.dialogue import DialogueTurn

    private = DialogueTurn(
        role="model", text="গোপন তথ্য", language="bn", metadata={"is_privileged": True}
    )
    tts, llm = FakeTTS(), FakeLLM()
    coord = _coordinator(FakeSTT([]), tts, llm)
    _recognised_but_unauthorized(coord, history=[private])
    llm.during_generation = lambda: _end_session(coord)
    try:
        turn = coord.handle_turn(user_text="Say that again", blocking_tts=True)
        assert turn.metadata["error"] == "SESSION_TERMINATED"
        assert tts.spoken == []
    finally:
        coord.close()
