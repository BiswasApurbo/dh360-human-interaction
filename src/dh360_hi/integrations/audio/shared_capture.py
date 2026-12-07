"""Shared microphone capture pipeline with circular pre-roll buffer.

Guarantees:
1. Single hardware capture stream avoiding ALSA / PortAudio device contention (EBUSY).
2. Continuous circular pre-roll buffer (~1.5s) preventing speech loss after wake detection.
3. Decoupled distribution:
   - Idle state: audio frames are sent to local WakeWordDetector.
   - Active dialogue state: audio frames + pre-roll buffer are piped to Soniox STT.
4. Fault tolerance: automatically recovers from audio device disconnections without restarting service.
5. Zero persistent audio storage: all processing strictly in-memory.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from dh360_hi.integrations.audio.wake_detector import WakeWordDetector, WakeWordEvent

logger = logging.getLogger(__name__)

TARGET_SAMPLE_RATE = 16000
MIC_SAMPLE_RATE = 16000  # Default target rate
CHUNK_MS = 30
CHUNK_SAMPLES = int(TARGET_SAMPLE_RATE * CHUNK_MS / 1000)  # 480 samples = 960 bytes
PRE_ROLL_SECONDS = 1.5
MAX_PRE_ROLL_CHUNKS = int(PRE_ROLL_SECONDS * 1000 / CHUNK_MS)  # ~50 chunks = 48KB
# Room for the audio spoken while the speech service connects or the network stalls
# (1000 chunks = 30 s, under 1 MB). Memory only; nothing is stored.
ACTIVE_QUEUE_CHUNKS = 1000
# Audio the sound driver holds while this process is busy. The default is under 0.2 s,
# which the loaded Pi overran, losing audio in the middle of the wake word. Reads still
# return every chunk as soon as it arrives, so a larger buffer adds no delay.
DEVICE_BUFFER_SECONDS = 1.0
# A microphone that drops off USB raises nothing: audio simply stops arriving and a
# plain read waits forever. This long without a chunk means the stream must be reopened.
DEVICE_STALL_SECONDS = 3.0


# Entries that are not a physical microphone, or are one that is not the robot's.
_VIRTUAL_INPUTS = ("default", "pipewire", "pulse", "sysdefault", "dmix", "dsnoop", "monitor")
_OTHER_AUDIO_HARDWARE = ("camera", "webcam", "merlin", "modem")


def find_usb_microphone(devices: Sequence[Mapping[str, Any]]) -> int | None:
    """Return the index of the robot's USB microphone, or None to use the system default.

    The system default input moves whenever USB devices are re-enumerated (a power dip, a
    reboot, a replugged cable) and can land on the camera's microphone, which hears nothing
    of the room. A direct USB audio capture device that is not a camera or modem is chosen
    instead, so the wake word keeps hearing the same microphone.
    """
    for index, device in enumerate(devices):
        name = str(device.get("name", "")).lower()
        if int(device.get("max_input_channels", 0)) <= 0:
            continue
        if any(word in name for word in _VIRTUAL_INPUTS + _OTHER_AUDIO_HARDWARE):
            continue
        if "usb" in name:
            return index
    return None


class SharedMicrophoneCapture:
    """Manages a single hardware microphone stream and distributes frames to listeners."""

    def __init__(
        self,
        wake_detector: WakeWordDetector | None = None,
        sample_rate: int = TARGET_SAMPLE_RATE,
        chunk_ms: int = CHUNK_MS,
        pre_roll_seconds: float = PRE_ROLL_SECONDS,
        on_wake_word: Callable[[WakeWordEvent], None] | None = None,
        device_index: int | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.chunk_ms = chunk_ms
        self.chunk_samples = int(sample_rate * chunk_ms / 1000)
        self.wake_detector = wake_detector or WakeWordDetector(sample_rate=sample_rate)
        self.on_wake_word = on_wake_word
        self.device_index = device_index
        self._usb_microphone_seen = False

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # Ring buffer storing recent chunks for pre-roll
        max_chunks = max(10, int(pre_roll_seconds * 1000 / chunk_ms))
        self._pre_roll_buffer: collections.deque[bytes] = collections.deque(maxlen=max_chunks)

        # Active speech consumer queue
        self._active_consumer_queue: queue.Queue[bytes | None] | None = None
        self._is_active_session: bool = False
        self._is_muted: bool = False
        self._is_playback_active: bool = False
        self._is_hardware_available: bool = False

    @property
    def is_running(self) -> bool:
        """Whether capture background worker is active."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def is_muted(self) -> bool:
        """Whether audio capture is muted."""
        with self._lock:
            return self._is_muted

    @property
    def is_playback_active(self) -> bool:
        """Whether robot speaker playback is actively playing audio (half-duplex lock)."""
        with self._lock:
            return self._is_playback_active

    @property
    def is_hardware_available(self) -> bool:
        """Whether a physical microphone capture device is operational."""
        with self._lock:
            return self._is_hardware_available

    def start(self) -> None:
        """Start the background audio capture thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            if self.wake_detector is not None and not getattr(
                self.wake_detector, "_vosk_initialized", False
            ):
                try:
                    self.wake_detector.initialize()
                except Exception as exc:
                    logger.warning(
                        "SharedMicrophoneCapture: wake detector pre-init deferred: %s", exc
                    )
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._capture_worker,
                name="KBCON-SharedMicCapture",
                daemon=True,
            )
            self._thread.start()
            logger.info("SharedMicrophoneCapture: background capture worker started")

    def stop(self) -> None:
        """Stop the background capture thread."""
        self._stop_event.set()
        with self._lock:
            q = self._active_consumer_queue
            if q is not None:
                with contextlib.suppress(Exception):
                    q.put_nowait(None)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        logger.info("SharedMicrophoneCapture: background capture worker stopped")

    def mute(self) -> None:
        """Mute microphone: drops audio chunks and pauses wake-word detection."""
        with self._lock:
            self._is_muted = True
            self._pre_roll_buffer.clear()
            if self.wake_detector is not None:
                self.wake_detector.disable()
        logger.info("SharedMicrophoneCapture: muted")

    def unmute(self) -> None:
        """Unmute microphone: resumes audio capture and wake-word monitoring."""
        with self._lock:
            self._is_muted = False
            self._pre_roll_buffer.clear()
            if not self._is_playback_active and self.wake_detector is not None:
                self.wake_detector.enable()
        logger.info("SharedMicrophoneCapture: unmuted")

    def pause_for_playback(self) -> None:
        """Pause microphone capture, drop incoming chunks, and disable wake detection.

        Enforces half-duplex audio ownership before TTS speaker playback starts.
        Clears pre-roll buffers and drains active consumer queues to prevent
        capturing or buffering the robot's own speaker output.
        """
        with self._lock:
            self._is_playback_active = True
            self._pre_roll_buffer.clear()
            if self._active_consumer_queue is not None:
                while not self._active_consumer_queue.empty():
                    with contextlib.suppress(Exception):
                        self._active_consumer_queue.get_nowait()
            if self.wake_detector is not None:
                self.wake_detector.disable()
        logger.info(
            "SharedMicrophoneCapture: paused capture for speaker playback (half-duplex lock engaged)"
        )

    def resume_after_playback(self) -> None:
        """Resume microphone capture after speaker playback has completely finished.

        Clears pre-roll buffers again to eliminate trailing acoustic room echo/reverberation
        and re-enables wake detection if not muted.
        """
        with self._lock:
            if not self._is_playback_active:
                # Nothing was playing, so buffered audio is the user's speech: keep it.
                return
            self._pre_roll_buffer.clear()
            if self._active_consumer_queue is not None:
                while not self._active_consumer_queue.empty():
                    with contextlib.suppress(Exception):
                        self._active_consumer_queue.get_nowait()
            self._is_playback_active = False
            if (
                not self._is_muted
                and not self._is_active_session
                and self.wake_detector is not None
            ):
                self.wake_detector.enable()
        logger.info(
            "SharedMicrophoneCapture: resumed capture after speaker playback (half-duplex lock released)"
        )

    def begin_active_session(self) -> queue.Queue[bytes | None]:
        """Switch pipeline from idle wake detection to active speech recognition.

        Returns a Queue that immediately receives all pre-roll audio frames
        followed by continuous live PCM chunks.
        """
        with self._lock:
            self._is_active_session = True
            if self.wake_detector is not None:
                self.wake_detector.disable()

            consumer_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=ACTIVE_QUEUE_CHUNKS)

            # Pre-load pre-roll buffer chunks if not in playback pause
            if not self._is_playback_active:
                for chunk in self._pre_roll_buffer:
                    with contextlib.suppress(queue.Full):
                        consumer_queue.put_nowait(chunk)

            self._active_consumer_queue = consumer_queue
            logger.info(
                "SharedMicrophoneCapture: active dialogue session started with %d pre-roll chunks",
                len(self._pre_roll_buffer),
            )
            return consumer_queue

    def end_active_session(self) -> None:
        """End active dialogue session and return pipeline to idle wake detection."""
        with self._lock:
            self._is_active_session = False
            q = self._active_consumer_queue
            self._active_consumer_queue = None
            if q is not None:
                with contextlib.suppress(Exception):
                    q.put_nowait(None)

            self._pre_roll_buffer.clear()
            if (
                not self._is_muted
                and not self._is_playback_active
                and self.wake_detector is not None
            ):
                self.wake_detector.enable()

            logger.info(
                "SharedMicrophoneCapture: ended active session; returned to idle wake-word monitoring"
            )

    def feed_simulated_chunk(self, chunk: bytes) -> WakeWordEvent | None:
        """Feed synthetic audio chunk (useful for testing or virtual pipes)."""
        return self._process_chunk(chunk)

    def _process_chunk(self, chunk: bytes) -> WakeWordEvent | None:
        """Route single audio chunk according to active state."""
        with self._lock:
            if self._is_muted or self._is_playback_active:
                return None

            # 1. Maintain circular pre-roll buffer
            self._pre_roll_buffer.append(chunk)

            # 2. If active speech recognition is ongoing, feed STT consumer queue
            if self._is_active_session and self._active_consumer_queue is not None:
                try:
                    self._active_consumer_queue.put_nowait(chunk)
                except queue.Full:
                    logger.warning("SharedMicrophoneCapture: speech queue full; audio dropped")
                return None

            # 3. Otherwise, in Idle state, run local wake detector
            detector = self.wake_detector

        if detector is not None and detector.is_enabled:
            event = detector.process_audio_chunk(chunk)
            if event and event.detected:
                if self.on_wake_word is not None:
                    try:
                        self.on_wake_word(event)
                    except Exception as exc:
                        logger.warning("SharedMicrophoneCapture: wake callback error: %s", exc)
                return event

        return None

    def _input_candidates(self, sd: Any) -> list[int | None]:
        """Input devices to try, best first. None is the system default input."""
        if self.device_index is not None:
            return [self.device_index]
        candidates: list[int | None] = []
        try:
            usb_index = find_usb_microphone(list(sd.query_devices()))
        except Exception as exc:
            logger.warning("SharedMicrophoneCapture: cannot list audio devices: %s", exc)
            usb_index = None
        if usb_index is not None:
            self._usb_microphone_seen = True
            candidates.append(usb_index)
        elif self._usb_microphone_seen:
            # Unplugged for the moment. Wait for it: the default input by then is the
            # camera's microphone, which hears nothing, and the capture would stay on it.
            return []
        candidates.append(None)
        return candidates

    def _open_stream(self, sd: Any) -> Any:
        """Open and start the first working input stream, trying the USB microphone first."""
        failure: Exception | None = None
        for device in self._input_candidates(sd):
            stream = None
            try:
                stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="int16",
                    blocksize=self.chunk_samples,
                    device=device,
                    latency=DEVICE_BUFFER_SECONDS,
                )
                stream.start()
            except Exception as exc:
                failure = exc
                if stream is not None:
                    with contextlib.suppress(Exception):
                        stream.close()
                logger.warning(
                    "SharedMicrophoneCapture: input %s unavailable (%s: %s)",
                    "default" if device is None else device,
                    type(exc).__name__,
                    str(exc)[:160],
                )
                continue
            logger.info(
                "SharedMicrophoneCapture: listening on %s",
                "the system default input" if device is None else f"input device {device}",
            )
            return stream
        raise failure or OSError("USB microphone is not connected")

    @staticmethod
    def _close_stream(stream: Any) -> None:
        """Release a stream. A removed device fails to stop, but must still be closed."""
        if stream is None:
            return
        with contextlib.suppress(Exception):
            stream.abort()
        with contextlib.suppress(Exception):
            stream.close()

    def _read_chunk(self, stream: Any) -> tuple[Any, bool] | None:
        """Wait for one chunk without blocking in the driver; None when stopping.

        Raises OSError if the device stops delivering audio.
        """
        deadline = time.monotonic() + DEVICE_STALL_SECONDS
        while not self._stop_event.is_set():
            if stream.read_available >= self.chunk_samples:
                data, overflowed = stream.read(self.chunk_samples)
                return data, overflowed
            if time.monotonic() >= deadline:
                raise OSError("microphone stopped delivering audio")
            self._stop_event.wait(0.01)
        return None

    def _capture_worker(self) -> None:
        """Continuous background capture loop with automatic device reconnection."""
        refresh_devices = False
        while not self._stop_event.is_set():
            stream = None
            try:
                import sounddevice as sd

                if refresh_devices:
                    # PortAudio lists devices once; without this a replugged
                    # microphone can be missed and the camera's chosen instead.
                    with contextlib.suppress(Exception):
                        sd._terminate()
                        sd._initialize()
                    refresh_devices = False

                # Open 16kHz mono int16 stream, chosen again after every reconnect
                stream = self._open_stream(sd)

                with self._lock:
                    self._is_hardware_available = True
                logger.info("SharedMicrophoneCapture: audio input stream opened successfully")

                while not self._stop_event.is_set():
                    chunk = self._read_chunk(stream)
                    if chunk is None:
                        break
                    audio_data, overflowed = chunk
                    if overflowed:
                        logger.debug("SharedMicrophoneCapture: audio buffer overflowed")
                    raw_bytes = audio_data.tobytes()
                    self._process_chunk(raw_bytes)

            except Exception as exc:
                refresh_devices = True
                with self._lock:
                    self._is_hardware_available = False
                logger.warning(
                    "SharedMicrophoneCapture: audio device error (%s); retrying in 2s...",
                    type(exc).__name__,
                )
                self._close_stream(stream)
                stream = None
                # Sleep with stop event awareness
                self._stop_event.wait(2.0)

            finally:
                self._close_stream(stream)
