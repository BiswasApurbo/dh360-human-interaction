"""Carry out a restart asked for from the dashboard."""

from __future__ import annotations

import logging
import subprocess
import sys

logger = logging.getLogger(__name__)

# The kiosk launcher reopens the browser after it is closed.
_COMMANDS: dict[str, list[list[str]]] = {
    "restart_software": [
        ["pkill", "-f", "chromium .*--[k]iosk"],
        ["sudo", "-n", "systemctl", "restart", "--no-block", "dh360-backend"],
    ],
    "reboot": [["sudo", "-n", "systemctl", "reboot"]],
}

_handled: set[str] = set()


def handle_command(command: object) -> bool:
    """Run a dashboard command once. Return whether it was run."""
    if not isinstance(command, dict) or not sys.platform.startswith("linux"):
        return False
    command_id = str(command.get("id") or "")
    action = str(command.get("action") or "")
    if not command_id or command_id in _handled or action not in _COMMANDS:
        return False
    _handled.add(command_id)
    logger.warning("Restart requested from the dashboard: %s", action)
    for argv in _COMMANDS[action]:
        try:
            subprocess.run(argv, check=False, timeout=30, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.error("Could not run %s: %s", argv[0], exc)
    return True
