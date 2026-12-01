"""Authorization Controller for edge interaction.

This module implements the edge-side AuthorizationController which observes
`SessionManager` frame results and produces an `AuthorizationSession`
that can be consumed by the API layer.

Key invariants:
  * Registers exactly one observer callback with `SessionManager` on construction.
  * Unregisters the observer when `close()` is called (idempotent).
  * Never calls `process_frame_result`, `runtime.step_once`, DB, or network I/O.
  * Uses a monotonic deadline to enforce a configurable timeout.
  * Only a single active authorization session may exist at a time.
  * `AuthorizationSession` is a frozen/immutable dataclass; state evolution
    uses its `transition()` and `complete()` methods without mutating fields.
  * Privacy: Exposes only transport-neutral fields in `AuthorizationSession`.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from dh360_hi.contracts.authorization import (
    AuthorizationSession,
    AuthorizationStatus,
    derive_authorization_status,
)
from dh360_hi.vision.identity_state import IdentityState

if TYPE_CHECKING:
    from dh360_hi.edge.session_manager import SessionManager
    from dh360_hi.vision.two_rate_pipeline import TwoRateFrameResult

_logger = logging.getLogger(__name__)


class AuthorizationController:
    """Controller that derives an :class:`AuthorizationSession` from frame results."""

    def __init__(
        self,
        session_manager: SessionManager,
        timeout_seconds: float = 30.0,
        on_transition: Callable[[AuthorizationSession], None] | None = None,
        require_continuous_presence: bool = True,
        max_frame_staleness: float = 2.0,
        max_absence_seconds: float = 2.0,
        auto_start: bool = False,
    ) -> None:
        self._session_manager = session_manager
        self._timeout_seconds = timeout_seconds
        self._on_transition = on_transition
        self._listeners: list[Callable[[AuthorizationSession], None]] = []
        if on_transition is not None:
            self._listeners.append(on_transition)
        self._require_continuous_presence = require_continuous_presence
        self._max_frame_staleness = max_frame_staleness
        self._max_absence_seconds = max_absence_seconds
        self._auto_start = auto_start
        self._lock = threading.Lock()
        self._session: AuthorizationSession | None = None
        self._deadline: float | None = None
        self._closed: bool = False
        self._last_frame_timestamp: float = 0.0
        self._last_presence_timestamp: float = 0.0

        # Register observer callback immediately
        self._session_manager.add_observer(self._on_frame)
        _logger.debug(
            "AuthorizationController registered observer with SessionManager "
            "(require_continuous_presence=%s, max_frame_staleness=%.2f, max_absence=%.2f, auto_start=%s)",
            self._require_continuous_presence,
            self._max_frame_staleness,
            self._max_absence_seconds,
            self._auto_start,
        )

    @property
    def auto_start(self) -> bool:
        """Whether automatic authorization session creation on frame observation is enabled."""
        with self._lock:
            return self._auto_start

    @auto_start.setter
    def auto_start(self, enabled: bool) -> None:
        with self._lock:
            self._auto_start = enabled

    def add_transition_listener(self, listener: Callable[[AuthorizationSession], None]) -> None:
        """Register an additional callback invoked on authorization session status changes."""
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_transition_listener(self, listener: Callable[[AuthorizationSession], None]) -> None:
        """Unregister a transition callback."""
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    @property
    def require_continuous_presence(self) -> bool:
        """Whether continuous face presence is required to maintain authorization."""
        return self._require_continuous_presence

    def start(self) -> AuthorizationSession:
        """Start a new ``ACTIVE`` authorization session.

        Returns the newly created :class:`AuthorizationSession`.
        Raises ``ValueError`` if a session is already active.
        """
        session_to_notify = None
        now = time.monotonic()
        with self._lock:
            if self._closed:
                raise RuntimeError("AuthorizationController is closed")

            # Check timeout, frame staleness, or presence absence before evaluating active session
            if self._session is not None and self._session.is_active:
                should_expire = False
                expire_status = AuthorizationStatus.TIMEOUT

                if not self._session.is_authorized:
                    if self._deadline is not None and now >= self._deadline:
                        should_expire = True
                        expire_status = AuthorizationStatus.TIMEOUT
                else:
                    # An authorized session where frames are stale or face is absent expires as LOST
                    if (
                        self._last_frame_timestamp > 0
                        and (now - self._last_frame_timestamp > self._max_frame_staleness)
                    ) or (
                        self._last_presence_timestamp > 0
                        and (now - self._last_presence_timestamp > self._max_absence_seconds)
                    ):
                        should_expire = True
                        expire_status = AuthorizationStatus.LOST

                if should_expire:
                    try:
                        self._session = self._session.complete(expire_status)
                        session_to_notify = self._session
                        _logger.debug(
                            "AuthorizationController session completed prior to start (%s)",
                            expire_status,
                        )
                    except Exception as exc:
                        _logger.exception("Failed to complete session on start: %s", exc)

            if self._session is not None and self._session.is_active:
                if self._auto_start and not self._session.is_authorized:
                    try:
                        self._session = self._session.complete(AuthorizationStatus.CANCELLED)
                        session_to_notify = self._session
                    except Exception:
                        pass
                else:
                    raise ValueError("An active authorization session already exists")

            new_session = AuthorizationSession()
            self._session = new_session
            self._deadline = now + self._timeout_seconds
            self._last_presence_timestamp = 0.0
            _logger.debug(
                "AuthorizationController started new session %s with deadline %s",
                new_session.authorization_id,
                self._deadline,
            )

        if session_to_notify is not None:
            self._notify_transition(session_to_notify)

        return new_session

    def cancel(self) -> AuthorizationSession:
        """Cancel the active authorization session if one exists.

        Returns the completed session if one was cancelled.
        Raises ValueError if there is no active session.
        """
        session_to_notify = None
        with self._lock:
            if self._closed:
                raise RuntimeError("AuthorizationController is closed")
            if self._session is None or not self._session.is_active:
                raise ValueError("No active authorization session to cancel")

            self._session = self._session.complete(AuthorizationStatus.CANCELLED)
            session_to_notify = self._session
            _logger.debug(
                "AuthorizationController cancelled session %s",
                session_to_notify.authorization_id,
            )

        if session_to_notify is not None:
            self._notify_transition(session_to_notify)

        return session_to_notify

    def invalidate_person(self, person_id: str) -> AuthorizationSession | None:
        """Cancel the active authorization session if associated with the specified person.

        Only cancels the session if the active session is currently associated with person_id.
        Does not terminate unrelated sessions.
        """
        session_to_notify = None
        with self._lock:
            if self._closed or self._session is None or not self._session.is_active:
                return None
            if self._session.person_id == person_id:
                self._session = self._session.complete(AuthorizationStatus.CANCELLED)
                session_to_notify = self._session
                _logger.info(
                    "AuthorizationController cancelled session %s due to deletion/"
                    "invalidation of person %s",
                    session_to_notify.authorization_id,
                    person_id,
                )

        if session_to_notify is not None:
            self._notify_transition(session_to_notify)

        return session_to_notify

    def _notify_transition(self, session: AuthorizationSession) -> None:
        """Safely invoke transition callbacks without leaking exceptions."""
        with self._lock:
            listeners = list(self._listeners)
            if self._on_transition is not None and self._on_transition not in listeners:
                listeners.append(self._on_transition)
        for listener in listeners:
            try:
                listener(session)
            except Exception as exc:
                _logger.exception("Error in AuthorizationController listener callback: %s", exc)

    def get_current(self) -> AuthorizationSession | None:
        """Return the latest session snapshot (may be ``None``)."""
        session_to_notify: AuthorizationSession | None = None
        now = time.monotonic()
        with self._lock:
            if self._session is not None and self._session.is_active:
                camera_stale = self._last_frame_timestamp > 0 and (
                    now - self._last_frame_timestamp > self._max_frame_staleness
                )
                if self._session.is_authorized:
                    # 1. Staleness check: camera stopped or disconnected
                    if camera_stale:
                        _logger.warning(
                            "AuthorizationController: frame staleness exceeded (%.2fs); revoking authorization as LOST",
                            now - self._last_frame_timestamp,
                        )
                        self._session = self._session.complete(AuthorizationStatus.LOST)
                        session_to_notify = self._session
                    # 2. Absence check: authorized face is no longer in camera view
                    elif self._last_presence_timestamp > 0 and (
                        now - self._last_presence_timestamp > self._max_absence_seconds
                    ):
                        _logger.warning(
                            "AuthorizationController: presence absence exceeded (%.2fs); revoking authorization as LOST",
                            now - self._last_presence_timestamp,
                        )
                        self._session = self._session.complete(AuthorizationStatus.LOST)
                        session_to_notify = self._session
                if (
                    self._session is not None
                    and self._session.is_active
                    and self._deadline is not None
                    and now >= self._deadline
                ):
                    try:
                        self._session = self._session.complete(AuthorizationStatus.TIMEOUT)
                        session_to_notify = self._session
                        _logger.debug("AuthorizationController session timed out")
                    except Exception as exc:
                        _logger.exception("Failed to complete session on timeout: %s", exc)
            current = self._session

        if session_to_notify is not None:
            self._notify_transition(session_to_notify)
        return current

    def close(self) -> None:
        """Unregister the observer and mark the controller closed.

        This method is idempotent.
        """
        with self._lock:
            if not self._closed:
                try:
                    self._session_manager.remove_observer(self._on_frame)
                    _logger.debug("AuthorizationController observer unregistered")
                except Exception:
                    _logger.exception("Error unregistering observer in AuthorizationController")
                self._closed = True

    def _on_frame(self, result: TwoRateFrameResult) -> None:
        """Observer invoked by ``SessionManager`` after processing each frame."""
        session_to_notify: AuthorizationSession | None = None
        now = time.monotonic()
        try:
            with self._lock:
                self._last_frame_timestamp = now

                if self._session is None or not self._session.is_active:
                    if self._auto_start and not self._closed:
                        self._session = AuthorizationSession()
                        self._deadline = None
                    else:
                        return

                # Check timeout on each frame observation (pre-authorization only)
                if (
                    not self._session.is_authorized
                    and self._deadline is not None
                    and now >= self._deadline
                ):
                    self._session = self._session.complete(AuthorizationStatus.TIMEOUT)
                    session_to_notify = self._session
                else:
                    target_result = result.target_result
                    primary_track_id = target_result.primary_track_id if target_result else None

                    track_state = None
                    if primary_track_id is not None:
                        track_state = result.identity_states.get(primary_track_id)
                    identity_state = track_state.state if track_state is not None else None

                    previously_authorized = self._session.is_authorized

                    if (
                        previously_authorized
                        and track_state is not None
                        and track_state.state is IdentityState.IDENTIFIED
                        and track_state.current_person_id == self._session.person_id
                    ):
                        self._last_presence_timestamp = now

                    new_status = derive_authorization_status(
                        identity_state,
                        target_result=target_result,
                        previously_authorized=previously_authorized,
                    )

                    if previously_authorized:
                        # Prevent identity transfer: if a different person is identified, terminate
                        if (
                            track_state is not None
                            and track_state.state is IdentityState.IDENTIFIED
                            and track_state.current_person_id
                            and track_state.current_person_id != self._session.person_id
                        ):
                            _logger.warning(
                                "AuthorizationController: identity changed from %s to %s; ending",
                                self._session.person_id,
                                track_state.current_person_id,
                            )
                            self._session = self._session.complete(AuthorizationStatus.LOST)
                            session_to_notify = self._session
                        elif (
                            self._require_continuous_presence
                            and new_status is AuthorizationStatus.LOST
                        ):
                            # Strict continuous presence policy: LOST on target/identity drop
                            self._session = self._session.complete(AuthorizationStatus.LOST)
                            session_to_notify = self._session
                        elif (
                            not self._require_continuous_presence
                            and self._last_presence_timestamp > 0
                            and (now - self._last_presence_timestamp > self._max_absence_seconds)
                        ):
                            # Persistent presence policy: expired after max_absence_seconds
                            self._session = self._session.complete(AuthorizationStatus.LOST)
                            session_to_notify = self._session
                    else:
                        prior_status = self._session.status
                        # Pre-authorization evolution:
                        if new_status is AuthorizationStatus.AUTHORIZED:
                            if (
                                track_state is not None
                                and track_state.state is IdentityState.IDENTIFIED
                                and track_state.current_person_id
                            ):
                                self._session = self._session.transition(
                                    AuthorizationStatus.AUTHORIZED,
                                    person_id=track_state.current_person_id,
                                    display_name=track_state.current_display_name,
                                )
                                self._last_presence_timestamp = now
                                # Clear fixed inactivity deadline once successfully authorized
                                self._deadline = None
                                session_to_notify = self._session
                        elif (
                            new_status
                            in (
                                AuthorizationStatus.UNKNOWN,
                                AuthorizationStatus.UNCERTAIN,
                                AuthorizationStatus.NO_FACE,
                            )
                            and prior_status is not new_status
                        ):
                            self._session = self._session.transition(new_status)
                            session_to_notify = self._session
                        elif (
                            new_status is AuthorizationStatus.ACTIVE
                            and prior_status is not AuthorizationStatus.ACTIVE
                        ):
                            self._session = self._session.transition(AuthorizationStatus.ACTIVE)
                            session_to_notify = self._session

        except Exception as exc:
            # Observer errors must not propagate to SessionManager
            _logger.exception("AuthorizationController observer error: %s", exc)

        if session_to_notify is not None:
            self._notify_transition(session_to_notify)
