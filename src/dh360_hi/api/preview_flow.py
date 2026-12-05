"""Delivery-confirmed pacing for the camera preview.

The preview crosses several buffers (kernel, tunnel, dashboard proxy) that happily
queue seconds of video. The browser therefore confirms the frames it receives, and
a new frame is sent only while earlier ones are still arriving on time. Quality and
frame rate step down when they are not, and back up when the link recovers.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class PreviewTier:
    width: int
    quality: int
    fps: float


# Best first. The middle of the list is where a new viewer starts.
TIERS = (
    PreviewTier(400, 50, 12.0),
    PreviewTier(320, 45, 10.0),
    PreviewTier(320, 35, 8.0),
    PreviewTier(240, 35, 6.0),
)
START_TIER = 1
# How much later than the best recent round trip a confirmation may be before the
# link counts as behind.
SLACK_SECONDS = 0.7
UNKNOWN_ROUND_TRIP_SECONDS = 1.5
ROUND_TRIP_MEMORY_SECONDS = 20.0
MAX_FRAMES_IN_FLIGHT = 30
STARTING_FRAMES_IN_FLIGHT = 8
# A viewer that confirms nothing for this long is gone.
SILENT_VIEWER_SECONDS = 6.0
STEP_DOWN_EVERY_SECONDS = 2.0
STEP_UP_AFTER_SECONDS = 8.0


class PreviewFlow:
    """Sending state of one viewer. Safe to use from the stream and the ack request."""

    def __init__(self, viewer_id: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.viewer_id = viewer_id
        self.replaced = False
        self.max_in_flight = 0
        self._clock = clock
        self._lock = threading.Lock()
        self._sent: dict[int, float] = {}
        self._last_sequence = 0
        self._round_trips: deque[tuple[float, float]] = deque()
        self._tier = START_TIER
        now = clock()
        self._last_confirmed = now
        self._last_tier_change = now
        self._behind_since_change = False

    @property
    def tier(self) -> PreviewTier:
        with self._lock:
            return TIERS[self._tier]

    @property
    def tier_index(self) -> int:
        with self._lock:
            return self._tier

    def _best_round_trip(self) -> float | None:
        return min((sample for _, sample in self._round_trips), default=None)

    def can_send(self) -> bool:
        """Whether another frame would arrive promptly instead of joining a queue."""
        with self._lock:
            if not self._sent:
                return True
            best = self._best_round_trip()
            limit = MAX_FRAMES_IN_FLIGHT if best is not None else STARTING_FRAMES_IN_FLIGHT
            oldest = next(iter(self._sent.values()))
            allowed_wait = (
                best if best is not None else UNKNOWN_ROUND_TRIP_SECONDS
            ) + SLACK_SECONDS
            on_time = self._clock() - oldest < allowed_wait
            if not on_time:
                self._behind_since_change = True
                self._step_down()
            return on_time and len(self._sent) < limit

    def sent(self) -> int:
        """Record a frame about to be sent and return its sequence number."""
        with self._lock:
            now = self._clock()
            if not self._sent:
                # Silence is measured from the first frame awaiting confirmation.
                self._last_confirmed = now
            self._last_sequence += 1
            self._sent[self._last_sequence] = now
            self.max_in_flight = max(self.max_in_flight, len(self._sent))
            return self._last_sequence

    def confirm(self, sequence: int) -> None:
        """The browser has received this frame, and so every one before it."""
        with self._lock:
            sent_at = self._sent.get(sequence)
            if sent_at is None:
                return
            for earlier in [number for number in self._sent if number <= sequence]:
                del self._sent[earlier]
            now = self._clock()
            self._last_confirmed = now
            round_trip = now - sent_at
            best = self._best_round_trip()
            self._round_trips.append((now, round_trip))
            while self._round_trips[0][0] < now - ROUND_TRIP_MEMORY_SECONDS:
                self._round_trips.popleft()
            if best is not None and round_trip > best + SLACK_SECONDS:
                self._behind_since_change = True
                self._step_down()
            elif now - self._last_tier_change >= STEP_UP_AFTER_SECONDS:
                if not self._behind_since_change and self._tier > 0:
                    self._tier -= 1
                self._last_tier_change = now
                self._behind_since_change = False

    def _step_down(self) -> None:
        now = self._clock()
        if now - self._last_tier_change >= STEP_DOWN_EVERY_SECONDS:
            self._tier = min(self._tier + 1, len(TIERS) - 1)
            self._last_tier_change = now
            self._behind_since_change = False

    def is_silent(self) -> bool:
        """Frames are outstanding and nothing has been confirmed for too long."""
        with self._lock:
            return bool(self._sent) and self._clock() - self._last_confirmed > SILENT_VIEWER_SECONDS
