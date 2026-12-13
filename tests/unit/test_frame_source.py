"""Unit tests for Frame and FrameSource implementations."""

import threading
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from dh360_hi.vision.frame import (
    Frame,
    SyntheticFrameSource,
    VideoFileFrameSource,
    WebcamFrameSource,
)


def test_frame_dataclass_properties() -> None:
    """Verify Frame dataclass properties and dimensions."""
    img = np.zeros((480, 640, 3), dtype=np.uint8)
    frame = Frame(
        image=img,
        frame_id=42,
        timestamp=100.5,
        source_info="test_cam",
    )

    assert frame.frame_id == 42
    assert frame.timestamp == 100.5
    assert frame.source_info == "test_cam"
    assert frame.width == 640
    assert frame.height == 480
    assert frame.resolution == (640, 480)
    assert frame.image.shape == (480, 640, 3)


def test_synthetic_frame_source_lifecycle() -> None:
    """Test SyntheticFrameSource context manager, reading, and iteration."""
    source = SyntheticFrameSource(width=320, height=240, fps=25.0, num_frames=5)
    assert not source.is_opened
    assert source.resolution == (320, 240)
    assert source.fps == 25.0

    with source:
        assert source.is_opened
        frames = list(source)
        assert len(frames) == 5

        for i, frame in enumerate(frames):
            assert frame.frame_id == i
            assert frame.resolution == (320, 240)
            assert frame.source_info == "synthetic_source"
            assert isinstance(frame.timestamp, float)

    assert not source.is_opened


def test_synthetic_frame_source_manual_read() -> None:
    """Test manual open/read/release calls on SyntheticFrameSource."""
    source = SyntheticFrameSource(width=160, height=120, num_frames=2)
    source.open()
    assert source.is_opened

    f1 = source.read()
    assert f1 is not None
    assert f1.frame_id == 0

    f2 = source.read()
    assert f2 is not None
    assert f2.frame_id == 1

    f3 = source.read()
    assert f3 is None

    source.release()
    assert not source.is_opened


def test_videofile_missing_file_raises_error(tmp_path: pytest.TempPathFactory) -> None:
    """Verify VideoFileFrameSource raises FileNotFoundError when path is invalid."""
    non_existent = tmp_path / "does_not_exist.mp4"
    source = VideoFileFrameSource(file_path=non_existent)
    with pytest.raises(FileNotFoundError, match="Video file not found"):
        source.open()


def test_webcam_frame_source_init() -> None:
    """Verify WebcamFrameSource initialization and configuration values."""
    # Custom values
    source = WebcamFrameSource(
        camera_index=99,
        target_width=1280,
        target_height=720,
        target_fps=30.0,
        prefer_mjpeg=False,
    )
    assert source.camera_index == 99
    assert source.target_width == 1280
    assert source.target_height == 720
    assert source.target_fps == 30.0
    assert source.prefer_mjpeg is False
    assert not source.is_opened

    # Default values: 640x480 MJPEG @ 30.0 FPS
    default_source = WebcamFrameSource(camera_index=0)
    assert default_source.camera_index == 0
    assert default_source.target_width == 640
    assert default_source.target_height == 480
    assert default_source.target_fps == 30.0
    assert default_source.prefer_mjpeg is True
    assert default_source.capture_fps == 30.0
    assert default_source.is_live is True


def test_webcam_frame_source_180_rotation() -> None:
    """Verify that WebcamFrameSource applies 180-degree rotation (cv2.flip(image, -1))."""
    source = WebcamFrameSource(camera_index=0)
    # Create an asymmetric test image: top-left is white (255), rest is black (0)
    test_img = np.zeros((100, 100, 3), dtype=np.uint8)
    test_img[0, 0] = [255, 255, 255]

    mock_cap = MagicMock()
    # First return test_img, then set stop_event
    call_count = 0

    def mock_read():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return True, test_img.copy()
        source._stop_event.set()
        return False, None

    mock_cap.isOpened.return_value = True
    mock_cap.read.side_effect = mock_read
    mock_cap.get.return_value = 30.0

    source._cap = mock_cap
    source._stop_event.clear()
    source._capture_worker()

    # After 180 rotation, top-left pixel (0,0) must have moved to bottom-right (99,99)
    assert source._latest_image is not None
    assert np.array_equal(source._latest_image[99, 99], [255, 255, 255])
    assert np.array_equal(source._latest_image[0, 0], [0, 0, 0])


class _LateCapture:
    """A camera that answers only when the test lets it."""

    def __init__(self) -> None:
        self.released = False

    def isOpened(self) -> bool:  # noqa: N802 - mirrors cv2.VideoCapture
        return not self.released

    def get(self, _prop: int) -> float:
        return 0.0

    def read(self):
        time.sleep(0.01)
        return True, np.zeros((4, 4, 3), dtype=np.uint8)

    def release(self) -> None:
        self.released = True


def _slow_source(monkeypatch, answer: threading.Event) -> tuple[WebcamFrameSource, _LateCapture]:
    source = WebcamFrameSource(camera_index=0)
    source.open_in_background = True
    capture = _LateCapture()

    def open_device(_index: int) -> _LateCapture:
        answer.wait(timeout=5)
        return capture

    monkeypatch.setattr(source, "_open_device", open_device)
    monkeypatch.setattr(source, "_discover_candidate_indices", lambda: [0])
    return source, capture


def test_a_slow_camera_does_not_hold_back_open(monkeypatch) -> None:
    answer = threading.Event()
    source, _ = _slow_source(monkeypatch, answer)
    started = time.monotonic()
    source.open()
    assert time.monotonic() - started < 1
    assert source.is_opened
    assert source.read(timeout=0.05) is None

    answer.set()
    frame = None
    for _ in range(100):
        frame = source.read(timeout=0.05)
        if frame is not None:
            break
    assert frame is not None
    source.release()
    assert not source.is_opened


def test_a_camera_that_answers_after_release_is_closed(monkeypatch) -> None:
    answer = threading.Event()
    source, capture = _slow_source(monkeypatch, answer)
    source.open()
    time.sleep(0.1)
    worker = source._thread
    assert worker is not None
    source.release()
    answer.set()
    worker.join(timeout=5)
    assert capture.released
    assert not source.is_opened
