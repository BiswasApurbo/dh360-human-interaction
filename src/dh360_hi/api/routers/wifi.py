"""Wi-Fi setup for the robot's own touchscreen.

These routes work before the robot has any network, so they carry no login. Instead
they answer only the browser running on the robot itself: the backend also listens on
the local network and is published through the tunnel, and neither may reach them.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from dh360_hi.edge.wifi import WifiManager, WifiUnavailableError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_LOCAL_ADDRESSES = {"127.0.0.1", "::1"}
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
# A tunnel or proxy also connects from this machine, but it says whom it speaks for.
_PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip")

_manager = WifiManager()


def get_wifi_manager() -> WifiManager:
    return _manager


def require_robot_screen(request: Request) -> None:
    client = request.client.host if request.client else ""
    if (
        client not in _LOCAL_ADDRESSES
        or request.url.hostname not in _LOCAL_HOSTS
        or any(header in request.headers for header in _PROXY_HEADERS)
        # Another web page cannot add this header without the browser asking first.
        or (request.method != "GET" and request.headers.get("x-kiosk") != "1")
    ):
        raise HTTPException(status_code=403, detail="Only available on the robot screen")


router = APIRouter(prefix="/kiosk", tags=["Kiosk"])
_screen_only = [Depends(require_robot_screen)]


class WifiConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ssid: str = Field(..., min_length=1, max_length=32)
    password: str = Field(default="", max_length=63, repr=False)

    @field_validator("password")
    @classmethod
    def long_enough(cls, value: str) -> str:
        if value and len(value) < 8:
            raise ValueError("A Wi-Fi password has at least 8 characters")
        return value


@router.get("/wifi.js", include_in_schema=False)
def serve_wifi_script() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "kiosk_wifi.js",
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.get("/wifi", dependencies=_screen_only)
def wifi_status(manager: WifiManager = Depends(get_wifi_manager)) -> dict[str, object]:
    try:
        return manager.status()
    except WifiUnavailableError:
        raise HTTPException(status_code=503, detail="Wi-Fi is not available") from None


@router.get("/wifi/networks", dependencies=_screen_only)
def wifi_networks(manager: WifiManager = Depends(get_wifi_manager)) -> dict[str, object]:
    try:
        return {"networks": [asdict(network) for network in manager.scan()]}
    except WifiUnavailableError:
        raise HTTPException(status_code=503, detail="Wi-Fi is not available") from None


@router.post("/wifi/connect", dependencies=_screen_only)
def wifi_connect(
    payload: WifiConnectRequest, manager: WifiManager = Depends(get_wifi_manager)
) -> dict[str, str]:
    try:
        return {"result": manager.connect(payload.ssid, payload.password)}
    except WifiUnavailableError:
        raise HTTPException(status_code=503, detail="Wi-Fi is not available") from None
