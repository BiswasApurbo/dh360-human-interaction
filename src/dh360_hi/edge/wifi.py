"""Read and change the robot's Wi-Fi through NetworkManager (``nmcli``).

Used by the on-screen Wi-Fi page. Passwords are handed to ``nmcli`` and never logged.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger(__name__)

Runner = Callable[[Sequence[str], float], "subprocess.CompletedProcess[str]"]

# A join is watched, not waited on, so a rejected password is cancelled at once.
_WATCH_SECONDS = 0.4
_WATCH_CHECKS = 100
# Checks in a row without the profile being activated or activating: it was given up.
_GONE_CHECKS = 5
_ACTIVATE_SECONDS = 40
_NMCLI_ENV = {"LC_ALL": "C.UTF-8", "PATH": "/usr/bin:/bin"}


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
        env=_NMCLI_ENV,
    )


class Activation(Protocol):
    def error(self) -> str | None:
        """What ``nmcli`` said if it has given up, otherwise ``None``."""

    def stop(self) -> None:
        """End ``nmcli``. Only after a rejected profile has been removed or stopped."""


class _NmcliActivation:
    """``nmcli connection up``, kept running while the join is watched.

    After a rejected password NetworkManager asks for a new one: first the program
    that started the join, then the desktop, which puts its own dialog over the
    robot's screen. With ``--ask`` and an input nobody writes to, ``nmcli`` holds the
    question, so the desktop is never asked.
    """

    def __init__(self, profile: str) -> None:
        self._process = subprocess.Popen(
            ["nmcli", "--ask", "-w", str(_ACTIVATE_SECONDS), "connection", "up", "uuid", profile],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            env=_NMCLI_ENV,
        )

    def error(self) -> str | None:
        if self._process.poll() in (None, 0) or self._process.stderr is None:
            return None
        return self._process.stderr.read()

    def stop(self) -> None:
        self._process.kill()
        self._process.communicate()


def _fields(line: str) -> list[str]:
    """Split one line of ``nmcli -t`` output, where ``:`` inside a value is ``\\:``."""
    return [re.sub(r"\\(.)", r"\1", part) for part in re.split(r"(?<!\\):", line)]


class WifiManager:
    def __init__(
        self,
        runner: Runner = _run_nmcli,
        sleep: Callable[[float], None] = time.sleep,
        activate: Callable[[str], Activation] = _NmcliActivation,
    ) -> None:
        self._runner = runner
        self._activate = activate
        self._sleep = sleep
        # One change at a time: two overlapping connects would undo each other.
        self._change_lock = threading.Lock()
        self._attempt = 0
        self._attempt_result: str | None = None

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
        """Whether the robot is on a network, which Wi-Fi, and how the last change went."""
        connected = False
        ssid: str | None = None
        for row in self._lines("-f", "TYPE,STATE", "device"):
            # Also "connected (local only)" and "(site only)": joined, internet unconfirmed.
            if (
                len(row) >= 2
                and row[0] in ("wifi", "ethernet")
                and row[1].split(" ")[0] == "connected"
            ):
                connected = True
        for row in self._lines("-f", "IN-USE,SSID", "device", "wifi", "list", "--rescan", "no"):
            if len(row) >= 2 and row[0] == "*":
                ssid = row[1]
        return {
            "connected": connected,
            "ssid": ssid,
            "attempt": self._attempt,
            "result": self._attempt_result,
        }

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

    def start_connect(self, ssid: str, password: str = "") -> int | None:
        """Join in the background and return the attempt number, or ``None`` if busy.

        The screen reads the outcome from ``status``: the browser aborts a request that
        is still open when the network changes, so the reply cannot carry the result.
        """
        if not self._change_lock.acquire(blocking=False):
            return None
        self._attempt += 1
        self._attempt_result = None
        threading.Thread(
            target=self._finish_attempt, args=(ssid, password), name="wifi-connect", daemon=True
        ).start()
        return self._attempt

    def _finish_attempt(self, ssid: str, password: str) -> None:
        outcome = "failed"
        try:
            outcome = self._join(ssid, password)
        except WifiUnavailableError:
            logger.warning("Wi-Fi change failed: nmcli did not answer")
        finally:
            self._attempt_result = outcome
            self._change_lock.release()

    def connect(self, ssid: str, password: str = "") -> str:
        """Join ``ssid`` and return ``ok``, ``busy`` or the reason it failed."""
        if not self._change_lock.acquire(blocking=False):
            return "busy"
        try:
            return self._join(ssid, password)
        finally:
            self._change_lock.release()

    def _profile_state(self, profile: str) -> str | None:
        """``activating``, ``activated``, or ``None`` if the profile is not in use."""
        rows = self._lines("-f", "UUID,TYPE,STATE", "connection", "show", "--active")
        return next((row[2] for row in rows if len(row) >= 3 and row[0] == profile), None)

    def _asking_for_password(self) -> bool:
        return any(
            len(row) >= 2 and row[0] == "wifi" and "need authentication" in row[1]
            for row in self._lines("-f", "TYPE,STATE", "device")
        )

    def _watch(self, profile: str, activation: Activation | None) -> str:
        """Follow the activation of ``profile`` until it succeeds or is rejected."""
        asked = False
        gone = 0
        for _ in range(_WATCH_CHECKS):
            self._sleep(_WATCH_SECONDS)
            state = self._profile_state(profile)
            if state == "activated":
                return "ok"
            error = activation.error() if activation else None
            if error is not None:
                # nmcli's own words, which never contain the password.
                logger.warning("nmcli: %s", error.strip())
                return _failure_reason(error)
            gone = gone + 1 if state is None else 0
            if gone >= _GONE_CHECKS:
                break
            # Every activation passes through this state for a few milliseconds, so
            # only a request seen twice in a row means the password was rejected.
            asking = state is not None and self._asking_for_password()
            if asked and asking:
                return "wrong_password"
            asked = asking
        return "failed"

    def _key_management(self, ssid: str) -> str:
        """``sae`` for a WPA3-only network, otherwise ``wpa-psk``."""
        for row in self._lines("-f", "SECURITY,SSID", "device", "wifi", "list", "--rescan", "no"):
            if len(row) >= 2 and row[1] == ssid:
                return "sae" if row[0].strip() == "WPA3" else "wpa-psk"
        return "wpa-psk"

    def _join(self, ssid: str, password: str) -> str:
        """Join ``ssid``. On failure drop what the attempt created and restore the old Wi-Fi."""
        previous = self._active_profile()
        before = self._profile_ids()
        saved = self._saved().get(ssid)
        target: str | None = None
        activation: Activation | None = None
        result: subprocess.CompletedProcess[str] | None = None
        try:
            try:
                if saved and not password:
                    target = saved
                elif password:
                    # Write the profile in full: "device wifi connect" can fail to work
                    # out the security type and report a good password as a bad one.
                    # Not automatic yet, or an offline robot would start joining it by
                    # itself and the desktop would be the one asked about a bad password.
                    result = self._nmcli(
                        "connection", "add", "type", "wifi", "con-name", ssid, "ssid", ssid,
                        "connection.autoconnect", "no",
                        "wifi-sec.key-mgmt", self._key_management(ssid),
                        "wifi-sec.psk", password,
                    )  # fmt: skip
                    target = next(iter(self._profile_ids() - before), None)
                else:
                    result = self._nmcli("-w", "0", "device", "wifi", "connect", ssid)
                    target = next(iter(self._profile_ids() - before), None)
                if result is not None and result.returncode != 0:
                    outcome = _failure_reason(result.stderr)
                    logger.warning(
                        "nmcli: %s", result.stderr.replace(password or "\0", "***").strip()
                    )
                elif target:
                    # An open network is already being joined and asks for nothing.
                    if saved == target or password:
                        activation = self._activate(target)
                    outcome = self._watch(target, activation)
                else:
                    outcome = "failed"
            except (OSError, WifiUnavailableError):
                outcome = "failed"

            if outcome == "ok":
                if password and target:
                    self._nmcli(
                        "connection", "modify", "uuid", target, "connection.autoconnect", "yes"
                    )
                    # An older profile for this name may hold an outdated password.
                    self._forget(ssid, keep=self._profile_ids() - before)
            else:
                created = self._profile_ids() - before
                for profile in created:
                    self._nmcli("connection", "delete", "uuid", profile)
                if target and target not in created:
                    self._nmcli("-w", "0", "connection", "down", "uuid", target)
        finally:
            # Last: ending nmcli while its question is open would pass it to the desktop.
            if activation:
                activation.stop()
        # Not waited for, so the screen can show the reason at once.
        if outcome != "ok" and previous:
            self._up(previous)
        logger.warning("Wi-Fi change requested from the robot screen: %s", outcome)
        return outcome

    def _up(self, profile: str) -> subprocess.CompletedProcess[str]:
        """Start activating ``profile`` and return without waiting for it."""
        return self._nmcli("-w", "0", "connection", "up", "uuid", profile)

    def _forget(self, ssid: str, keep: set[str]) -> None:
        if not keep:
            return
        for row in self._lines("-f", "UUID,TYPE", "connection", "show"):
            if len(row) < 2 or row[1] != "802-11-wireless" or row[0] in keep:
                continue
            detail = self._lines("-f", "802-11-wireless.ssid", "connection", "show", row[0])
            if detail and len(detail[0]) >= 2 and detail[0][1] == ssid:
                self._nmcli("connection", "delete", "uuid", row[0])


def _failure_reason(stderr: str) -> str:
    text = stderr.lower()
    if "not authorized" in text or "insufficient privileges" in text:
        return "not_permitted"
    if "secrets were required" in text or "wireless-security.psk" in text:
        return "wrong_password"
    if "no network with ssid" in text:
        return "not_found"
    return "failed"
