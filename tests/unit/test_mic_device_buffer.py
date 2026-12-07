"""The microphone stream keeps enough audio buffered to ride out a busy Pi."""

from types import SimpleNamespace
from typing import Any

from dh360_hi.integrations.audio.shared_capture import (
    DEVICE_BUFFER_SECONDS,
    SharedMicrophoneCapture,
)
from dh360_hi.integrations.audio.wake_detector import WakeWordDetector


def test_input_stream_is_opened_with_the_larger_device_buffer() -> None:
    opened: list[dict[str, Any]] = []

    def input_stream(**kwargs: Any) -> SimpleNamespace:
        opened.append(kwargs)
        return SimpleNamespace(start=lambda: None, close=lambda: None)

    sd = SimpleNamespace(query_devices=lambda: [], InputStream=input_stream)
    SharedMicrophoneCapture(wake_detector=WakeWordDetector())._open_stream(sd)

    assert DEVICE_BUFFER_SECONDS >= 0.5
    assert opened[0]["latency"] == DEVICE_BUFFER_SECONDS
    # Chunks are still delivered 30 ms at a time.
    assert opened[0]["blocksize"] == 480
