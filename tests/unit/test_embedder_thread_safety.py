"""Concurrency tests for sharing one SFaceEmbedder between threads.

Enrollment request threads and the background recognition worker share a single
embedder, and the underlying OpenCV network is not thread-safe.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import pytest

from dh360_hi.vision.embedder import SFaceEmbedder

SFACE_FP32_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "models"
    / "weights"
    / "face_recognition_sface_2021dec.onnx"
)


class _SharedBufferNet:
    """Deterministic stand-in for a network with shared input and output buffers."""

    def __init__(self) -> None:
        self._input = 0
        self._output = np.zeros((1, 128), dtype=np.float32)

    def feature(self, img: np.ndarray) -> np.ndarray:
        self._input = int(img[0, 0, 0])
        time.sleep(0.002)  # Let another thread replace the input mid-inference.
        self._output.fill(0.0)
        self._output[0, self._input] = 1.0
        return self._output  # The same buffer every call.


def _run_concurrently(embedder: SFaceEmbedder, images: list[np.ndarray], rounds: int) -> list:
    """Embed each image repeatedly on its own thread, returning (index, vector) pairs."""
    barrier = threading.Barrier(len(images))

    def worker(index: int) -> list:
        barrier.wait(timeout=10)
        return [(index, embedder.embed(images[index]).embedding) for _ in range(rounds)]

    with ThreadPoolExecutor(max_workers=len(images)) as pool:
        return [pair for batch in pool.map(worker, range(len(images))) for pair in batch]


def test_shared_embedder_serializes_inference_and_copies_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each thread must receive the embedding of its own image."""
    monkeypatch.setattr(
        cv2.FaceRecognizerSF, "create", lambda *_args, **_kwargs: _SharedBufferNet()
    )
    model_file = tmp_path / "fake.onnx"
    model_file.touch()
    embedder = SFaceEmbedder(model_path=model_file)
    images = [np.full((112, 112, 3), i, dtype=np.uint8) for i in range(4)]

    results = _run_concurrently(embedder, images, rounds=25)

    wrong = [index for index, vector in results if int(np.argmax(vector)) != index]
    assert len(results) == 100
    assert not wrong, f"{len(wrong)}/{len(results)} calls returned another call's embedding"


@pytest.mark.skipif(not SFACE_FP32_PATH.exists(), reason="SFace FP32 weights not downloaded")
def test_shared_sface_model_matches_single_thread_results() -> None:
    """With the real model, concurrent outputs must equal single-thread outputs."""
    embedder = SFaceEmbedder(model_path=SFACE_FP32_PATH)
    rng = np.random.default_rng(0)
    images = [
        cv2.resize(
            rng.integers(0, 256, (14, 14, 3), dtype=np.uint8),
            (112, 112),
            interpolation=cv2.INTER_CUBIC,
        )
        for _ in range(2)
    ]
    expected = [embedder.embed(img).embedding for img in images]

    results = _run_concurrently(embedder, images, rounds=50)

    worst = min(float(np.dot(vector, expected[index])) for index, vector in results)
    assert len(results) == 100
    assert worst > 0.999, f"concurrent inference diverged, worst cosine {worst:.3f}"
