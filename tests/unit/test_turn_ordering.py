"""Every answer, snapshot and spoken sentence stays attached to its own turn."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from dh360_hi.application.dialogue_coordinator import DialogueCoordinator
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.edge.event_bus import EventBus

WAIT = 5.0


def answer_for(prompt: str) -> str:
    return f"Answer to {prompt}"


class GatedLLM:
    """Deterministic LLM whose completion can be held back per prompt."""

    def __init__(self) -> None:
        self.gates: dict[str, threading.Event] = {}
        self.started: dict[str, threading.Event] = {}

    def hold(self, prompt: str) -> threading.Event:
        self.started[prompt] = threading.Event()
        self.gates[prompt] = threading.Event()
        return self.gates[prompt]

    def _wait(self, prompt: str) -> None:
        if prompt in self.gates:
            self.started[prompt].set()
            assert self.gates[prompt].wait(WAIT)

    def generate_response(self, prompt, filtered_context, language, session_history=None):
        self._wait(prompt)
        return answer_for(prompt)

    def generate_response_stream(self, prompt, filtered_context, language, session_history=None):
        yield "Answer "
        self._wait(prompt)
        yield f"to {prompt}"


class FakeTTS:
    """Records speech and the kiosk display at the moment each sentence plays."""

    def __init__(self) -> None:
        self.coord: DialogueCoordinator | None = None
        self.spoken: list[str] = []
        self.shown: list[tuple[str, str]] = []
        self.block: set[str] = set()
        self.playing = threading.Event()
        self.stop = threading.Event()
        self.active = 0
        self.max_active = 0

    def speak(self, text, language="bn", blocking=True):
        self.stop.clear()
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        assert self.coord is not None
        snap = self.coord.display_snapshot()
        self.spoken.append(text)
        self.shown.append((snap["last_user_query"], snap["last_robot_response"]))
        self.playing.set()
        if text in self.block:
            self.stop.wait(WAIT)
        self.active -= 1

    def interrupt(self):
        self.stop.set()

    def is_playing(self):
        return self.active > 0


@pytest.fixture
def rig(tmp_path):
    llm, tts = GatedLLM(), FakeTTS()
    coord = DialogueCoordinator(
        event_bus=EventBus(),
        knowledge_service=KnowledgeService(csv_path=tmp_path / "k.csv"),
        llm_provider=llm,
        tts_provider=tts,
        default_language="en",
    )
    tts.coord = coord
    seen: list[dict] = []
    coord.register_state_callback(lambda *_: seen.append(coord.display_snapshot()))
    yield coord, llm, tts, seen
    tts.stop.set()
    coord.close()


def assert_never_mismatched(snapshots) -> None:
    for snap in snapshots:
        response = snap["last_robot_response"]
        assert response in ("", answer_for(snap["last_user_query"])), snap
    revisions = [s["revision"] for s in snapshots]
    assert revisions == sorted(revisions)


def wait_until(condition) -> None:
    deadline = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.01)


def in_thread(fn, *args, **kwargs):
    box: dict = {}
    thread = threading.Thread(target=lambda: box.update(result=fn(*args, **kwargs)), daemon=True)
    thread.start()
    return thread, box


def test_new_question_is_never_shown_with_previous_answer(rig) -> None:
    coord, llm, _tts, seen = rig
    coord.handle_turn("services", language="en", speak_response=False)
    gate = llm.hold("location")
    thread, _ = in_thread(coord.handle_turn, "location", language="en", speak_response=False)
    assert llm.started["location"].wait(WAIT)

    waiting = coord.display_snapshot()
    assert waiting["last_user_query"] == "location"
    assert waiting["last_robot_response"] == ""
    assert waiting["turn_status"] == "waiting"

    gate.set()
    thread.join(WAIT)
    assert coord.display_snapshot()["last_robot_response"] == answer_for("location")
    assert_never_mismatched(seen)


def test_a_slow_first_answer_cannot_land_on_the_second_question(rig) -> None:
    coord, llm, _tts, seen = rig
    gate = llm.hold("services")
    first, one = in_thread(coord.handle_turn, "services", language="en", speak_response=False)
    assert llm.started["services"].wait(WAIT)
    # The second question could finish first, but turns stay serialised
    second, two = in_thread(coord.handle_turn, "location", language="en", speak_response=False)
    gate.set()
    first.join(WAIT)
    second.join(WAIT)

    assert one["result"].text == answer_for("services")
    assert two["result"].text == answer_for("location")
    assert one["result"].metadata["turn_id"] != two["result"].metadata["turn_id"]
    assert [t.text for t in coord.get_history() if t.role == "model"] == [
        answer_for("services"),
        answer_for("location"),
    ]
    assert_never_mismatched(seen)


def test_three_sequential_questions_display_and_speak_in_order(rig) -> None:
    coord, _llm, tts, seen = rig
    prompts = ["one", "two", "three"]
    ids = [
        coord.handle_turn(p, language="en", blocking_tts=True).metadata["turn_id"] for p in prompts
    ]
    assert len(set(ids)) == 3
    assert tts.spoken == [answer_for(p) for p in prompts]
    # While speaking (a heartbeat could fire any time) the display matched the audio
    assert tts.shown == [(p, answer_for(p)) for p in prompts]
    assert coord.display_snapshot()["turn_status"] == "completed"
    assert_never_mismatched(seen)


def test_stream_events_carry_their_own_turn_id(rig) -> None:
    coord, llm, _tts, seen = rig
    gate = llm.hold("services")
    first_events: list[dict] = []
    first, _ = in_thread(
        lambda: first_events.extend(coord.handle_turn_stream("services", language="en"))
    )
    assert llm.started["services"].wait(WAIT)
    assert coord.display_snapshot()["turn_status"] == "receiving"
    assert coord.display_snapshot()["last_robot_response"] == ""

    second_events: list[dict] = []
    second, _ = in_thread(
        lambda: second_events.extend(coord.handle_turn_stream("location", language="en"))
    )
    gate.set()
    first.join(WAIT)
    second.join(WAIT)

    for events, prompt in ((first_events, "services"), (second_events, "location")):
        assert {e["data"]["turn_id"] for e in events} == {events[0]["data"]["turn_id"]}
        assert [e["event"] for e in events].count("done") == 1
        tokens = "".join(e["data"]["token"] for e in events if e["event"] == "token")
        assert tokens == events[-1]["data"]["text"] == answer_for(prompt)
    assert first_events[0]["data"]["turn_id"] != second_events[0]["data"]["turn_id"]

    # A late final update from the old turn is ignored
    assert coord._update_turn(first_events[0]["data"]["turn_id"], "completed", "stale") is False
    assert coord.display_snapshot()["last_robot_response"] == answer_for("location")
    assert_never_mismatched(seen)


def test_new_question_stops_earlier_speech_without_overlap(rig) -> None:
    coord, llm, tts, seen = rig
    tts.block.add(answer_for("services"))
    list(coord.handle_turn_stream("services", language="en", speak_response=True))
    assert tts.playing.wait(WAIT)

    gate = llm.hold("location")
    thread, _ = in_thread(
        lambda: list(coord.handle_turn_stream("location", language="en", speak_response=True))
    )
    assert llm.started["location"].wait(WAIT)
    # The old speech thread has ended and must not have disturbed the new turn
    time.sleep(0.2)
    pending = coord.display_snapshot()
    assert tts.active == 0
    assert (pending["state"], pending["last_user_query"]) == ("thinking", "location")
    assert pending["last_robot_response"] == ""

    gate.set()
    thread.join(WAIT)
    wait_until(lambda: coord.display_snapshot()["turn_status"] == "completed")
    assert tts.spoken == [answer_for("services"), answer_for("location")]
    assert tts.shown[-1] == ("location", answer_for("location"))
    assert tts.max_active == 1
    assert_never_mismatched(seen)


def test_delayed_speech_of_an_old_turn_never_plays(rig) -> None:
    coord, _llm, tts, _seen = rig
    old = coord.handle_turn("services", language="en", speak_response=False).metadata["turn_id"]
    coord.handle_turn("location", language="en", speak_response=False)
    before = coord.display_snapshot()
    coord._speak_stream_turn(old, 1, answer_for("services"), "en")
    assert tts.spoken == []
    assert coord.display_snapshot() == before


def test_interrupt_silences_only_the_current_turn(rig) -> None:
    coord, llm, tts, seen = rig
    gate = llm.hold("services")
    thread, box = in_thread(coord.handle_turn, "services", language="en", blocking_tts=True)
    assert llm.started["services"].wait(WAIT)
    coord.interrupt()
    gate.set()
    thread.join(WAIT)
    assert tts.spoken == []
    assert box["result"].text == answer_for("services")
    assert coord.display_snapshot()["turn_status"] == "interrupted"

    coord.handle_turn("location", language="en", blocking_tts=True)
    assert tts.spoken == [answer_for("location")]

    # Pressing interrupt while idle must not mute the next answer
    coord.interrupt()
    coord.handle_turn("hours", language="en", blocking_tts=True)
    assert tts.spoken[-1] == answer_for("hours")
    assert_never_mismatched(seen)


def test_failed_turn_does_not_stay_pending(rig, monkeypatch) -> None:
    coord, _llm, _tts, _seen = rig
    coord.handle_turn("services", language="en", speak_response=False)

    def boom(**_kwargs):
        raise RuntimeError("retrieval failed")

    monkeypatch.setattr(coord._knowledge_service, "build_knowledge_context", boom)
    with pytest.raises(RuntimeError):
        asyncio.run(coord.handle_turn_async("location", language="en"))
    snap = coord.display_snapshot()
    assert (snap["turn_status"], snap["last_robot_response"]) == ("failed", "")
