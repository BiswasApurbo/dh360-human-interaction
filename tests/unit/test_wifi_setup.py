"""On-screen Wi-Fi setup: reading nmcli, failing safely and staying on the robot."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Sequence

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dh360_hi.api.routers.wifi import get_wifi_manager, router
from dh360_hi.edge.wifi import WifiManager, WifiUnavailableError, _NmcliActivation

SECRET = "correct-horse-battery"


class FakeActivation:
    def __init__(self, nmcli: FakeNmcli, profile: str) -> None:
        self.nmcli = nmcli
        nmcli.calls.append(("activate", profile))
        if not nmcli.connect_error:
            nmcli.attempted = profile

    def error(self) -> str | None:
        return self.nmcli.connect_error or None

    def stop(self) -> None:
        self.nmcli.calls.append(("stop",))


class FakeNmcli:
    def __init__(self, connect_error: str = "", rejects: bool = False) -> None:
        self.connect_error = connect_error
        # The router refuses the password and NetworkManager asks for another.
        self.rejects = rejects
        self.attempted = ""
        self.profiles = {"old-id": "Home"}
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
        args = tuple(args)
        self.calls.append(args)
        out, code, err = "", 0, ""
        if args[-2:] == ("connection", "show") and "UUID,TYPE" in args:
            out = "".join(f"{uuid}:802-11-wireless\n" for uuid in self.profiles)
        elif args[-1] == "--active" and "UUID,TYPE,STATE" in args:
            if self.attempted:
                state = "activating" if self.rejects else "activated"
                out = f"{self.attempted}:802-11-wireless:{state}\n"
        elif args[-1] == "--active":
            out = "old-id:802-11-wireless\n"
        elif args[1:4] == ("-f", "UUID", "connection"):
            out = "".join(f"{uuid}\n" for uuid in self.profiles)
        elif "802-11-wireless.ssid" in args:
            out = f"802-11-wireless.ssid:{self.profiles[args[-1]]}\n"
        elif "TYPE,STATE" in args:
            state = "connected (site only)"
            if self.rejects and self.attempted:
                state = "connecting (need authentication)"
            out = f"wifi:{state}\nloopback:connected (externally)\n"
        elif "IN-USE,SSID" in args:
            out = "*:Home\n :Cafe\n"
        elif "SECURITY,SSID" in args:
            out = "WPA2:Cafe\nWPA3:New Standard\n"
        elif "IN-USE,SIGNAL,SECURITY,SSID" in args:
            out = (
                " :40:WPA2:Home\n*:70:WPA2:Home\n :90::Open Net\n"
                " :55:WPA2 802.1X:Campus\n :80:WPA2:Lab\\:2\n :99:WPA2:\n"
            )
        elif "add" in args:
            self.profiles["new-id"] = args[args.index("ssid") + 1]
        elif "down" in args:
            self.attempted = ""
        elif "delete" in args:
            del self.profiles[args[-1]]
        return subprocess.CompletedProcess(args, code, out, err)


def _manager(nmcli, fake: FakeNmcli | None = None) -> WifiManager:
    fake = fake or nmcli
    return WifiManager(
        nmcli, sleep=lambda _seconds: None, activate=lambda p: FakeActivation(fake, p)
    )


def test_scan_lists_each_name_once_with_the_current_one_first() -> None:
    networks = _manager(FakeNmcli()).scan()
    assert [n.ssid for n in networks] == ["Home", "Open Net", "Lab:2", "Campus"]
    home, open_net, _, campus = networks
    assert (home.active, home.saved, home.signal) == (True, True, 70)
    assert not open_net.secured
    assert not campus.supported


def test_successful_connection_keeps_the_new_profile() -> None:
    nmcli = FakeNmcli()
    assert _manager(nmcli).connect("Cafe", SECRET) == "ok"
    assert set(nmcli.profiles) == {"old-id", "new-id"}


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        ("Error: Secrets were required, but not provided.", "wrong_password"),
        ("Error: No network with SSID 'Cafe' found.", "not_found"),
        ("Error: 802-11-wireless-security.key-mgmt: property is missing.", "failed"),
        ("Error: Not authorized to control networking.", "not_permitted"),
        ("Error: something else", "failed"),
    ],
)
def test_failure_removes_the_new_profile_and_returns_to_the_old_wifi(error, reason) -> None:
    nmcli = FakeNmcli(error)
    assert _manager(nmcli).connect("Cafe", SECRET) == reason
    assert set(nmcli.profiles) == {"old-id"}
    assert nmcli.calls[-1][-3:] == ("up", "uuid", "old-id")


def test_a_rejected_password_is_cancelled_without_waiting_for_the_system_dialog() -> None:
    nmcli = FakeNmcli(rejects=True)
    pauses: list[float] = []
    manager = WifiManager(nmcli, pauses.append, lambda p: FakeActivation(nmcli, p))
    assert manager.connect("Cafe", SECRET) == "wrong_password"
    assert sum(pauses) < 2
    assert set(nmcli.profiles) == {"old-id"}
    # The attempt is removed before nmcli is ended, so its question is never passed on.
    assert nmcli.calls[-3:] == [
        ("connection", "delete", "uuid", "new-id"),
        ("stop",),
        ("-w", "0", "connection", "up", "uuid", "old-id"),
    ]


def test_a_new_profile_is_automatic_only_once_it_has_connected() -> None:
    nmcli = FakeNmcli()
    assert _manager(nmcli).connect("Cafe", SECRET) == "ok"
    added = next(call for call in nmcli.calls if "add" in call)
    assert added[added.index("connection.autoconnect") + 1] == "no"
    modify = ("connection", "modify", "uuid", "new-id", "connection.autoconnect", "yes")
    assert modify in nmcli.calls

    refused = FakeNmcli(rejects=True)
    _manager(refused).connect("Cafe", SECRET)
    assert not any("modify" in call for call in refused.calls)


def test_a_rejected_saved_password_stops_that_profile_but_keeps_it() -> None:
    nmcli = FakeNmcli(rejects=True)
    nmcli.profiles["cafe-id"] = "Cafe"
    assert _manager(nmcli).connect("Cafe") == "wrong_password"
    assert ("-w", "0", "connection", "down", "uuid", "cafe-id") in nmcli.calls
    assert "cafe-id" in nmcli.profiles


def test_a_passing_password_request_is_not_a_rejection() -> None:
    nmcli = FakeNmcli()
    polls = iter(["activating", "activating", "activated"])
    requests = iter(["connecting (need authentication)", "connecting (configuring)"])

    def runner(args, timeout):
        if args[-1] == "--active" and "UUID,TYPE,STATE" in args:
            row = f"new-id:802-11-wireless:{next(polls)}\n"
            return subprocess.CompletedProcess(args, 0, row, "")
        if "TYPE,STATE" in args and args[-1] == "device":
            return subprocess.CompletedProcess(args, 0, f"wifi:{next(requests)}\n", "")
        return nmcli(args, timeout)

    assert _manager(runner, nmcli).connect("Cafe", SECRET) == "ok"


@pytest.mark.parametrize(("ssid", "kind"), [("Cafe", "wpa-psk"), ("New Standard", "sae")])
def test_the_profile_names_its_security_type(ssid, kind) -> None:
    nmcli = FakeNmcli()
    _manager(nmcli).connect(ssid, SECRET)
    added = next(call for call in nmcli.calls if "add" in call)
    assert added[added.index("wifi-sec.key-mgmt") + 1] == kind


def test_a_new_password_replaces_the_old_profile_for_that_name() -> None:
    nmcli = FakeNmcli()
    nmcli.profiles["stale-id"] = "Cafe"
    assert _manager(nmcli).connect("Cafe", SECRET) == "ok"
    assert set(nmcli.profiles) == {"old-id", "new-id"}


def test_the_old_profile_coming_back_does_not_make_a_wrong_password_right() -> None:
    nmcli = FakeNmcli()
    nmcli.profiles["stale-id"] = "Cafe"

    def reconnects_with_the_old_profile(args, timeout):
        if args[-1] == "--active" and "UUID,TYPE,STATE" in args:
            return subprocess.CompletedProcess(args, 0, "stale-id:802-11-wireless:activated\n", "")
        return nmcli(args, timeout)

    assert _manager(reconnects_with_the_old_profile, nmcli).connect("Cafe", SECRET) == "failed"
    assert set(nmcli.profiles) == {"old-id", "stale-id"}


def test_nmcli_keeps_waiting_for_an_answer_until_it_is_ended(monkeypatch) -> None:
    real = subprocess.Popen
    # Stands in for nmcli at its password question: it reads, and nothing is written.
    waiting = ["/bin/sh", "-c", "read answer; exit 4"]
    monkeypatch.setattr(subprocess, "Popen", lambda _args, **kwargs: real(waiting, **kwargs))
    activation = _NmcliActivation("some-id")
    time.sleep(0.2)
    assert activation.error() is None
    assert activation._process.poll() is None
    activation.stop()
    assert activation._process.poll() is not None


def test_saved_network_reconnects_without_a_password() -> None:
    nmcli = FakeNmcli()
    assert _manager(nmcli).connect("Home") == "ok"
    assert ("activate", "old-id") in nmcli.calls


def test_a_timeout_never_repeats_the_password() -> None:
    def slow(args, timeout):
        raise subprocess.TimeoutExpired(["nmcli", "password", SECRET], timeout)

    with pytest.raises(WifiUnavailableError) as caught:
        WifiManager(slow).status()
    assert SECRET not in str(caught.value)


def _client(address: str, base_url: str) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    manager = _manager(FakeNmcli())
    app.dependency_overrides[get_wifi_manager] = lambda: manager
    return TestClient(app, base_url=base_url, client=(address, 5000))


def test_the_robot_screen_can_read_and_connect() -> None:
    screen = _client("127.0.0.1", "http://127.0.0.1:8000")
    first = screen.get("/kiosk/wifi").json()
    assert first == {"connected": True, "ssid": "Home", "attempt": 0, "result": None}
    assert screen.get("/kiosk/wifi/networks").status_code == 200
    reply = screen.post(
        "/kiosk/wifi/connect",
        json={"ssid": "Cafe", "password": SECRET},
        headers={"X-Kiosk": "1"},
    )
    assert reply.json() == {"result": "started", "attempt": 1}
    for _ in range(200):
        state = screen.get("/kiosk/wifi").json()
        if state["result"]:
            break
        time.sleep(0.01)
    assert (state["attempt"], state["result"]) == (1, "ok")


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
