"""The wake word must work again once the robot has finished speaking."""

import sys
import threading
import time
import types

import pytest

from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.contracts.dialogue import MockLLMProvider
from dh360_hi.edge.event_bus import EventBus
from dh360_hi.integrations.audio.shared_capture import SharedMicrophoneCapture
from dh360_hi.integrations.audio.wake_detector import WakeWordDetector, WakeWordEvent
from dh360_hi.integrations.eliva import adapters

CHUNK = b"\x01\x00" * 480


@pytest.fixture
def player(monkeypatch):
    """Run the real speech adapter with a fake Google SDK and a controllable audio player."""
    finished = threading.Event()

    class Player:
        returncode = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def communicate(self, input=None):
            finished.wait(timeout=5)
            return b"", b""

        def poll(self):
            return 0 if finished.is_set() else None

        def terminate(self) -> None:
            finished.set()

        kill = terminate

    def module(name, **attributes):
        mod = types.ModuleType(name)
        mod.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, mod)
        return mod

    tts = module(
        "google.cloud.texttospeech",
        AudioEncoding=types.SimpleNamespace(LINEAR16=1),
        VoiceSelectionParams=dict,
        AudioConfig=dict,
        SynthesisInput=dict,
    )
    account = module("google.oauth2.service_account")
    cloud = module("google.cloud", texttospeech=tts)
    oauth = module("google.oauth2", service_account=account)
    module("google", cloud=cloud, oauth2=oauth)
    module("sounddevice", get_stream=lambda: None, stop=lambda: None)
    monkeypatch.setattr(adapters.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(adapters.subprocess, "Popen", Player)
    yield finished
    finished.set()


def _setup(synthesize=None):
    capture = SharedMicrophoneCapture(
        wake_detector=WakeWordDetector(
            cooldown_seconds=0,
            detect_fn=lambda _chunk: WakeWordEvent(detected=True, phrase="hey kb"),
        )
    )
    client = types.SimpleNamespace(
        synthesize_speech=synthesize
        or (lambda **_kwargs: types.SimpleNamespace(audio_content=b"\0\0" * 100))
    )
    speech = adapters.ElivaGoogleTTSAdapter(client=client, shared_capture=capture)
    coord = DialogueCoordinator(
        event_bus=EventBus(),
        knowledge_service=KnowledgeService(institution_type="education"),
        llm_provider=MockLLMProvider(),
        tts_provider=speech,
        shared_capture=capture,
        default_language="en",
    )
    coord._start_active_session_worker = lambda: None  # Only the wake transition matters.
    coord._set_state("idle")
    return coord, capture, speech


def _wait_for(condition, timeout=2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def _back_to_idle(coord) -> None:
    coord._cancel_inactivity_timer()
    coord._is_active_voice_session = False
    coord._set_state("idle")


@pytest.mark.parametrize("blocking", [False, True])
def test_wake_word_enters_listening_after_speech_finishes(player, blocking) -> None:
    """Typed kiosk and dashboard turns speak in the background (blocking=False)."""
    coord, capture, speech = _setup()
    try:
        if blocking:
            player.set()
        coord.handle_turn(user_text="What is a robot?", blocking_tts=blocking)
        player.set()
        assert _wait_for(lambda: not speech.is_playing()), "adapter stayed 'playing'"
        _back_to_idle(coord)
        assert capture.feed_simulated_chunk(CHUNK) is not None
        assert coord.current_state == "listening"
    finally:
        coord.close()


def test_wake_word_is_still_ignored_while_background_audio_plays(player) -> None:
    coord, capture, speech = _setup()
    try:
        coord.handle_turn(user_text="What is a robot?", blocking_tts=False)
        assert speech.is_playing()
        _back_to_idle(coord)
        capture.feed_simulated_chunk(CHUNK)
        assert coord.current_state == "idle"
        player.set()
        assert _wait_for(lambda: not speech.is_playing())
        capture.feed_simulated_chunk(CHUNK)
        assert coord.current_state == "listening"
    finally:
        coord.close()


def test_failed_background_synthesis_does_not_block_the_wake_word(player) -> None:
    def fail(**_kwargs):
        raise RuntimeError("synthesis rejected")

    coord, capture, speech = _setup(synthesize=fail)
    try:
        coord.handle_turn(user_text="What is a robot?", blocking_tts=False)
        assert not speech.is_playing()
        _back_to_idle(coord)
        capture.feed_simulated_chunk(CHUNK)
        assert coord.current_state == "listening"
    finally:
        coord.close()
