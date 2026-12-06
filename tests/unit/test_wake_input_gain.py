"""The real wake model hears a louder copy of the microphone audio."""

import json

import numpy as np

from dh360_hi.integrations.audio.wake_detector import (
    WAKE_INPUT_GAIN,
    WakeWordDetector,
    amplify_pcm,
)


def _pcm(values: list[int]) -> bytes:
    return np.array(values, dtype=np.int16).tobytes()


class _RecordingRecognizer:
    def __init__(self) -> None:
        self.received: list[bytes] = []

    def AcceptWaveform(self, data: bytes) -> bool:  # noqa: N802 - Vosk's name
        self.received.append(data)
        return False

    def PartialResult(self) -> str:  # noqa: N802
        return json.dumps({"partial": ""})

    def Reset(self) -> None:  # noqa: N802
        pass


def test_amplify_scales_samples_and_clips_to_16_bit() -> None:
    out = np.frombuffer(amplify_pcm(_pcm([100, -100, 20000, -20000]), WAKE_INPUT_GAIN), np.int16)
    assert out.tolist() == [
        int(100 * WAKE_INPUT_GAIN),
        int(-100 * WAKE_INPUT_GAIN),
        32767,
        -32768,
    ]


def test_amplify_leaves_unity_gain_and_tiny_input_untouched() -> None:
    chunk = _pcm([1, 2, 3])
    assert amplify_pcm(chunk, 1.0) == chunk
    assert amplify_pcm(b"", 4.0) == b""
    assert amplify_pcm(b"x", 4.0) == b"x"


def test_vosk_receives_the_louder_audio() -> None:
    detector = WakeWordDetector()
    recognizer = _RecordingRecognizer()
    detector._vosk_recognizer = recognizer
    detector._vosk_initialized = True

    original = _pcm([100, -200, 300])
    detector.process_audio_chunk(original)

    assert recognizer.received == [amplify_pcm(original, WAKE_INPUT_GAIN)]
    assert recognizer.received != [original]
