"""Global pytest fixtures and test configuration."""

import pytest

from dh360_hi.backend import robot_registry


@pytest.fixture
def package_version() -> str:
    """Fixture providing expected base version."""
    import dh360_hi

    return dh360_hi.__version__


@pytest.fixture(autouse=True)
def _isolate_robot_registry(tmp_path_factory, monkeypatch):
    """Keep tests away from the host's real robot identity, cache and credentials."""
    root = tmp_path_factory.mktemp("robot-config")
    monkeypatch.setattr(robot_registry, "DEVICE_CONFIG_CANDIDATES", [root / "device.json"])
    monkeypatch.setattr(robot_registry, "ROBOT_ID_FILE_CANDIDATES", [root / "robot.json"])
    monkeypatch.setattr(
        robot_registry, "OFFLINE_CONFIG_CACHE_CANDIDATES", [root / "robot_config.json"]
    )
    robot_registry.RobotRegistry.reset_instance()
    yield
    robot_registry.RobotRegistry.reset_instance()
