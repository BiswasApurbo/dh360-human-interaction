"""People and knowledge stored on this device belong to its robot.

The dashboard sends the caller's assigned robots in ``X-Robot-Scope``; a caller whose
assignments do not include this robot is refused. Requests without the header come from
the robot itself or from a Super Admin operation and are left alone.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from dh360_hi.backend.robot_registry import RobotRegistry


def local_robot_id() -> str | None:
    """This device's robot ID, or None while it is not provisioned."""
    robot_id = RobotRegistry.get_instance().get_active_robot().robot_id
    return None if robot_id == "UNPROVISIONED" else robot_id


def is_local_robot(robot_id: str) -> bool:
    local = local_robot_id()
    return local is not None and robot_id.strip().casefold() == local.casefold()


def require_robot_scope(request: Request) -> None:
    scope = request.headers.get("X-Robot-Scope")
    if scope is None or local_robot_id() is None:
        return
    if not any(is_local_robot(part) for part in scope.split(",")):
        # 409, because the dashboard reports an upstream 403 as a bad operator token.
        raise HTTPException(status_code=409, detail="This robot is not assigned to your account.")
