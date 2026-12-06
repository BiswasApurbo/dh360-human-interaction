"""The preview must never queue old frames, whatever the link does."""

from dh360_hi.api import preview_flow as flow_module
from dh360_hi.api.preview_flow import START_TIER, TIERS, PreviewFlow


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def _stream(flow: PreviewFlow, clock: Clock, seconds: float, delay: float) -> list[int]:
    """Send at the tier's rate; confirmations come back `delay` seconds later."""
    pending: list[tuple[float, int]] = []
    sent: list[int] = []
    end, next_send = clock.now + seconds, clock.now
    while clock.now < end:
        while pending and pending[0][0] <= clock.now:
            flow.confirm(pending.pop(0)[1])
        if clock.now >= next_send and flow.can_send():
            sequence = flow.sent()
            sent.append(sequence)
            pending.append((clock.now + delay, sequence))
            next_send = clock.now + 1.0 / flow.tier.fps
        clock.now += 0.01
    return sent


def test_unconfirmed_frames_are_bounded() -> None:
    clock = Clock()
    flow = PreviewFlow("v", clock)
    sent = 0
    for _ in range(1000):
        if flow.can_send():
            flow.sent()
            sent += 1
        clock.now += 0.01
    assert sent == flow_module.STARTING_FRAMES_IN_FLIGHT
    assert flow.is_silent()


def test_a_prompt_link_runs_at_the_best_tier() -> None:
    clock = Clock()
    flow = PreviewFlow("v", clock)
    sent = _stream(flow, clock, 30.0, delay=0.5)
    assert flow.tier == TIERS[0]
    assert len(sent) > 30 * 9
    assert flow.max_in_flight <= 8


def test_a_slow_spell_steps_down_and_recovers() -> None:
    clock = Clock()
    flow = PreviewFlow("v", clock)
    _stream(flow, clock, 10.0, delay=0.4)
    slow = _stream(flow, clock, 20.0, delay=3.0)
    assert flow.tier_index > START_TIER
    # Far fewer frames than the camera offers: the rest are skipped, not queued.
    assert len(slow) < 20 * 8
    assert not flow.is_silent()
    _stream(flow, clock, 40.0, delay=0.4)
    assert flow.tier == TIERS[0]


def test_confirming_a_frame_covers_all_earlier_ones_and_ignores_unknown() -> None:
    clock = Clock()
    flow = PreviewFlow("v", clock)
    numbers = [flow.sent() for _ in range(flow_module.STARTING_FRAMES_IN_FLIGHT)]
    flow.confirm(999)
    assert not flow.can_send()
    flow.confirm(numbers[-1])
    assert flow.can_send()
    assert not flow.is_silent()
