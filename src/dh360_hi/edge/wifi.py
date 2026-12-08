"""Read and change the robot's Wi-Fi through NetworkManager (``nmcli``).

Used by the on-screen Wi-Fi page. Passwords are handed to ``nmcli`` and never logged.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

logger = logging.getLogger(__name__)

Runner = Callable[[Sequence[str], float], "subprocess.CompletedProcess[str]"]

_CONNECT_WAIT_SECONDS = 30
_RESTORE_WAIT_SECONDS = 20


class WifiUnavailableError(RuntimeError):
    """``nmcli`` is missing or did not answer."""


@dataclass(frozen=True)
class WifiNetwork:
    ssid: str
    signal: int
    secured: bool
    # Networks that need a username (802.1X) cannot be joined from the screen.
    supported: bool
    saved: bool
    active: bool


def _run_nmcli(args: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["nmcli", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env={"LC_ALL": "C.UTF-8", "PATH": "/usr/bin:/bin"},
    )


def _fields(line: str) -> list[str]:
    """Split one line of ``nmcli -t`` output, where ``:`` inside a value is ``\\:``."""
    return [re.sub(r"\\(.)", r"\1", part) for part in re.split(r"(?<!\\):", line)]


class WifiManager:
    def __init__(self, runner: Runner = _run_nmcli) -> None:
        self._runner = runner
        # One change at a time: two overlapping connects would undo each other.
        self._change_lock = threading.Lock()

    def _nmcli(self, *args: str, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
        try:
            return self._runner(args, timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            # The exception text repeats the command line, which may hold a password.
            raise WifiUnavailableError(type(exc).__name__) from None

    def _lines(self, *args: str, timeout: float = 20.0) -> list[list[str]]:
        result = self._nmcli("-t", *args, timeout=timeout)
        if result.returncode != 0:
            raise WifiUnavailableError(f"nmcli exited with {result.returncode}")
        return [_fields(line) for line in result.stdout.splitlines() if line]

    def status(self) -> dict[str, object]:
        """Whether the robot is on a network, and which Wi-Fi it is."""
        connected = False
        ssid: str | None = None
        for row in self._lines("-f", "TYPE,STATE", "device"):
            if len(row) >= 2 and row[0] in ("wifi", "ethernet") and row[1] == "connected":
                connected = True
        for row in self._lines("-f", "IN-USE,SSID", "device", "wifi", "list", "--rescan", "no"):
            if len(row) >= 2 and row[0] == "*":
                ssid = row[1]
        return {"connected": connected, "ssid": ssid}

    def _saved(self) -> dict[str, str]:
        """Map each saved Wi-Fi name (SSID) to the id of its stored profile."""
        saved: dict[str, str] = {}
        for row in self._lines("-f", "UUID,TYPE", "connection", "show"):
            if len(row) < 2 or row[1] != "802-11-wireless":
                continue
            detail = self._lines("-f", "802-11-wireless.ssid", "connection", "show", row[0])
            if detail and len(detail[0]) >= 2:
                saved.setdefault(detail[0][1], row[0])
        return saved

    def scan(self) -> list[WifiNetwork]:
        """Nearby networks, the current one first and then the strongest."""
        saved = self._saved()
        found: dict[str, WifiNetwork] = {}
        rows = self._lines(
            "-f", "IN-USE,SIGNAL,SECURITY,SSID", "device", "wifi", "list", "--rescan", "yes"
        )
        for row in rows:
            if len(row) < 4 or not row[3]:
                continue
            in_use, signal, security, ssid = row[0] == "*", row[1], row[2], row[3]
            network = WifiNetwork(
                ssid=ssid,
                signal=int(signal) if signal.isdigit() else 0,
                secured=security not in ("", "--"),
                supported="802.1X" not in security,
                saved=ssid in saved,
                active=in_use,
            )
            # One name is often broadcast by several access points: show it once.
            best = found.get(ssid)
            if best is None or (network.active, network.signal) > (best.active, best.signal):
                found[ssid] = network
        return sorted(found.values(), key=lambda n: (not n.active, -n.signal, n.ssid))

    def _active_profile(self) -> str | None:
        for row in self._lines("-f", "UUID,TYPE", "connection", "show", "--active"):
            if len(row) >= 2 and row[1] == "802-11-wireless":
                return row[0]
        return None

    def _profile_ids(self) -> set[str]:
        return {row[0] for row in self._lines("-f", "UUID", "connection", "show")}

    def connect(self, ssid: str, password: str = "") -> str:
        """Join ``ssid`` and return ``ok``, ``busy`` or the reason it failed.

        On failure the profile created by the attempt is removed and the previous
        Wi-Fi is brought back, so a typing mistake cannot strand the robot.
        """
        if not self._change_lock.acquire(blocking=False):
            return "busy"
        try:
            previous = self._active_profile()
            before = self._profile_ids()
            saved = self._saved().get(ssid)
            wait = str(_CONNECT_WAIT_SECONDS)
            if saved and not password:
                args: tuple[str, ...] = ("-w", wait, "connection", "up", "uuid", saved)
            else:
                args = ("-w", wait, "device", "wifi", "connect", ssid)
                if password:
                    args += ("password", password)
            try:
                result = self._nmcli(*args, timeout=_CONNECT_WAIT_SECONDS + 10)
                outcome = "ok" if result.returncode == 0 else _failure_reason(result.stderr)
            except WifiUnavailableError:
                outcome = "failed"

            if outcome != "ok":
                for profile in self._profile_ids() - before:
                    self._nmcli("connection", "delete", "uuid", profile)
                if previous:
                    self._nmcli(
                        "-w",
                        str(_RESTORE_WAIT_SECONDS),
                        "connection",
                        "up",
                        "uuid",
                        previous,
                        timeout=_RESTORE_WAIT_SECONDS + 10,
                    )
            logger.warning("Wi-Fi change requested from the robot screen: %s", outcome)
            return outcome
        finally:
            self._change_lock.release()


def _failure_reason(stderr: str) -> str:
    text = stderr.lower()
    if "not authorized" in text or "insufficient privileges" in text:
        return "not_permitted"
    if "secrets were required" in text or "802-11-wireless-security" in text:
        return "wrong_password"
    if "no network with ssid" in text:
        return "not_found"
    return "failed"
