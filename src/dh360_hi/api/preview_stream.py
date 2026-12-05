"""Limits shared by the live camera previews.

Previews leave the robot over a slow uplink, so they are kept small, a viewer's older
stream is ended when it opens a new one, and a stream whose receiver stops reading is
closed. Capture and recognition always use the full camera frame.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi.responses import StreamingResponse
from starlette.types import Message, Send

logger = logging.getLogger(__name__)

PREVIEW_STREAM_WIDTH = 400
PREVIEW_STREAM_QUALITY = 50
PREVIEW_STREAM_MAX_FPS = 12.0
# Across enrollment and authorization together: they share one uplink.
PREVIEW_STREAM_MAX_VIEWERS = 2
PREVIEW_STREAM_SEND_TIMEOUT_SECONDS = 5.0


class PreviewViewer:
    def __init__(self, viewer_id: str) -> None:
        self.viewer_id = viewer_id
        self.replaced = False


def register_viewer(app: Any, viewer_id: str) -> PreviewViewer:
    """Admit a preview viewer, replacing its own older stream and any beyond the cap."""
    viewers: list[PreviewViewer] = getattr(app.state, "preview_viewers", [])
    active = [v for v in viewers if not v.replaced]
    for old in active:
        if old.viewer_id == viewer_id:
            old.replaced = True
    active = [v for v in active if not v.replaced]
    for old in active[: max(0, len(active) - PREVIEW_STREAM_MAX_VIEWERS + 1)]:
        old.replaced = True
    viewer = PreviewViewer(viewer_id)
    app.state.preview_viewers = [v for v in active if not v.replaced] + [viewer]
    return viewer


class PreviewStreamingResponse(StreamingResponse):
    """Close a stream whose receiver has stopped reading instead of waiting forever."""

    async def stream_response(self, send: Send) -> None:
        async def bounded_send(message: Message) -> None:
            await asyncio.wait_for(send(message), PREVIEW_STREAM_SEND_TIMEOUT_SECONDS)

        try:
            await super().stream_response(bounded_send)
        except TimeoutError:
            logger.warning("Closed a camera preview stream that stopped accepting frames")
