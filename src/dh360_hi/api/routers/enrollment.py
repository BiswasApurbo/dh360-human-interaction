"""Operator-controlled server-side camera enrollment endpoints.

Exposes the lifecycle of a camera face-enrollment session that runs entirely on the
server: the operator opens a capture source, advances it one frame at a time, then
commits or cancels. No biometric image data is accepted over HTTP; only session
lifecycle commands are exchanged.

The HTTP request cannot select a capture source: sessions always capture through the
server-configured camera FrameSource.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any, Literal, cast

import cv2
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict
from starlette.types import Message, Send

from dh360_hi.api.preview_flow import PreviewFlow, PreviewTier
from dh360_hi.api.security import (
    OperatorPrincipal,
    OperatorScope,
    require_scope,
)
from dh360_hi.application.service import HumanInteractionService
from dh360_hi.backend.models import ConsentStatus
from dh360_hi.contracts.errors import (
    ConflictAppError,
    EntityNotFoundError,
)
from dh360_hi.vision.frame import FrameSource, WebcamFrameSource

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/persons", tags=["enrollment"])
_enrollment_manage = Depends(require_scope(OperatorScope.ENROLLMENT_MANAGE))


class EnrollmentStartRequest(BaseModel):
    """Strict request body for starting a server-side enrollment session.

    The body intentionally carries no capture-source selection: HTTP clients cannot
    choose a camera, video file, or synthetic source. Synthetic and video frame
    sources remain internal test-only helpers.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["add_samples", "replace"] = "add_samples"
    auto_capture: bool = False


def _redact_progress(resp: dict[str, Any], operator: OperatorPrincipal) -> dict[str, Any]:
    """Hide conflicting identity details from operators lacking PERSONS_READ."""
    if resp.get("last_rejection_reason") == "identity_conflict":
        resp["error_code"] = "DUPLICATE_FACE"
    if operator.has_scope(OperatorScope.PERSONS_READ):
        return resp
    if resp.get("last_rejection_reason") in ("identity_conflict", "uncertain_identity"):
        resp["last_rejection_details"] = (
            "Potential duplicate identity detected. This face appears to match an existing "
            "registered person. Enrollment has been paused pending identity verification."
        )
    resp["conflict_person_id"] = None
    resp["conflict_display_name"] = None
    resp["conflict_similarity"] = None
    return resp


def _capture_response(
    progress: dict[str, Any], capture: dict[str, Any], operator: OperatorPrincipal
) -> dict[str, Any]:
    """Progress of a robot-side capture run, including its outcome."""
    resp = _redact_progress(progress, operator)
    if not operator.has_scope(OperatorScope.PERSONS_READ):
        capture = {**capture, "conflict_display_name": None}
        if capture.get("error_code"):
            capture["error"] = (
                "Potential duplicate identity detected. Enrollment has been blocked "
                "pending identity verification."
            )
    resp["capture"] = capture
    return resp


def _get_service(request: Request) -> HumanInteractionService:
    service = cast(
        HumanInteractionService | None,
        getattr(request.app.state, "service", None),
    )
    if service is None:
        raise HTTPException(status_code=503, detail="Application service is not initialized")
    return service


def _require_person(
    service: HumanInteractionService,
    person_id: str,
    tenant_id: str | None = None,
) -> None:
    """Raise the standard 404 contract when the target person does not exist or tenant mismatches."""
    profile = service.get_person(person_id)
    if profile is None:
        raise EntityNotFoundError("person", person_id)
    # Same rule as the persons router: a tenant-scoped request must match exactly, so
    # records with no tenant are not reachable from any tenant.
    if tenant_id and getattr(profile, "tenant_id", None) != tenant_id:
        raise EntityNotFoundError("person", person_id)
    consent = getattr(profile, "consent_status", ConsentStatus.GRANTED)
    if consent != ConsentStatus.GRANTED:
        raise ConflictAppError("Biometric enrollment requires explicit granted consent.")


def _require_active_session(
    service: HumanInteractionService,
    person_id: str,
    tenant_id: str | None = None,
) -> None:
    """Raise the standard 404 contract when no active session matches the person or tenant mismatches."""
    progress = service.get_enrollment_progress()
    if progress is None or progress.person_id != person_id:
        raise EntityNotFoundError("enrollment_session", person_id)
    if tenant_id:
        profile = service.get_person(person_id)
        if profile is None or getattr(profile, "tenant_id", None) != tenant_id:
            raise EntityNotFoundError("enrollment_session", person_id)


@router.post(
    "/{person_id}/enrollment/sessions",
    status_code=status.HTTP_201_CREATED,
)
def start_enrollment_session(
    person_id: str,
    payload: EnrollmentStartRequest,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Open a server-side capture source and start an enrollment session for a person."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_person(service, person_id, tenant_id=tenant_id)
    if not payload.auto_capture:
        current = service.get_enrollment_progress()
        if current is not None:
            if current.person_id == person_id:
                service.cancel_enrollment("Restarting enrollment session")
            else:
                raise ConflictAppError("An enrollment session is already active for another person")
    runtime = getattr(service, "runtime", None)
    capture: FrameSource | None = None
    if runtime is None or not getattr(runtime, "is_running", False):
        capture = WebcamFrameSource(camera_index=service.config.camera_index)
    start = service.start_enrollment_capture if payload.auto_capture else service.start_enrollment
    progress = start(person_id=person_id, mode=payload.mode, capture_source=capture)
    return progress.to_dict()


@router.get("/{person_id}/enrollment/sessions")
def get_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Return the current progress of the active enrollment session for a person.

    For a robot-side capture this is the only request the dashboard repeats, and it
    keeps answering with the outcome after the session has finished.
    """
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    if tenant_id:
        profile = service.get_person(person_id)
        if profile is None or getattr(profile, "tenant_id", None) != tenant_id:
            raise EntityNotFoundError("enrollment_session", person_id)
    run = service.get_enrollment_capture(person_id)
    if run is not None:
        return _capture_response(run[0].to_dict(), run[1], _operator)
    _require_active_session(service, person_id, tenant_id=tenant_id)
    progress = service.get_enrollment_progress()
    if progress is None or progress.person_id != person_id:
        raise EntityNotFoundError("enrollment_session", person_id)
    return _redact_progress(progress.to_dict(), _operator)


@router.get("/{person_id}/enrollment/sessions/preview")
def get_enrollment_preview_frame(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> Response:
    """Return the latest server camera frame as a JPEG preview for an enrollment session."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_person(service, person_id, tenant_id=tenant_id)
    frame_getter = getattr(service, "get_latest_camera_frame", None) or getattr(
        service, "get_latest_enrollment_frame", None
    )
    frame = frame_getter() if callable(frame_getter) else None
    if frame is None or getattr(frame, "image", None) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No preview frame available for enrollment session",
        )

    img = frame.image.copy()
    h, w = img.shape[:2]
    target_w = 480
    if w != target_w:
        target_h = int(h * (target_w / w))
        img = cv2.resize(img, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        sx = target_w / w
        sy = target_h / h
    else:
        sx = 1.0
        sy = 1.0

    # Draw face detection bounding box and HUD guide if detected
    progress = service.get_enrollment_progress()
    if progress is not None and progress.face_detected and progress.face_bbox:
        try:
            bx, by, bw, bh = progress.face_bbox
            rx = int(bx * sx)
            ry = int(by * sy)
            rw = int(bw * sx)
            rh = int(bh * sy)

            # High-tech cybernetic corner brackets
            corner_len = max(10, int(min(rw, rh) * 0.18))
            color = (248, 189, 56)  # High-visibility sky blue (BGR)
            thickness = 2

            # Corners
            cv2.line(img, (rx, ry), (rx + corner_len, ry), color, thickness)
            cv2.line(img, (rx, ry), (rx, ry + corner_len), color, thickness)
            cv2.line(img, (rx + rw, ry), (rx + rw - corner_len, ry), color, thickness)
            cv2.line(img, (rx + rw, ry), (rx + rw, ry + corner_len), color, thickness)
            cv2.line(img, (rx, ry + rh), (rx + corner_len, ry + rh), color, thickness)
            cv2.line(img, (rx, ry + rh), (rx, ry + rh - corner_len), color, thickness)
            cv2.line(img, (rx + rw, ry + rh), (rx + rw - corner_len, ry + rh), color, thickness)
            cv2.line(img, (rx + rw, ry + rh), (rx + rw, ry + rh - corner_len), color, thickness)

            # Stage tag badge
            stage = (progress.current_direction or "front").upper()
            tag = f"FACE DETECTED [{stage}]"
            cv2.putText(
                img,
                tag,
                (rx + 4, max(18, ry - 6)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                color,
                1,
                cv2.LINE_AA,
            )
        except Exception:
            pass

    frame_id = getattr(frame, "frame_id", -1)
    frame_ts = getattr(frame, "timestamp", time.time())
    frame_age_ms = max(0.0, (time.time() - frame_ts) * 1000)

    success, encoded = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 60])
    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to encode preview frame",
        )
    return Response(
        content=encoded.tobytes(),
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "X-Frame-ID": str(frame_id),
            "X-Capture-Timestamp": f"{frame_ts:.3f}",
            "X-Frame-Age-Ms": f"{frame_age_ms:.1f}",
        },
    )


# The preview leaves the robot over a slow uplink, so it is kept small and paced by
# what the browser confirms (see preview_flow). Capture and recognition still use the
# full camera frame.
PREVIEW_STREAM_MAX_VIEWERS = 2
# A stream ends this long after its enrollment session is gone, and is dropped when
# the other side stops accepting data, so abandoned viewers do not pile up.
PREVIEW_STREAM_IDLE_SECONDS = 10.0
PREVIEW_STREAM_SEND_TIMEOUT_SECONDS = 5.0


def _viewers(app: Any) -> list[PreviewFlow]:
    return cast(list[PreviewFlow], getattr(app.state, "preview_viewers", []))


def _register_viewer(app: Any, viewer_id: str) -> PreviewFlow:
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


class _PreviewStreamingResponse(StreamingResponse):
    """Close a stream whose receiver has stopped reading instead of waiting forever."""

    async def stream_response(self, send: Send) -> None:
        async def bounded_send(message: Message) -> None:
            await asyncio.wait_for(send(message), PREVIEW_STREAM_SEND_TIMEOUT_SECONDS)

        try:
            await super().stream_response(bounded_send)
        except TimeoutError:
            logger.warning("Closed a camera preview stream that stopped accepting frames")


def _preview_jpeg(frame: Any, progress: Any, tier: PreviewTier) -> bytes | None:
    """Downscaled JPEG of a camera frame with the face guide drawn on it."""
    height, width = frame.image.shape[:2]
    scale = tier.width / width
    img = cv2.resize(
        frame.image,
        (tier.width, int(height * scale)),
        interpolation=cv2.INTER_LINEAR,
    )
    if progress is not None and progress.face_detected and progress.face_bbox:
        bx, by, bw, bh = progress.face_bbox
        x, y = int(bx * scale), int(by * scale)
        right, bottom = x + int(bw * scale), y + int(bh * scale)
        corner = max(10, int(min(right - x, bottom - y) * 0.18))
        color = (248, 189, 56)  # High-visibility sky blue (BGR)
        for cx, dx in ((x, corner), (right, -corner)):
            for cy, dy in ((y, corner), (bottom, -corner)):
                cv2.line(img, (cx, cy), (cx + dx, cy), color, 2)
                cv2.line(img, (cx, cy), (cx, cy + dy), color, 2)
        stage = (progress.current_direction or "front").upper()
        cv2.putText(
            img,
            f"FACE DETECTED [{stage}]",
            (x + 4, max(18, y - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45 * tier.width / 400,
            color,
            1,
            cv2.LINE_AA,
        )
    success, encoded = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, tier.quality])
    return encoded.tobytes() if success else None


@router.get("/{person_id}/enrollment/sessions/stream")
async def stream_enrollment_preview(
    person_id: str,
    request: Request,
    viewer: str | None = None,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> StreamingResponse:
    """Stream the newest server camera frames as multipart/x-mixed-replace JPEG."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_person(service, person_id, tenant_id=tenant_id)
    flow = _register_viewer(request.app, f"{person_id}:{viewer or ''}")

    async def frame_generator() -> AsyncIterator[bytes]:
        last_frame_id = -1
        next_send = 0.0
        last_session = time.monotonic()
        opened, frames, sent_bytes = last_session, 0, 0
        try:
            while not flow.replaced and not flow.is_silent():
                if await request.is_disconnected():
                    break
                now = time.monotonic()
                progress = service.get_enrollment_progress()
                if progress is not None and progress.person_id == person_id:
                    last_session = now
                elif now - last_session > PREVIEW_STREAM_IDLE_SECONDS:
                    break
                # The frame is picked only once it can leave, so it is never stale.
                due = now >= next_send and flow.can_send()
                frame = service.get_latest_camera_frame() if due else None
                if (
                    frame is None
                    or getattr(frame, "image", None) is None
                    or frame.frame_id == last_frame_id
                ):
                    await asyncio.sleep(0.01)
                    continue
                last_frame_id = frame.frame_id
                tier = flow.tier
                next_send = now + 1.0 / tier.fps
                jpeg = _preview_jpeg(frame, progress, tier)
                if jpeg is None:
                    continue
                captured = getattr(frame, "timestamp", time.time())
                header = (
                    f"--frame\r\n"
                    f"Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n"
                    f"X-Seq: {flow.sent()}\r\n"
                    f"X-Frame-ID: {frame.frame_id}\r\n"
                    f"X-Capture-Timestamp: {captured:.3f}\r\n"
                    f"X-Frame-Age-Ms: {max(0.0, (time.time() - captured) * 1000):.1f}\r\n\r\n"
                ).encode("ascii")
                yield header + jpeg + b"\r\n"
                frames += 1
                sent_bytes += len(jpeg)
        except asyncio.CancelledError:
            pass
        finally:
            # Warning level so the delivered frame rate reaches the robot journal.
            seconds = max(0.001, time.monotonic() - opened)
            logger.warning(
                "Camera preview ended: frames=%d duration=%.1fs fps=%.1f kB/s=%.0f "
                "tier=%d max_in_flight=%d replaced=%s silent=%s",
                frames,
                seconds,
                frames / seconds,
                sent_bytes / seconds / 1000,
                flow.tier_index,
                flow.max_in_flight,
                flow.replaced,
                flow.is_silent(),
            )

    return _PreviewStreamingResponse(
        frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{person_id}/enrollment/sessions/preview-ack")
def confirm_preview_frame(
    person_id: str,
    request: Request,
    viewer: str,
    seq: int,
    pv_fps: float | None = None,
    pv_shown_fps: float | None = None,
    pv_kbps: float | None = None,
    pv_age_ms: float | None = None,
    pv_gap_ms: float | None = None,
    pv_conns: int | None = None,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, bool]:
    """The browser received preview frame `seq`; allow newer frames to follow."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_person(service, person_id, tenant_id=tenant_id)
    viewer_id = f"{person_id}:{viewer}"
    flow = next((v for v in _viewers(request.app) if v.viewer_id == viewer_id), None)
    if flow is None:
        raise EntityNotFoundError("preview_viewer", viewer)
    flow.confirm(seq)
    if pv_fps is not None:
        # What the operator's browser really received; numbers only.
        logger.warning(
            "Browser preview: fps=%.1f shown_fps=%s kB/s=%s age_ms=%s max_gap_ms=%s "
            "connections=%s tier=%d",
            pv_fps,
            pv_shown_fps,
            pv_kbps,
            pv_age_ms,
            pv_gap_ms,
            pv_conns,
            flow.tier_index,
        )
    return {"ok": True}


@router.post("/{person_id}/enrollment/sessions/step")
def step_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Capture and process exactly one server-side camera frame for the active session."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_active_session(service, person_id, tenant_id=tenant_id)
    return _redact_progress(service.step_enrollment().to_dict(), _operator)


@router.post("/{person_id}/enrollment/sessions/pause")
def pause_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Pause the robot-side capture loop, keeping the samples accepted so far."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_active_session(service, person_id, tenant_id=tenant_id)
    return _redact_progress(service.pause_enrollment_capture().to_dict(), _operator)


@router.post("/{person_id}/enrollment/sessions/resume")
def resume_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Resume an in-progress enrollment session after operator review."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_active_session(service, person_id, tenant_id=tenant_id)
    progress = service.resume_enrollment()
    resp = progress.to_dict()
    if not _operator.has_scope(OperatorScope.PERSONS_READ):
        resp["conflict_person_id"] = None
        resp["conflict_display_name"] = None
        resp["conflict_similarity"] = None
    return resp


@router.post("/{person_id}/enrollment/sessions/commit")
def commit_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Transactionally persist collected samples within a safe person-mutation barrier."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_active_session(service, person_id, tenant_id=tenant_id)
    try:
        result = service.commit_enrollment()
    except ConflictAppError as exc:
        if not _operator.has_scope(OperatorScope.PERSONS_READ):
            raise ConflictAppError(
                "Potential duplicate identity detected. This face appears to match an existing "
                "registered person. Enrollment has been blocked pending identity verification.",
                details={"error_code": exc.details.get("error_code")},
            ) from exc
        raise
    return result.to_dict()


@router.delete(
    "/enrollment/sessions/current",
    status_code=status.HTTP_200_OK,
)
def cancel_any_enrollment_session(
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Force cancel any active enrollment session, regardless of person_id."""
    service = _get_service(request)
    progress = service.get_enrollment_progress()
    if progress is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active enrollment session to cancel",
        )
    service.cancel_enrollment("Cancelled via generic API cleanup")
    return {"cancelled": True, "person_id": progress.person_id}


@router.post("/{person_id}/enrollment/sessions/cancel")
def cancel_enrollment_session(
    person_id: str,
    request: Request,
    _operator: OperatorPrincipal = _enrollment_manage,
) -> dict[str, Any]:
    """Cancel the active enrollment session without persisting any samples."""
    service = _get_service(request)
    tenant_id = request.headers.get("X-Tenant-ID")
    _require_active_session(service, person_id, tenant_id=tenant_id)
    service.cancel_enrollment("Cancelled via API")
    return {"cancelled": True, "person_id": person_id}
