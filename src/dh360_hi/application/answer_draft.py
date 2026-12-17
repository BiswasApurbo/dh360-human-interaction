"""An answer prepared during the quiet wait, before the question is known to be over."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from typing import Any

logger = logging.getLogger(__name__)


class AnswerDraft:
    """Collect the model's answer early, for use if the question turns out complete.

    Nothing is shown or spoken from here. The turn that follows uses the draft only if
    it would have sent the model exactly the same ``key``, and discards it otherwise.
    """

    def __init__(
        self,
        key: tuple[Any, ...],
        write: Callable[[], Iterator[str]],
        on_text: Callable[[str], bool],
    ) -> None:
        """Start writing. ``on_text`` sees the text so far until it returns True."""
        self.key = key
        self._write = write
        self._on_text = on_text
        self._tokens: list[str] = []
        self._error: BaseException | None = None
        self._finished = False
        self._cancelled = threading.Event()
        self._changed = threading.Condition()
        threading.Thread(target=self._run, daemon=True, name="KBCON-AnswerDraft").start()

    def cancel(self) -> None:
        """Stop writing: the speaker carried on."""
        self._cancelled.set()

    def _run(self) -> None:
        text = ""
        notified = False
        try:
            for token in self._write():
                if self._cancelled.is_set():
                    break
                with self._changed:
                    self._tokens.append(token)
                    self._changed.notify_all()
                if not notified:
                    text += token
                    notified = self._on_text(text)
            # A one-sentence answer ends with nothing after it to mark the sentence.
            if not notified and text and not self._cancelled.is_set():
                self._on_text(text.rstrip() + " ")
        except Exception as exc:
            logger.warning("Early answer failed: %s: %s", type(exc).__name__, str(exc)[:200])
            self._error = exc
        finally:
            with self._changed:
                self._finished = True
                self._changed.notify_all()

    def tokens(self) -> Iterator[str]:
        """Yield what has been written, then the rest as it arrives."""
        position = 0
        while True:
            with self._changed:
                while position >= len(self._tokens) and not self._finished:
                    self._changed.wait(0.1)
                fresh = self._tokens[position:]
                finished = self._finished
            yield from fresh
            position += len(fresh)
            if finished and position >= len(self._tokens):
                break
        if self._error is not None:
            raise self._error
