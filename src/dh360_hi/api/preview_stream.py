"""Limits shared by the live camera previews.

Previews leave the robot over a slow uplink, so they are paced by what the browser
confirms (see preview_flow), a viewer's older stream is ended when it opens a new one,
and a stream whose receiver stops reading is closed. Capture and recognition always
use the full camera frame.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, cast

from fastapi.responses import StreamingResponse
from starlette.types import Message, Send

from dh360_hi.api.preview_flow import PreviewFlow
from dh360_hi.contracts.errors import EntityNotFoundError

logger = logging.getLogger(__name__)

# Across enrollment and authorization together: they share one uplink.
PREVIEW_STREAM_MAX_VIEWERS = 2
PREVIEW_STREAM_SEND_TIMEOUT_SECONDS = 5.0


def _viewers(app: Any) -> list[PreviewFlow]:
    return cast(list[PreviewFlow], getattr(app.state, "preview_viewers", []))


def register_viewer(app: Any, viewer_id: str) -> PreviewFlow:
    """Admit a preview viewer, replacing its own older stream and any beyond the cap."""
    active = [v for v in _viewers(app) if not v.replaced]
    for old in active:
        if old.viewer_id == viewer_id:
            old.replaced = True
    active = [v for v in active if not v.replaced]
    for old in active[: max(0, len(active) - PREVIEW_STREAM_MAX_VIEWERS + 1)]:
        old.replaced = True
    viewer = PreviewFlow(viewer_id)
    app.state.preview_viewers = [v for v in active if not v.replaced] + [viewer]
    return viewer


def find_viewer(app: Any, viewer_id: str) -> PreviewFlow:
    flow = next((v for v in _viewers(app) if v.viewer_id == viewer_id), None)
    if flow is None:
        raise EntityNotFoundError("preview_viewer", viewer_id)
    return flow


def log_browser_report(flow: PreviewFlow, label: str, report: dict[str, Any]) -> None:
    """What the operator's browser really received; numbers only."""
    if report.get("fps") is None:
        return
    # Warning level so the delivered frame rate reaches the robot journal.
    logger.warning(
        "Browser preview (%s): fps=%.1f shown_fps=%s kB/s=%s age_ms=%s max_gap_ms=%s "
        "connections=%s tier=%d",
        label,
        report["fps"],
        report.get("shown_fps"),
        report.get("kbps"),
        report.get("age_ms"),
        report.get("gap_ms"),
        report.get("conns"),
        flow.tier_index,
    )


class PreviewStreamingResponse(StreamingResponse):
    """Close a stream whose receiver has stopped reading instead of waiting forever."""

    async def stream_response(self, send: Send) -> None:
        async def bounded_send(message: Message) -> None:
            await asyncio.wait_for(send(message), PREVIEW_STREAM_SEND_TIMEOUT_SECONDS)

        try:
            await super().stream_response(bounded_send)
        except TimeoutError:
            logger.warning("Closed a camera preview stream that stopped accepting frames")
