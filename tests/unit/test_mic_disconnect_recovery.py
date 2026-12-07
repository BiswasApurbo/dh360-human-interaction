"""A microphone that drops off USB is noticed and reopened."""

import sys
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from dh360_hi.integrations.audio import shared_capture
from dh360_hi.integrations.audio.shared_capture import SharedMicrophoneCapture
from dh360_hi.integrations.audio.wake_detector import WakeWordDetector


class _Stream:
    """Delivers `chunks` chunks and then goes silent, like a removed USB microphone."""

    def __init__(self, chunks: int, on_silent: Any = None) -> None:
        self.chunks, self.on_silent = chunks, on_silent
        self.aborted = self.closed = False

    @property
    def read_available(self) -> int:
        if self.chunks:
            return 480
        if self.on_silent:
            self.on_silent()
        return 0

    def read(self, frames: int) -> tuple[Any, bool]:
        assert self.chunks, "a blocking read on a silent device would hang forever"
        self.chunks -= 1
        return np.zeros(frames, dtype=np.int16), False

    def start(self) -> None:
        pass

    def abort(self) -> None:
        self.aborted = True
        raise OSError("device is gone")

    def close(self) -> None:
        self.closed = True


def _capture() -> SharedMicrophoneCapture:
    return SharedMicrophoneCapture(wake_detector=WakeWordDetector(detect_fn=lambda _: None))


def test_a_silent_device_is_reported_instead_of_waiting_forever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shared_capture, "DEVICE_STALL_SECONDS", 0.05)
    capture = _capture()
    stream = _Stream(chunks=1)
    assert capture._read_chunk(stream) is not None
    with pytest.raises(OSError, match="stopped delivering"):
        capture._read_chunk(stream)


def test_the_worker_reopens_the_microphone_after_it_goes_silent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shared_capture, "DEVICE_STALL_SECONDS", 0.05)
    capture = _capture()
    monkeypatch.setattr(capture._stop_event, "wait", lambda _timeout=None: False)
    first = _Stream(chunks=2)
    second = _Stream(chunks=0, on_silent=capture._stop_event.set)
    streams = [first, second]
    calls: list[str] = []
    fake = SimpleNamespace(
        query_devices=lambda: [],
        InputStream=lambda **_: streams.pop(0),
        _terminate=lambda: calls.append("terminate"),
        _initialize=lambda: calls.append("initialize"),
    )
    monkeypatch.setitem(sys.modules, "sounddevice", fake)

    capture._capture_worker()

    assert first.aborted and first.closed, "the dead stream must be released"
    assert calls == ["terminate", "initialize"], "the device list must be refreshed"
    assert not streams, "a new stream must be opened"
    assert second.closed


def test_an_unplugged_usb_microphone_is_waited_for_not_replaced_by_the_default() -> None:
    capture = _capture()
    usb = {"name": "UACDemoV1.0: USB Audio (hw:3,0)", "max_input_channels": 1}
    camera = {"name": "USB 2.0 Camera: Audio (hw:4,0)", "max_input_channels": 1}
    opened: list[int | None] = []

    def sounddevice(devices: list[dict[str, Any]]) -> SimpleNamespace:
        def input_stream(**kwargs: Any) -> _Stream:
            opened.append(kwargs["device"])
            return _Stream(chunks=1)

        return SimpleNamespace(query_devices=lambda: devices, InputStream=input_stream)

    capture._open_stream(sounddevice([camera, usb]))
    with pytest.raises(OSError, match="not connected"):
        capture._open_stream(sounddevice([camera]))
    capture._open_stream(sounddevice([usb, camera]))

    assert opened == [1, 0], "the camera's microphone must never be opened meanwhile"
