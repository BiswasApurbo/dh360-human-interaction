"""The answer is spoken sentence by sentence while the model is still writing it."""

from __future__ import annotations

import sys
import threading
from unittest.mock import MagicMock

import pytest

from dh360_hi.application.dialogue_coordinator import DialogueCoordinator, _take_sentence
from dh360_hi.edge.event_bus import EventBus
from dh360_hi.integrations.eliva import ElivaGoogleTTSAdapter


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("Drink plenty of water. Then rest", "Drink plenty of water. "),
        ("পানি পান করুন প্রচুর। তারপর", "পানি পান করুন প্রচুর। "),
        (
            "The head is Dr. J. M. A. Hannan of BUHS. He",
            "The head is Dr. J. M. A. Hannan of BUHS. ",
        ),
        ("ডা. রহমান এখানে বসেন প্রতিদিন। আর", "ডা. রহমান এখানে বসেন প্রতিদিন। "),
    ],
)
def test_only_a_finished_sentence_is_taken(text: str, first: str) -> None:
    found = _take_sentence(text)
    assert found is not None
    assert found[0] == first


@pytest.mark.parametrize("text", ["Drink water.", "It was about 98.6 degrees", "Please ask Dr. "])
def test_an_unfinished_sentence_waits(text: str) -> None:
    assert _take_sentence(text) is None


class _Voice:
    """Records what was spoken and when, in place of the speaker."""

    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.first_played = threading.Event()

    def speak_stream(self, sentences, language="bn", on_start=None) -> None:
        for sentence in sentences:
            if not self.first_played.is_set() and on_start:
                on_start()
            self.log.append(f"spoke:{sentence}")
            self.first_played.set()

    def speak(self, text, language="bn", blocking=True) -> None:
        self.log.append(f"whole:{text}")

    def interrupt(self) -> None:
        pass


class _Writer:
    def __init__(self, log: list[str], pieces: list[str]) -> None:
        self.log = log
        self.pieces = pieces

    def generate_response_stream(self, **_kwargs):
        for piece in self.pieces:
            self.log.append(f"wrote:{piece}")
            yield piece

    def generate_response(self, **_kwargs) -> str:
        return "".join(self.pieces)


def _coordinator(llm, tts) -> DialogueCoordinator:
    knowledge = MagicMock()
    knowledge.build_knowledge_context.return_value = ""
    knowledge.resolve_direct_kbcon_inquiry.return_value = None
    knowledge._person_service = None
    return DialogueCoordinator(
        event_bus=EventBus(), knowledge_service=knowledge, llm_provider=llm, tts_provider=tts
    )


def test_the_first_sentence_is_spoken_before_the_answer_is_finished() -> None:
    log: list[str] = []
    llm = _Writer(log, ["Drink plenty of ", "water. ", "Then rest well ", "at home."])
    coordinator = _coordinator(llm, _Voice(log))
    turn = coordinator.handle_turn(
        user_text="I have a fever", language="en", speak_response=True, blocking_tts=True
    )
    assert turn.text == "Drink plenty of water. Then rest well at home."
    assert log.index("spoke:Drink plenty of water.") < log.index("wrote:at home.")
    assert not any(entry.startswith("whole:") for entry in log)
    assert coordinator.display_snapshot()["last_robot_response"] == turn.text
    coordinator.close()


def test_a_bangla_robot_does_not_speak_an_english_opening() -> None:
    log: list[str] = []
    llm = _Writer(log, ["This reply is in English. ", "More of it."])
    llm.generate_response = lambda **_kwargs: "বাংলায় উত্তর দিচ্ছি।"  # type: ignore[method-assign]
    coordinator = _coordinator(llm, _Voice(log))
    turn = coordinator.handle_turn(
        user_text="প্রশ্ন", language="bn", speak_response=True, blocking_tts=True
    )
    assert turn.text == "বাংলায় উত্তর দিচ্ছি।"
    assert not any(entry.startswith("spoke:") for entry in log)
    assert "whole:বাংলায় উত্তর দিচ্ছি।" in log
    coordinator.close()


def _adapter(monkeypatch, played: list[bytes]) -> ElivaGoogleTTSAdapter:
    # The voice SDK is only installed on the robot; nothing here calls into it.
    for name in ("google", "google.cloud", "google.cloud.texttospeech", "google.oauth2"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    adapter = ElivaGoogleTTSAdapter(client=MagicMock())
    monkeypatch.setattr(adapter, "_synthesize", lambda _c, _m, text, _v, _l: [text.encode()])
    monkeypatch.setattr(adapter, "_play_audio", lambda audio, _blocking: played.append(audio))
    return adapter


def test_sentences_are_played_in_order_and_start_is_announced_once(monkeypatch) -> None:
    played: list[bytes] = []
    starts: list[int] = []
    adapter = _adapter(monkeypatch, played)
    adapter.speak_stream(iter(["one", "two"]), "en", on_start=lambda: starts.append(len(played)))
    assert played == [b"one", b"two"]
    assert starts == [0]
    assert not adapter.is_playing()


def test_interrupting_stops_before_the_next_sentence(monkeypatch) -> None:
    played: list[bytes] = []
    adapter = _adapter(monkeypatch, played)

    def sentences():
        yield "one"
        adapter.interrupt()
        yield "two"

    adapter.speak_stream(sentences(), "en")
    assert b"two" not in played
    assert not adapter.is_playing()


def test_a_failure_while_writing_reaches_the_caller(monkeypatch) -> None:

    def sentences():
        raise RuntimeError("model gave up")
        yield "never"

    with pytest.raises(RuntimeError, match="model gave up"):
        _adapter(monkeypatch, []).speak_stream(sentences(), "en")


def test_the_speech_client_is_created_once(monkeypatch) -> None:
    adapter = ElivaGoogleTTSAdapter()
    created: list[object] = []
    monkeypatch.setattr(
        adapter, "_create_google_client", lambda _t, _s: created.append(object()) or created[-1]
    )
    assert adapter._init_google_client(None, None) is adapter._init_google_client(None, None)
    assert len(created) == 1


def test_thinking_shows_at_the_end_of_a_sentence_and_goes_back_if_speech_continues() -> None:
    class Ears:
        on_sentence_end = None

    ears = Ears()
    coordinator = DialogueCoordinator(
        event_bus=EventBus(),
        knowledge_service=MagicMock(),
        stt_provider=ears,  # type: ignore[arg-type]
    )
    coordinator._is_active_voice_session = True
    coordinator._set_state("listening")

    ears.on_sentence_end("")
    assert coordinator.current_state == "thinking"
    coordinator._on_speech_progress("and another thing")
    assert coordinator.current_state == "listening"
    coordinator.close()


def test_a_sentence_end_outside_a_conversation_changes_nothing() -> None:
    coordinator = _coordinator(None, None)
    coordinator._on_sentence_end("")
    assert coordinator.current_state != "thinking"
    coordinator.close()
