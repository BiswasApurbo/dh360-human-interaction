"""People and knowledge belong to the robot, whoever administers it."""

import pytest
from fastapi import HTTPException

from dh360_hi.api import robot_scope


class _Request:
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


@pytest.fixture(autouse=True)
def _local_robot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(robot_scope, "local_robot_id", lambda: "Kb-001")


@pytest.mark.parametrize("headers", [{}, {"X-Robot-Scope": "Kb-002,kb-001"}])
def test_allows_the_robot_itself_and_its_assigned_admins(headers: dict[str, str]) -> None:
    robot_scope.require_robot_scope(_Request(headers))  # type: ignore[arg-type]


@pytest.mark.parametrize("scope", ["Kb-002", ""])
def test_refuses_an_admin_of_other_robots(scope: str) -> None:
    with pytest.raises(HTTPException) as refused:
        robot_scope.require_robot_scope(_Request({"X-Robot-Scope": scope}))  # type: ignore[arg-type]
    assert refused.value.status_code == 409
