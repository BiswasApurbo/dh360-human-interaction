"""On-screen Wi-Fi setup: reading nmcli, failing safely and staying on the robot."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dh360_hi.api.routers.wifi import get_wifi_manager, router
from dh360_hi.edge.wifi import WifiManager, WifiUnavailableError

SECRET = "correct-horse-battery"


class FakeNmcli:
    def __init__(self, connect_error: str = "") -> None:
        self.connect_error = connect_error
        self.profiles = {"old-id": "Home"}
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        args = tuple(args)
        self.calls.append(args)
        out, code, err = "", 0, ""
        if args[-2:] == ("connection", "show") and "UUID,TYPE" in args:
            out = "".join(f"{uuid}:802-11-wireless\n" for uuid in self.profiles)
        elif args[-1] == "--active":
            out = "old-id:802-11-wireless\n"
        elif args[1:4] == ("-f", "UUID", "connection"):
            out = "".join(f"{uuid}\n" for uuid in self.profiles)
        elif "802-11-wireless.ssid" in args:
            out = f"802-11-wireless.ssid:{self.profiles[args[-1]]}\n"
        elif "TYPE,STATE" in args:
            out = "wifi:connected\nloopback:connected (externally)\n"
        elif "IN-USE,SSID" in args:
            out = "*:Home\n :Cafe\n"
        elif "IN-USE,SIGNAL,SECURITY,SSID" in args:
            out = (
                " :40:WPA2:Home\n*:70:WPA2:Home\n :90::Open Net\n"
                " :55:WPA2 802.1X:Campus\n :80:WPA2:Lab\\:2\n :99:WPA2:\n"
            )
        elif "connect" in args:
            self.profiles["new-id"] = args[args.index("connect") + 1]
            if self.connect_error:
                code, err = 4, self.connect_error
        elif "delete" in args:
            del self.profiles[args[-1]]
        return subprocess.CompletedProcess(args, code, out, err)


def test_scan_lists_each_name_once_with_the_current_one_first() -> None:
    networks = WifiManager(FakeNmcli()).scan()
    assert [n.ssid for n in networks] == ["Home", "Open Net", "Lab:2", "Campus"]
    home, open_net, _, campus = networks
    assert (home.active, home.saved, home.signal) == (True, True, 70)
    assert not open_net.secured
    assert not campus.supported


def test_successful_connection_keeps_the_new_profile() -> None:
    nmcli = FakeNmcli()
    assert WifiManager(nmcli).connect("Cafe", SECRET) == "ok"
    assert set(nmcli.profiles) == {"old-id", "new-id"}


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("Error: Secrets were required, but not provided.", "wrong_password"),
        ("Error: No network with SSID 'Cafe' found.", "not_found"),
        ("Error: Not authorized to control networking.", "not_permitted"),
        ("Error: something else", "failed"),
    ],
)
def test_failure_removes_the_new_profile_and_returns_to_the_old_wifi(error, reason) -> None:
    nmcli = FakeNmcli(error)
    assert WifiManager(nmcli).connect("Cafe", SECRET) == reason
    assert set(nmcli.profiles) == {"old-id"}
    assert nmcli.calls[-1][-3:] == ("up", "uuid", "old-id")


def test_saved_network_reconnects_without_a_password() -> None:
    nmcli = FakeNmcli()
    assert WifiManager(nmcli).connect("Home") == "ok"
    assert any(call[-3:] == ("up", "uuid", "old-id") for call in nmcli.calls)


def test_a_timeout_never_repeats_the_password() -> None:
    def slow(args, timeout):
        raise subprocess.TimeoutExpired(["nmcli", "password", SECRET], timeout)

    with pytest.raises(WifiUnavailableError) as caught:
        WifiManager(slow).status()
    assert SECRET not in str(caught.value)


def _client(address: str, base_url: str) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    manager = WifiManager(FakeNmcli())
    app.dependency_overrides[get_wifi_manager] = lambda: manager
    return TestClient(app, base_url=base_url, client=(address, 5000))


def test_the_robot_screen_can_read_and_connect() -> None:
    screen = _client("127.0.0.1", "http://127.0.0.1:8000")
    assert screen.get("/kiosk/wifi").json() == {"connected": True, "ssid": "Home"}
    assert screen.get("/kiosk/wifi/networks").status_code == 200
    reply = screen.post(
        "/kiosk/wifi/connect",
        json={"ssid": "Cafe", "password": SECRET},
        headers={"X-Kiosk": "1"},
    )
    assert reply.json() == {"result": "ok"}


@pytest.mark.parametrize(
    ("address", "base_url", "headers"),
    [
        ("192.168.0.50", "http://192.168.0.97:8000", {}),  # another device on the network
        ("192.168.0.50", "http://127.0.0.1:8000", {}),  # the same, with a forged Host
        ("127.0.0.1", "https://robot.example.ts.net", {}),  # the public tunnel
        ("127.0.0.1", "http://127.0.0.1:8000", {"X-Forwarded-For": "8.8.8.8"}),
    ],
)
def test_nothing_else_can_reach_the_wifi_controls(address, base_url, headers) -> None:
    outsider = _client(address, base_url)
    headers = {"X-Kiosk": "1", **headers}
    assert outsider.get("/kiosk/wifi", headers=headers).status_code == 403
    assert outsider.get("/kiosk/wifi/networks", headers=headers).status_code == 403
    reply = outsider.post("/kiosk/wifi/connect", json={"ssid": "Cafe"}, headers=headers)
    assert reply.status_code == 403


def test_a_post_without_the_screen_header_is_refused() -> None:
    screen = _client("127.0.0.1", "http://127.0.0.1:8000")
    assert screen.post("/kiosk/wifi/connect", json={"ssid": "Cafe"}).status_code == 403
