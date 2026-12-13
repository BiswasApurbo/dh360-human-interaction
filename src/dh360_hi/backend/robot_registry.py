"""Robot identity, configuration, and authoritative ownership registry.

Manages the local physical robot identity, resolving authoritative configuration
from Firestore (when online) and persisting a local cache to ensure the robot
starts up cleanly in offline environments.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Standard locations for local robot identification and offline configuration cache
DEVICE_CONFIG_CANDIDATES = [
    Path("/etc/kbcon/device/device_config.json"),
    Path.home() / ".config" / "dh360" / "device" / "device_config.json",
]

ROBOT_ID_FILE_CANDIDATES = [
    Path("/home/eliva/.config/dh360/robot.json"),
    Path.home() / ".config" / "dh360" / "robot.json",
]

OFFLINE_CONFIG_CACHE_CANDIDATES = [
    Path("/home/eliva/.config/dh360/robot_config.json"),
    Path.home() / ".config" / "dh360" / "robot_config.json",
]


def brand_name(language: str) -> str:
    """The product name in the robot's configured language."""
    return "KBCON" if language == "en" else "কেবিকন"


def is_default_robot_name(name: str, robot_id: str) -> bool:
    """Whether a configured name is only the brand, so it must follow the language.

    Spacing, hyphens and letter case are ignored. Any other name is a custom name
    and is shown as written.
    """

    def compact(value: str) -> str:
        return re.sub(r"[\s_-]+", "", value).casefold()

    key = compact(name)
    brand_keys = {"", "kb", "kbcon", "kbconhumanoid", "কেবিকন", "kbcon" + compact(robot_id)}
    return key in brand_keys


@dataclass(frozen=True)
class RobotRecord:
    """Authoritative representation of a single robot's configuration and ownership."""

    robot_id: str
    name: str = "KBCON Humanoid"
    language: str = "bn"
    mode: str = "education"
    tenant_id: str | None = None
    assigned_admin_name: str | None = None
    status: str = "online"
    type: str = "Humanoid"
    last_synced: str = ""
    knowledge_mode_id: str | None = None
    category: str = "institution"
    # "female" or "male"; empty keeps the default voice of each language.
    voice_gender: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Convert record to a JSON-serializable dictionary."""
        d = asdict(self)
        d["knowledgeModeId"] = self.knowledge_mode_id
        d["category"] = self.category
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RobotRecord:
        """Construct record from dictionary with safe field normalizations."""
        raw_config = data.get("config")
        config_dict = raw_config if isinstance(raw_config, dict) else {}
        raw_lang = (
            str(data.get("language") or config_dict.get("defaultLanguage") or "bn").strip().lower()
        )
        norm_lang = "en" if raw_lang in ("en", "english") else "bn"

        raw_voice = str(config_dict.get("voiceGender") or data.get("voice_gender") or "")
        norm_voice = raw_voice.strip().lower()
        if norm_voice not in ("female", "male"):
            norm_voice = ""

        raw_k_mode = (
            data.get("knowledgeModeId")
            or data.get("knowledge_mode_id")
            or data.get("knowledge_mode")
        )
        norm_k_mode = str(raw_k_mode).strip() if raw_k_mode and str(raw_k_mode).strip() else None

        raw_category = str(data.get("category") or "").strip().lower()
        if raw_category in ("institution", "healthcare"):
            norm_category = raw_category
        elif norm_k_mode and norm_k_mode.startswith("hosp-"):
            norm_category = "healthcare"
        elif norm_k_mode and norm_k_mode.startswith("univ-"):
            norm_category = "institution"
        elif str(data.get("mode") or "").strip().lower() in (
            "healthcare",
            "clinic",
            "hospital",
            "medical",
        ):
            norm_category = "healthcare"
        else:
            norm_category = "institution"

        norm_mode = "healthcare" if norm_category == "healthcare" else "education"
        robot_id = str(data.get("id") or data.get("robot_id") or "Kb-001").strip()
        raw_name = str(data.get("name") or "").strip()
        if is_default_robot_name(raw_name, robot_id):
            robot_name = brand_name(norm_lang)
        else:
            robot_name = raw_name

        return cls(
            voice_gender=norm_voice,
            robot_id=robot_id,
            name=robot_name,
            language=norm_lang,
            mode=norm_mode,
            tenant_id=(
                str(data.get("assignedAdminId") or data.get("tenant_id") or "").strip() or None
            ),
            assigned_admin_name=(
                str(data.get("assignedAdminName") or data.get("assigned_admin_name") or "").strip()
                or None
            ),
            status=str(data.get("status") or "online").strip().lower(),
            type=str(
                data.get("type") or ("Health" if norm_mode == "healthcare" else "Education")
            ).strip(),
            last_synced=str(
                data.get("last_synced") or data.get("updatedAt") or datetime.now(UTC).isoformat()
            ),
            knowledge_mode_id=norm_k_mode,
            category=norm_category,
        )


class RobotRegistry:
    """Thread-safe registry resolving and caching the active robot identity and config."""

    _instance: RobotRegistry | None = None

    def __init__(
        self,
        default_robot_id: str | None = None,
        firestore_client: Any | None = None,
    ) -> None:
        self._default_robot_id = default_robot_id
        self._firestore_client = firestore_client
        self._active_robot: RobotRecord | None = None
        self._cache_mtime: float = 0.0
        self._firestore_watch: Any | None = None
        self._change_listeners: list[Callable[[RobotRecord], None]] = []

    def add_change_listener(self, callback: Callable[[RobotRecord], None]) -> None:
        """Invoke ``callback`` whenever the active robot record is (re)applied."""
        if callback not in self._change_listeners:
            self._change_listeners.append(callback)

    def remove_change_listener(self, callback: Callable[[RobotRecord], None]) -> None:
        """Remove a previously registered change listener."""
        if callback in self._change_listeners:
            self._change_listeners.remove(callback)

    def _set_current(self, record: RobotRecord) -> None:
        """Single point where the active record changes, so listeners cannot miss updates."""
        self._active_robot = record
        for callback in list(self._change_listeners):
            try:
                callback(record)
            except Exception:
                logger.exception("RobotRegistry change listener failed")

    @classmethod
    def get_instance(cls) -> RobotRegistry:
        """Singleton accessor for application-wide robot registry."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def set_instance(cls, instance: RobotRegistry) -> None:
        """Explicitly override the singleton instance (useful for testing)."""
        cls._instance = instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance to None (useful for testing)."""
        cls._instance = None

    def resolve_local_robot_id(self) -> str:
        """Determine the robot ID assigned to this physical device.

        Precedence:
        1. Explicit default / override
        2. Environment variable KBCON_ROBOT_ID or ROBOT_ID
        3. Local configuration file (~/.config/dh360/robot.json)
        4. Fallback default 'KB001'
        """
        # 1. Device identity provisioning configuration (/etc/kbcon/device/device_config.json)
        for path in DEVICE_CONFIG_CANDIDATES:
            try:
                if path.exists():
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("status") == "paired":
                        cand_id = (
                            data.get("paired_robot_id")
                            or data.get("robot_id")
                            or data.get("robotId")
                        )
                        if cand_id and str(cand_id).strip():
                            return str(cand_id).strip()
            except Exception as exc:
                logger.warning("Failed to access device config at %s: %s", path, exc)

        # 2. Explicit default / override
        if self._default_robot_id and self._default_robot_id.strip():
            return self._default_robot_id.strip()

        # 3. Environment variable KBCON_ROBOT_ID or ROBOT_ID
        env_id = os.getenv("KBCON_ROBOT_ID") or os.getenv("ROBOT_ID")
        if env_id and env_id.strip():
            return env_id.strip()

        # 4. Local configuration file (~/.config/dh360/robot.json)
        for path in ROBOT_ID_FILE_CANDIDATES:
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    cand_id = data.get("robot_id") or data.get("id")
                    if cand_id and str(cand_id).strip():
                        return str(cand_id).strip()
                except Exception as exc:
                    logger.warning("Failed to parse local robot ID file at %s: %s", path, exc)

        # 5. Offline config cache
        for path in OFFLINE_CONFIG_CACHE_CANDIDATES:
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    cand_id = data.get("robot_id") or data.get("id")
                    if cand_id and str(cand_id).strip():
                        return str(cand_id).strip()
                except Exception as exc:
                    logger.warning("Failed to parse offline config cache at %s: %s", path, exc)

        # 6. Unprovisioned fallback: unconfigured physical devices must not impersonate other robots
        return "UNPROVISIONED"

    def _get_cache_path(self) -> Path:
        """Return the preferred path for offline configuration cache."""
        for path in OFFLINE_CONFIG_CACHE_CANDIDATES:
            if path.parent.exists():
                return path
        return OFFLINE_CONFIG_CACHE_CANDIDATES[-1]

    def _load_cached_config(self, robot_id: str) -> RobotRecord | None:
        """Attempt to read cached configuration from local disk."""
        for path in OFFLINE_CONFIG_CACHE_CANDIDATES:
            if path.exists():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if data.get("robot_id") == robot_id or data.get("id") == robot_id:
                        return RobotRecord.from_dict(data)
                except Exception as exc:
                    logger.warning("Could not read offline config cache at %s: %s", path, exc)
        return None

    def _save_cached_config(self, record: RobotRecord) -> None:
        """Persist authoritative configuration to local disk for offline resilience."""
        cache_path = self._get_cache_path()
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            # Write then rename, so a concurrent reader never sees a half-written file and
            # falls back to default settings (including the default language).
            temp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
            temp_path.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")
            temp_path.chmod(0o600)
            os.replace(temp_path, cache_path)
            self._cache_mtime = cache_path.stat().st_mtime
            logger.info("Saved authoritative robot config to offline cache at %s", cache_path)
        except Exception as exc:
            logger.warning(
                "Could not persist offline robot config cache to %s: %s", cache_path, exc
            )

    def resolve_authoritative_config(self, robot_id: str | None = None) -> RobotRecord:
        """Resolve authoritative robot configuration from Firestore or offline fallback."""
        target_id = robot_id or self.resolve_local_robot_id()

        if target_id == "UNPROVISIONED":
            logger.info("Device is UNPROVISIONED; returning unprovisioned status record.")
            record = RobotRecord(
                robot_id="UNPROVISIONED",
                name="Unprovisioned Robot",
                language="bn",
                mode="education",
                status="unprovisioned",
                last_synced=datetime.now(UTC).isoformat(),
            )
            self._set_current(record)
            return record

        # 1. Attempt Firestore live lookup if credentials / client available
        db = self._firestore_client
        if db is None:
            try:
                from dh360_hi.api.routers.admin import get_firebase_firestore

                db = get_firebase_firestore()
            except Exception:
                db = None

        if db is not None:
            try:
                doc = db.collection("robots").document(target_id).get()
                if not doc.exists:
                    clean_target = target_id.replace("-", "").lower()
                    for d in db.collection("robots").stream():
                        if d.id.replace("-", "").lower() == clean_target:
                            doc = d
                            target_id = d.id
                            break

                if doc.exists:
                    raw_data = doc.to_dict() or {}
                    raw_data["id"] = target_id
                    record = RobotRecord.from_dict(raw_data)
                    self._save_cached_config(record)
                    self._set_current(record)
                    logger.info(
                        "Resolved authoritative robot config from Firestore for '%s': %s",
                        target_id,
                        record,
                    )
                    return record
                else:
                    logger.warning(
                        "Robot '%s' not found in Firestore collection 'robots'", target_id
                    )
            except Exception as exc:
                logger.warning(
                    "Failed to query Firestore for robot '%s': %s (falling back to local cache)",
                    target_id,
                    exc,
                )

        # 2. Offline fallback: check local cached configuration
        cached = self._load_cached_config(target_id)
        if cached is not None:
            logger.info(
                "Using cached authoritative robot config for '%s' (offline mode): %s",
                target_id,
                cached,
            )
            self._set_current(cached)
            return cached

        # 3. Safe bootstrap default if brand new deployment
        logger.info("Initializing fallback robot record for '%s'", target_id)
        bootstrap = RobotRecord(
            robot_id=target_id,
            name=f"KBCON {target_id}",
            language="bn",
            mode="education",
            status="online",
            last_synced=datetime.now(UTC).isoformat(),
        )
        self._save_cached_config(bootstrap)
        self._set_current(bootstrap)
        return bootstrap

    def get_active_robot(self) -> RobotRecord:
        """Return the currently cached or resolved active robot record."""
        # 1. Check if local cache file mtime has changed on disk
        cache_path = self._get_cache_path()
        try:
            if cache_path.exists():
                mtime = cache_path.stat().st_mtime
                if mtime > self._cache_mtime:
                    cached = self._load_cached_config(self.resolve_local_robot_id())
                    if cached is not None:
                        self._set_current(cached)
                        self._cache_mtime = mtime
        except Exception:
            pass

        if self._active_robot is None:
            return self.resolve_authoritative_config()
        return self._active_robot

    def set_active_robot(self, record: RobotRecord) -> None:
        """Directly update the active robot record (for tests or dynamic reconfiguration)."""
        self._set_current(record)
        self._save_cached_config(record)

    def start_firestore_listener(self) -> None:
        """Listen to real-time configuration changes from Firestore if available."""
        if self._firestore_watch is not None:
            return

        db = self._firestore_client
        if db is None:
            try:
                from dh360_hi.api.routers.admin import get_firebase_firestore

                db = get_firebase_firestore()
            except Exception:
                db = None

        if db is None:
            logger.debug("Firestore client unavailable for real-time listener.")
            return

        target_id = self.resolve_local_robot_id()
        if target_id == "UNPROVISIONED":
            return

        def _on_snapshot(doc_snapshots, changes, read_time):
            try:
                for doc in doc_snapshots:
                    if doc.exists:
                        raw_data = doc.to_dict() or {}
                        raw_data["id"] = target_id
                        rec = RobotRecord.from_dict(raw_data)
                        self._save_cached_config(rec)
                        self._set_current(rec)
                        logger.info(
                            "Real-time Firestore update received for robot '%s': %s",
                            target_id,
                            rec,
                        )
            except Exception as snap_exc:
                logger.warning("Error processing Firestore snapshot: %s", snap_exc)

        try:
            doc_ref = db.collection("robots").document(target_id)
            self._firestore_watch = doc_ref.on_snapshot(_on_snapshot)
            logger.info(
                "Started real-time Firestore on_snapshot listener for robot '%s'", target_id
            )
        except Exception as exc:
            logger.warning("Could not start Firestore on_snapshot listener: %s", exc)

    def stop_firestore_listener(self) -> None:
        """Stop active Firestore real-time snapshot watcher."""
        if self._firestore_watch is not None:
            try:
                self._firestore_watch.unsubscribe()
            except Exception:
                pass
            self._firestore_watch = None
