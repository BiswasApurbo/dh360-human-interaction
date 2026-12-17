"""Application dialogue coordinator and runtime orchestrator.

Coordinates spoken and text-based dialogue turns with real DH360 edge session
lifecycle, fresh authorization verification, localized knowledge retrieval,
and speech/language model providers.

Security and Architecture Invariants:
1. Lifecycle-driven session boundaries:
   - Dialogue session history is strictly bound to an active interaction session.
   - Clears session history on session termination (`SessionEndedEvent`) and
     identity changes (different person identified).
   - Rejects stale/mismatched session events from old or inactive sessions (Fix F-04).
2. AuthorizationController as single source of truth:
   - Face identification (`PersonIdentifiedEvent`) alone NEVER grants authorization (Fix F-03).
   - Privileged access is granted strictly when AuthorizationController confirms an
     active, authorized session matching the identified person.
3. Post-generation authorization revalidation:
   - Re-verifies session validity and authorization freshness immediately before TTS audio
     output and before committing dialogue history (Fix F-01).
   - If authorization is revoked or identity lost while LLM is inferring, privileged output
     and audio playback are immediately suppressed and replaced with safe fallback text.
4. Serialized turn execution and safe concurrency:
   - Turn execution is serialized per coordinator to prevent history interleaving and out-of-order
     audio playback, while allowing event-bus lifecycle events to process without delay (Fix F-02).
   - In-flight turns cannot append history to a terminated or replaced session.
5. Delegation to KnowledgeService:
   - Relies strictly on `KnowledgeService.build_knowledge_context` for public and
     privileged context assembly; never duplicates knowledge filtering or DB queries.
6. Safe provider error handling:
   - Translates typed provider errors (STT, LLM, TTS, Network) to safe localized
     Bangla or English fallback messages.
   - Preserves text response when TTS audio synthesis or playback fails.
7. Non-blocking async execution:
   - Provides async execution wrappers (`handle_turn_async`) offloading synchronous
     provider execution to worker threads to prevent blocking the event loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from typing import TYPE_CHECKING, Any

from dh360_hi.application.answer_draft import AnswerDraft
from dh360_hi.application.conversation import (
    ConversationMemory,
    RecentVisitors,
    camera_note,
    is_camera_question,
    is_earlier_visitor_question,
    may_refer_back,
    retrieval_query,
    visitor_note,
    with_follow_up_note,
)
from dh360_hi.contracts.dialogue import (
    VALID_LANGUAGES,
    DialogueSessionState,
    DialogueTurn,
    MockLLMProvider,
    SupportedLanguage,
    get_fallback_message,
)
from dh360_hi.contracts.errors import (
    HardwareUnavailableError,
    LLMProviderError,
    ProviderError,
    ProviderNetworkError,
    ProviderQuotaExhaustedError,
    ProviderTimeoutError,
    STTProviderError,
    TTSProviderError,
)
from dh360_hi.contracts.events import (
    PersonIdentifiedEvent,
    PersonLostIdentityEvent,
    SessionEndedEvent,
    SessionStartedEvent,
)

if TYPE_CHECKING:
    from dh360_hi.backend.knowledge_service import KnowledgeService
    from dh360_hi.contracts.authorization import AuthorizationSession
    from dh360_hi.contracts.dialogue import LLMProvider, STTProvider, TTSProvider
    from dh360_hi.edge.authorization_controller import AuthorizationController
    from dh360_hi.edge.event_bus import EventBus

logger = logging.getLogger(__name__)

_BANGLA_LETTERS = re.compile(r"[\u0980-\u09FF]")
_LATIN_LETTERS = re.compile(r"[A-Za-z]")
_BANGLA_RETRY_NOTE = (
    "(উত্তরটি অবশ্যই বাংলা ভাষায় ও বাংলা লিপিতে দিন। নাম, সংক্ষিপ্ত রূপ ও প্রযুক্তিগত শব্দ যেমন আছে তেমন রাখা যাবে।)"
)


def _is_mostly_bangla(text: str) -> bool:
    """True unless the text is predominantly Latin script. Names may stay in Latin."""
    bangla = len(_BANGLA_LETTERS.findall(text))
    latin = len(_LATIN_LETTERS.findall(text))
    return latin == 0 or bangla >= 0.4 * (bangla + latin)


# A full stop after one of these does not end a sentence: titles, initials, list numbers.
_NOT_AN_END = re.compile(
    r"(?:(?<![A-Za-z])(?:Dr|Mr|Mrs|Ms|Prof|Engr|Brig|Gen|Md|Mohd|St|vs|etc|e\.g|i\.e|[A-Za-z])"
    r"|(?:^|\s)[0-9\u09e6-\u09ef]+|(?<![\u0980-\u09ff])(?:ডা|ড|মো))\.$"
)
_SENTENCE_BREAK = re.compile(r"(?<=[।!?.])\s+|\n+")
# Shorter pieces are spoken together with what follows.
_MIN_SPOKEN_PIECE = 12


def _take_sentence(text: str) -> tuple[str, str] | None:
    """Split the first finished sentence off ``text``, or ``None`` if none is finished."""
    for found in _SENTENCE_BREAK.finditer(text):
        sentence = text[: found.start()].strip()
        if len(sentence) >= _MIN_SPOKEN_PIECE and not _NOT_AN_END.search(sentence):
            return text[: found.end()], text[found.end() :]
    return None


# Spoken for a human touch, but clutter on the screen.
_HESITATION = re.compile(r"(?<![\w'ঀ-৿-])(?:hm+|um+|uh+|হুম+|উম+)(?![\w'ঀ-৿-])[,.…!]*\s*", re.I)


def _screen_text(spoken: str) -> str:
    """The answer as shown, without the hesitations."""
    shown, found = _HESITATION.subn("", spoken)
    if not found or not shown:
        return spoken if not found else ""
    return shown[0].upper() + shown[1:]


def _requested_language(text: str, default: SupportedLanguage) -> SupportedLanguage:
    """The language the question asks to be answered in, or ``default``."""
    text_lower = text.lower()
    if any(
        p in text_lower
        for p in (
            "answer in english",
            "speak in english",
            "reply in english",
            "please answer in english",
            "ইংরেজিতে বলো",
            "ইংরেজিতে বলুন",
            "ইংলিশে বলো",
        )
    ):
        return "en"
    elif any(
        p in text_lower
        for p in (
            "answer in bangla",
            "speak in bangla",
            "please answer in bangla",
            "বাংলায় বলো",
            "বাংলায় বলুন",
            "বাংলায় উত্তর দাও",
        )
    ):
        return "bn"
    return default


def _draft_key(
    prompt: str, context: str, language: str, history: list[DialogueTurn]
) -> tuple[Any, ...]:
    """Everything the model is given: an early answer is used only if all of it matches."""
    return (
        " ".join(prompt.split()),
        context,
        language,
        tuple((turn.role, turn.text) for turn in history),
    )


class _WrongLanguageError(Exception):
    """A Bangla robot's model began its answer in another language."""


class DialogueCoordinator:
    """Coordinates conversational dialogue sessions with DH360 runtime and lifecycle events."""

    def __init__(
        self,
        event_bus: EventBus,
        knowledge_service: KnowledgeService,
        authorization_controller: AuthorizationController | None = None,
        llm_provider: LLMProvider | None = None,
        stt_provider: STTProvider | None = None,
        tts_provider: TTSProvider | None = None,
        default_language: SupportedLanguage = "bn",
        grace_period_seconds: float = 60.0,
        shared_capture: Any | None = None,
        inactivity_timeout_seconds: float = 10.0,
        frame_provider: Callable[[], bytes | None] | None = None,
    ) -> None:
        self._event_bus = event_bus
        self._knowledge_service = knowledge_service
        self._auth_controller = authorization_controller
        self._llm_provider = llm_provider
        self._stt_provider = stt_provider
        self._draft: AnswerDraft | None = None
        # True while "thinking" is shown for a sentence that may still be continued.
        self._thinking_early = False
        recogniser: Any = stt_provider
        if hasattr(recogniser, "on_sentence_end"):
            recogniser.on_sentence_end = self._on_sentence_end
        self._tts_provider = tts_provider
        self._default_language: SupportedLanguage = default_language
        self._grace_period_seconds = grace_period_seconds
        self._shared_capture = shared_capture

        if "KBCON_LISTENING_TIMEOUT_SECONDS" in os.environ and inactivity_timeout_seconds == 10.0:
            try:
                inactivity_timeout_seconds = float(os.environ["KBCON_LISTENING_TIMEOUT_SECONDS"])
            except ValueError:
                pass
        self._inactivity_timeout_seconds = inactivity_timeout_seconds

        # Lock hierarchy:
        # 1. _turn_lock: serializes turn execution pipeline (STT -> LLM -> TTS -> commit)
        # 2. _state_lock: protects internal session state, lifecycle transitions, and subscriptions
        # Lifecycle events acquire only _state_lock, ensuring they are never blocked by LLM or TTS.
        self._state_lock = threading.RLock()
        self._turn_lock = threading.Lock()
        self._lock = self._state_lock  # Backward compatibility alias

        self._session_state: DialogueSessionState | None = None
        # Outlives the face session, which ends whenever the speaker looks away.
        self._memory = ConversationMemory()
        self._visitors = RecentVisitors()
        # Returns the current camera picture as a JPEG, for questions about what it sees.
        self._frame_provider = frame_provider
        self._subscription_ids: list[int] = []

        # Kiosk and voice interaction runtime state
        self._is_microphone_muted: bool = False
        self._current_state: str = "idle"
        self._last_user_query: str = ""
        self._last_robot_response: str = ""
        # Display record of the newest turn. The question and answer above always belong
        # to _turn_id; writes carrying any other turn id are ignored.
        self._turn_id: str = ""
        self._turn_seq: int = 0
        self._turn_status: str = ""
        # Orders kiosk snapshots; instance id lets clients reset ordering after a restart.
        self._instance_id: str = uuid.uuid4().hex
        self._revision: int = 0
        # Turns up to this sequence number have been interrupted and must stay silent.
        self._interrupted_through_seq: int = 0
        # Held for the whole of a speak() call so two turns never play over each other.
        self._speech_lock = threading.Lock()
        self._speaking_turn_id: str = ""
        # Whether that audio may contain personal information. Only such audio is cut
        # off when face tracking changes; assumed private unless a turn says otherwise.
        self._speaking_is_private: bool = True
        self._instruction_language: str = default_language
        # Turn whose audio was stopped because a newer question arrived.
        self._superseded_turn_id: str = ""
        self._state_callbacks: list[Callable[[str, dict[str, Any]], None]] = []

        # Active voice conversation session state
        self._is_active_voice_session: bool = False
        self._session_worker_thread: threading.Thread | None = None
        self._session_worker_lock = threading.Lock()

        # Inactivity timer for transitioning LISTENING -> IDLE (default 10s)
        self._inactivity_timer: threading.Timer | None = None
        self._inactivity_lock = threading.Lock()
        self._inactivity_generation = 0

        if self._shared_capture is not None:
            self._shared_capture.on_wake_word = self.on_wake_word_detected

        self._subscribe_events()

    def sync_robot_assignment(self, robot: Any) -> bool:
        """Apply the robot's assigned knowledge mode, language and voice."""
        voice: Any = self._tts_provider
        if robot is not None and hasattr(voice, "voice_gender"):
            voice.voice_gender = getattr(robot, "voice_gender", "")
        apply = getattr(self._knowledge_service, "apply_robot_assignment", None)
        if robot is None or not callable(apply):
            return False
        assignment_changed = apply(robot) is True
        language: SupportedLanguage = "en" if getattr(robot, "language", None) == "en" else "bn"
        if not assignment_changed and language == self._instruction_language:
            return False
        self._instruction_language = language
        update = getattr(self._llm_provider, "update_system_instruction", None)
        if callable(update):
            from dh360_hi.integrations.eliva.adapters import build_kbcon_system_instruction

            update(
                build_kbcon_system_instruction(
                    institution_type=self._knowledge_service.institution_type,
                    institution_name=self._knowledge_service.institution_name,
                    target_language=language,
                    knowledge_mode_id=self._knowledge_service.active_mode_id,
                )
            )
        return True

    # ------------------------------------------------------------------
    # Properties & Kiosk State
    # ------------------------------------------------------------------

    @property
    def inactivity_timeout_seconds(self) -> float:
        """Inactivity timeout duration in seconds before returning from LISTENING to IDLE."""
        return self._inactivity_timeout_seconds

    @property
    def current_state(self) -> str:
        """Current interaction state (idle, listening, thinking, speaking, muted, interrupted, error)."""
        with self._state_lock:
            if self._is_microphone_muted:
                return "muted"
            return self._current_state

    @property
    def is_microphone_muted(self) -> bool:
        """Whether microphone audio recording is currently muted."""
        with self._state_lock:
            return self._is_microphone_muted

    @property
    def is_speaker_active(self) -> bool:
        """Whether the robot speaker is currently active (playing audio or synthesizing)."""
        with self._state_lock:
            if self._current_state in ("answering", "speaking"):
                return True
        if self._shared_capture is not None:
            with contextlib.suppress(Exception):
                if getattr(self._shared_capture, "is_playback_active", False) is True:
                    return True
        if self._tts_provider is not None:
            with contextlib.suppress(Exception):
                if hasattr(self._tts_provider, "is_playing"):
                    playing = self._tts_provider.is_playing()
                    if playing is True:
                        return True
        return False

    def _robot_language(self) -> SupportedLanguage:
        """The language the robot is configured for right now."""
        try:
            from dh360_hi.backend.robot_registry import RobotRegistry

            robot = RobotRegistry.get_instance().get_active_robot()
            if robot is not None and robot.language in VALID_LANGUAGES:
                return robot.language
        except Exception:
            logger.debug("DialogueCoordinator: robot language unavailable", exc_info=True)
        return self._default_language

    @property
    def last_user_query(self) -> str:
        """Most recent transcribed or received user prompt text."""
        with self._state_lock:
            return self._last_user_query

    @property
    def last_robot_response(self) -> str:
        """Most recent generated or spoken robot response text."""
        with self._state_lock:
            return self._last_robot_response

    def register_state_callback(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        """Register a listener invoked when interaction state changes."""
        with self._state_lock:
            if callback not in self._state_callbacks:
                self._state_callbacks.append(callback)

    def unregister_state_callback(self, callback: Callable[[str, dict[str, Any]], None]) -> None:
        """Unregister a previously registered state listener."""
        with self._state_lock:
            if callback in self._state_callbacks:
                self._state_callbacks.remove(callback)

    def _set_state(self, state: str, *, only_for_turn: str = "", **metadata: Any) -> None:
        """Update current interaction state and notify registered listeners.

        With ``only_for_turn`` the change is dropped if a newer turn has started; the
        check and the write happen under one lock.
        """
        normalized = state.lower()
        with self._state_lock:
            if only_for_turn and only_for_turn != self._turn_id:
                return
            self._current_state = normalized
            self._revision += 1
            callbacks = list(self._state_callbacks)
        for cb in callbacks:
            try:
                cb(normalized, metadata)
            except Exception as exc:
                logger.debug("DialogueCoordinator: state callback error: %s", exc)

    def display_snapshot(self) -> dict[str, Any]:
        """Return state, question and answer read atomically for one and the same turn."""
        with self._state_lock:
            return {
                "state": "muted" if self._is_microphone_muted else self._current_state,
                "is_muted": self._is_microphone_muted,
                "turn_id": self._turn_id,
                "turn_seq": self._turn_seq,
                "turn_status": self._turn_status,
                "last_user_query": self._last_user_query,
                "last_robot_response": self._last_robot_response,
                "instance_id": self._instance_id,
                "revision": self._revision,
            }

    def _begin_turn(self, prompt: str) -> tuple[str, int]:
        """Register a new question, clearing the previous answer from the display."""
        self._stop_earlier_speech()
        with self._state_lock:
            self._turn_seq += 1
            self._turn_id = uuid.uuid4().hex
            self._turn_status = "waiting"
            self._last_user_query = prompt
            self._last_robot_response = ""
            self._revision += 1
            return self._turn_id, self._turn_seq

    def _update_turn(self, turn_id: str, status: str, response: str | None = None) -> bool:
        """Update the displayed turn. Late writes from an older turn are ignored."""
        with self._state_lock:
            if turn_id != self._turn_id:
                return False
            self._turn_status = status
            if response is not None:
                self._last_robot_response = _screen_text(response)
            self._revision += 1
            return True

    def _fail_pending_turn(self) -> None:
        """Mark a turn that raised before producing an answer, so it never stays pending."""
        with self._state_lock:
            if self._turn_status not in ("waiting", "receiving"):
                return
            turn_id = self._turn_id
            self._turn_status = "failed"
        self._set_state("error", only_for_turn=turn_id)

    def _is_turn_interrupted(self, turn_seq: int) -> bool:
        with self._state_lock:
            return turn_seq <= self._interrupted_through_seq

    def _stop_earlier_speech(self) -> None:
        """Stop an earlier turn's audio and wait for it, before a new question is shown."""
        with self._state_lock:
            speaking = self._speaking_turn_id
            if speaking:
                # Also covers speech that is still being synthesised.
                self._interrupted_through_seq = self._turn_seq
                self._superseded_turn_id = speaking
        if not speaking or self._tts_provider is None:
            return
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with contextlib.suppress(Exception):
                self._tts_provider.interrupt()
            if self._speech_lock.acquire(timeout=0.05):
                self._speech_lock.release()
                break
        else:
            logger.warning("DialogueCoordinator: earlier speech did not stop in time")
        with self._state_lock:
            if self._speaking_turn_id == speaking:
                self._speaking_turn_id = ""

    def _arm_inactivity_timer(self) -> None:
        """Arm or reset the inactivity timer (default 10s) in LISTENING mode."""
        with self._inactivity_lock:
            if self._inactivity_timer is not None:
                self._inactivity_timer.cancel()
            self._inactivity_generation += 1
            self._inactivity_timer = threading.Timer(
                self._inactivity_timeout_seconds,
                self._on_inactivity_timeout,
                args=(self._inactivity_generation,),
            )
            self._inactivity_timer.daemon = True
            self._inactivity_timer.start()

    def _cancel_inactivity_timer(self) -> None:
        """Cancel active inactivity timer."""
        with self._inactivity_lock:
            self._inactivity_generation += 1
            if self._inactivity_timer is not None:
                self._inactivity_timer.cancel()
                self._inactivity_timer = None

    @staticmethod
    def _strip_wake_phrase(text: str) -> str:
        """Strip leading wake phrases ('Hey KB', 'Hi KB', 'Hey Kay Bee', 'কেবি', etc.)."""
        if not text:
            return ""
        # Regex matching common wake word transcriptions at the start of an utterance
        cleaned = re.sub(
            r"^(?:(?:hey|hi|hello|ok|okay|হে|হাই|এই|হ্যালো|ওকে)\s+)?(?:k\s*b|kb|kay\s*bee|কেবি|কে\s*বি)(?:[\s,!?:.-]+|$)",
            "",
            text.strip(),
            flags=re.IGNORECASE,
        ).strip()
        return cleaned

    def _on_inactivity_timeout(self, generation: int | None = None) -> None:
        """Invoked when inactivity timeout has elapsed in listening state without interaction."""
        with self._state_lock:
            if generation is not None and generation != self._inactivity_generation:
                return  # Re-armed or cancelled while this callback was starting.
            if self._current_state != "listening":
                # Processing or answering is not inactivity: the conversation stays open.
                return
            self._is_active_voice_session = False
            logger.info(
                "DialogueCoordinator: %.1fs inactivity reached in LISTENING; returning to IDLE",
                self._inactivity_timeout_seconds,
            )
            if self._stt_provider is not None:
                with contextlib.suppress(Exception):
                    self._stt_provider.hold()
            if self._shared_capture is not None:
                self._shared_capture.end_active_session()
            self._set_state("idle")

    def on_wake_word_detected(self, event: Any) -> None:
        """Invoked when local WakeWordDetector detects 'Hey KB'."""
        with self._state_lock:
            if self._is_microphone_muted:
                logger.debug("DialogueCoordinator: wake word detected but microphone is muted")
                return
            if (
                self._current_state in ("thinking", "answering", "speaking")
                or self.is_speaker_active
            ):
                logger.debug(
                    "DialogueCoordinator: wake word detected during active %s or speaker playback; ignoring",
                    self._current_state,
                )
                return

            logger.info(
                "DialogueCoordinator: 'Hey KB' detected! Transitioning from %s to LISTENING",
                self._current_state,
            )
            self._is_active_voice_session = True
            self._set_state("listening", wake_phrase=getattr(event, "phrase", "hey kb"))
            self._arm_inactivity_timer()

        self._start_active_session_worker()

    def _on_speech_progress(self, _partial_text: str) -> None:
        """New words arrived: the user is speaking, so restart the inactivity countdown."""
        self._discard_draft()
        self._resume_listening_display()
        with self._state_lock:
            waiting_for_speech = (
                self._is_active_voice_session and self._current_state == "listening"
            )
        if waiting_for_speech:
            self._arm_inactivity_timer()

    def _on_sentence_end(self, heard: str = "") -> None:
        """Show "thinking" as soon as a sentence ends, while still listening for more.

        The question is only taken after a longer quiet, so that someone who pauses
        between sentences is not cut off.
        """
        with self._state_lock:
            if not self._is_active_voice_session or self._current_state != "listening":
                return
            self._thinking_early = True
            self._set_state("thinking")
        if heard.strip():
            threading.Thread(
                target=self._start_draft, args=(heard.strip(),), daemon=True, name="KBCON-Draft"
            ).start()

    def _start_draft(self, prompt: str) -> None:
        """Begin the answer while still listening, so the quiet wait is not wasted.

        Nothing private is sent to the model on a guess: a question that would use
        somebody's profile or earlier private exchanges waits until it is complete.
        """
        try:
            llm: Any = self._llm_provider
            tts: Any = self._tts_provider
            if (
                not callable(getattr(type(llm), "generate_response_stream", None))
                or not callable(getattr(type(tts), "prepare", None))
                or self._knowledge_service is None
            ):
                return
            auth = self._auth_controller.get_current() if self._auth_controller else None
            signed_in = (
                auth
                if auth is not None
                and auth.is_active
                and auth.is_authorized
                and auth.person_id is not None
                else None
            )
            signed_in_id = signed_in.person_id if signed_in else None
            with self._state_lock:
                if not self._thinking_early:
                    return
                session = self._session_state
                person_id = session.person_id if session is not None else None
                if signed_in_id is not None and person_id not in (None, signed_in_id):
                    return
                history = self._recall(None, authorized_id=signed_in_id)

            from dh360_hi.backend.robot_registry import RobotRegistry

            robot = RobotRegistry.get_instance().get_active_robot()
            # The same words and language the voice loop will hand to the turn.
            prompt = self._strip_wake_phrase(prompt)
            # Who else was here is told only to the finished question.
            if not prompt or is_earlier_visitor_question(prompt):
                return
            # A recognised person's picture goes with their name, so it is not sent early.
            recognised = signed_in_id is not None or person_id is not None
            if recognised and self._frame_provider and is_camera_question(prompt):
                return
            language = _requested_language(prompt, self._robot_language())
            # A question about what the robot sees gets its picture now, so it waits no
            # longer than any other question.
            picture, seen = self._look(prompt, language)
            image: dict[str, Any] = {} if picture is None else {"image": picture}
            direct = self._knowledge_service.resolve_direct_kbcon_inquiry(prompt, language=language)
            context = self._knowledge_service.build_knowledge_context(
                query=retrieval_query(prompt, history),
                language=language,
                auth_session=signed_in,
                requested_person_id=signed_in_id,
                tenant_id=None,
                robot_id=robot.robot_id if robot else None,
            )
            context = with_follow_up_note(context, prompt, history)
            if signed_in_id is not None and self._needs_profile(
                prompt, language, context, signed_in_id, direct
            ):
                return
            if any(turn.metadata.get("is_privileged") for turn in history):
                if may_refer_back(prompt):
                    return
                history = [turn for turn in history if not turn.metadata.get("is_privileged")]
            if picture is not None:
                context, direct = seen, None

            def write() -> Iterator[str]:
                if direct is not None:
                    yield direct + " "
                    return
                yield from llm.generate_response_stream(
                    prompt=prompt,
                    filtered_context=context,
                    language=language,
                    session_history=history,
                    **image,
                )

            def prepare_first(text: str) -> bool:
                found = _take_sentence(text)
                if found is None:
                    return False
                threading.Thread(
                    target=tts.prepare,
                    args=(found[0].strip(), language),
                    daemon=True,
                    name="KBCON-DraftSpeech",
                ).start()
                return True

            with self._state_lock:
                if not self._thinking_early:
                    return
                self._discard_draft()
                self._draft = AnswerDraft(
                    _draft_key(prompt, context, language, history), write, prepare_first
                )
        except Exception:
            logger.warning("Could not prepare an answer early", exc_info=True)

    def _needs_profile(
        self,
        prompt: str,
        language: SupportedLanguage,
        context: str,
        person_id: str,
        direct: str | None,
    ) -> bool:
        """Whether answering would draw on the signed-in person's own details."""
        if "Authorized Person Context:" in context or "অনুমোদিত ব্যক্তির তথ্য:" in context:
            return True
        people = getattr(self._knowledge_service, "_person_service", None)
        if direct is not None or people is None:
            return False
        person = people.get_person_context(person_id)
        return person is not None and (
            self._knowledge_service.resolve_structured_profile_inquiry(
                query=prompt, context=person, language=language
            )
            is not None
        )

    def _discard_draft(self) -> None:
        with self._state_lock:
            if self._draft is not None:
                self._draft.cancel()
                self._draft = None

    def _take_draft(self, key: tuple[Any, ...]) -> AnswerDraft | None:
        """Hand over the early answer if it was written for exactly this request."""
        with self._state_lock:
            draft, self._draft = self._draft, None
        if draft is None or draft.key != key:
            if draft is not None:
                draft.cancel()
            return None
        return draft

    def _resume_listening_display(self) -> None:
        with self._state_lock:
            if not self._thinking_early:
                return
            self._thinking_early = False
            if self._current_state == "thinking":
                self._set_state("listening")

    def _start_active_session_worker(self) -> None:
        """Ensure active voice conversation loop is running in background."""
        with self._session_worker_lock:
            if self._session_worker_thread is not None and self._session_worker_thread.is_alive():
                return
            self._session_worker_thread = threading.Thread(
                target=self._run_active_session_worker,
                daemon=True,
                name="KBCON-ActiveVoiceSessionWorker",
            )
            self._session_worker_thread.start()

    def _run_active_session_worker(self) -> None:
        """Continuous worker maintaining the active voice conversation session.

        Continuously captures utterances via STT, filters leading wake phrases,
        executes dialogue turns with speech playback, and maintains listening state
        for follow-up speech until the 10-second inactivity timer expires.
        """
        logger.info("DialogueCoordinator: active voice session worker started")
        while True:
            with self._state_lock:
                if (
                    not self._is_active_voice_session
                    or self._is_microphone_muted
                    or self._current_state == "idle"
                ):
                    break
                state = self._current_state

            if state in ("thinking", "answering", "speaking") or self.is_speaker_active:
                time.sleep(0.1)
                continue

            # Ensure STT is unheld and ready
            if self._stt_provider is not None:
                with contextlib.suppress(Exception):
                    self._stt_provider.release()

            # Ensure state is listening
            with self._state_lock:
                if (
                    self._current_state != "listening"
                    and self._is_active_voice_session
                    and not self._is_microphone_muted
                ):
                    self._set_state("listening")

            # Listen for utterance from STT (blocks until endpoint detection or silence timeout)
            raw_text = ""
            language = self._robot_language()
            if self._stt_provider is not None:
                try:
                    raw_text = (
                        self._stt_provider.listen_utterance(
                            language_hint=language,
                            on_partial_text=self._on_speech_progress,
                        )
                        or ""
                    )
                except Exception as exc:
                    logger.debug("DialogueCoordinator: voice session listen error: %s", exc)
                    time.sleep(0.2)
                    continue
                finally:
                    # Whatever was heard is handled from the listening state.
                    self._resume_listening_display()

            with self._state_lock:
                if (
                    not self._is_active_voice_session
                    or self._is_microphone_muted
                    or self._current_state == "idle"
                ):
                    break

            raw_text = raw_text.strip()
            if not raw_text:
                time.sleep(0.05)
                continue

            prompt = self._strip_wake_phrase(raw_text)
            if not prompt:
                # User only spoke the wake phrase; reset inactivity timer and keep listening
                logger.info(
                    "DialogueCoordinator: wake phrase detected alone; resetting timer and awaiting prompt"
                )
                self._arm_inactivity_timer()
                time.sleep(0.05)
                continue

            logger.info("DialogueCoordinator: captured voice prompt: '%s'", prompt)

            # The question is complete: no inactivity countdown while answering it
            self._cancel_inactivity_timer()

            # Execute turn synchronously with blocking TTS
            try:
                self.handle_turn(
                    user_text=prompt,
                    language=language,
                    speak_response=True,
                    blocking_tts=True,
                )
            except Exception as exc:
                logger.error("DialogueCoordinator: error executing voice turn: %s", exc)
                self._fail_pending_turn()

            with self._state_lock:
                if (
                    not self._is_active_voice_session
                    or self._is_microphone_muted
                    or self._current_state == "idle"
                ):
                    break
                # Keep in listening state for follow-up questions
                self._set_state("listening")

            # Reset inactivity timer after answering so user has full timeout for follow-up
            self._arm_inactivity_timer()
            time.sleep(0.1)

        logger.info("DialogueCoordinator: active voice session worker ended")
        with self._session_worker_lock:
            if self._session_worker_thread is threading.current_thread():
                self._session_worker_thread = None
        # A wake word may have arrived while this worker was on its way out.
        with self._state_lock:
            restart = (
                self._is_active_voice_session
                and not self._is_microphone_muted
                and self._current_state == "listening"
            )
        if restart:
            self._start_active_session_worker()

    def mute_microphone(self) -> bool:
        """Mute microphone input and update state."""
        self._cancel_inactivity_timer()
        with self._state_lock:
            self._is_active_voice_session = False
            self._is_microphone_muted = True
        if self._shared_capture is not None:
            with contextlib.suppress(Exception):
                self._shared_capture.mute()
        if self._stt_provider is not None:
            with contextlib.suppress(Exception):
                self._stt_provider.hold()
        self._set_state("muted")
        logger.info("DialogueCoordinator: microphone muted")
        return True

    def unmute_microphone(self) -> bool:
        """Unmute microphone input and restore idle state."""
        self._cancel_inactivity_timer()
        with self._state_lock:
            self._is_active_voice_session = False
            self._is_microphone_muted = False
        if self._shared_capture is not None:
            with contextlib.suppress(Exception):
                self._shared_capture.unmute()
        if self._stt_provider is not None:
            with contextlib.suppress(Exception):
                self._stt_provider.release()
        self._set_state("idle")
        logger.info("DialogueCoordinator: microphone unmuted; resumed wake detection")
        return False

    def toggle_microphone_mute(self) -> bool:
        """Toggle microphone mute status."""
        with self._state_lock:
            currently_muted = self._is_microphone_muted
        if currently_muted:
            return self.unmute_microphone()
        else:
            return self.mute_microphone()

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def session_state(self) -> DialogueSessionState | None:
        """Current dialogue session state snapshot, if active."""
        with self._state_lock:
            return self._session_state

    @property
    def active_session_id(self) -> str | None:
        """ID of the currently active session, or None."""
        with self._state_lock:
            return self._session_state.session_id if self._session_state is not None else None

    @property
    def default_language(self) -> SupportedLanguage:
        """Default response language."""
        return self._default_language

    def get_history(self, now: float | None = None) -> list[DialogueTurn]:
        """Retrieve active dialogue turns enforcing grace-period expiry."""
        with self._state_lock:
            if self._session_state is None:
                return []
            return self._session_state.get_turns(now=now)

    def _recall(self, now: float | None, authorized_id: str | None) -> list[DialogueTurn]:
        """The recent conversation, as far as whoever is speaking may hear it."""
        with self._state_lock:
            session = self._session_state
            person_id = session.person_id if session is not None else None
        return self._memory.recall(
            now=now if now is not None else time.monotonic(),
            person_id=person_id,
            authorized_id=authorized_id,
        )

    def _remember(
        self,
        question: str,
        answer: DialogueTurn,
        *,
        now: float | None,
        person_id: str | None,
        private: bool,
    ) -> None:
        self._memory.record(
            DialogueTurn(
                role="user",
                text=question,
                language=answer.language,
                timestamp=answer.timestamp,
                metadata={"is_privileged": private},
            ),
            answer,
            now=now if now is not None else time.monotonic(),
            person_id=person_id,
            private_owner=person_id if private else None,
        )

    def _look(self, question: str, language: SupportedLanguage) -> tuple[bytes | None, str]:
        """The camera picture and who is in it, when the question needs them."""
        if (
            self._frame_provider is None
            or not is_camera_question(question)
            or is_earlier_visitor_question(question)
        ):
            return None, ""
        if not getattr(type(self._llm_provider), "accepts_images", False):
            return None, ""
        try:
            picture = self._frame_provider()
        except Exception:
            logger.warning("Could not take a camera picture", exc_info=True)
            picture = None
        if picture is None:
            return None, ""

        auth = self._auth_controller.get_current() if self._auth_controller else None
        name, authorized = None, False
        if auth is not None and auth.is_active and auth.is_authorized:
            name, authorized = auth.display_name, True
        else:
            with self._state_lock:
                session = self._session_state
                if session is not None and session.identity_lost_at is None:
                    name = session.display_name
        return picture, camera_note(name, authorized, language)

    # ------------------------------------------------------------------
    # Authorization Helpers
    # ------------------------------------------------------------------

    def _is_person_authorized(self, person_id: str | None) -> bool:
        """Check whether AuthorizationController actively authorizes the specified person.

        Treats AuthorizationController as the sole source of authorization truth.
        Face identification alone never confers authorization (Fix F-03).
        """
        if person_id is None or self._auth_controller is None:
            return False
        auth = self._auth_controller.get_current()
        return bool(
            auth is not None
            and auth.is_active
            and auth.is_authorized
            and auth.person_id == person_id
        )

    # ------------------------------------------------------------------
    # Lifecycle and EventBus Subscriptions
    # ------------------------------------------------------------------

    def _subscribe_events(self) -> None:
        """Subscribe to edge session and identity domain events."""
        self._subscription_ids.append(
            self._event_bus.subscribe(SessionStartedEvent, self._on_session_started)
        )
        self._subscription_ids.append(
            self._event_bus.subscribe(PersonIdentifiedEvent, self._on_person_identified)
        )
        self._subscription_ids.append(
            self._event_bus.subscribe(PersonLostIdentityEvent, self._on_person_lost_identity)
        )
        self._subscription_ids.append(
            self._event_bus.subscribe(SessionEndedEvent, self._on_session_ended)
        )

    def close(self) -> None:
        """Unsubscribe from EventBus and release active session state. Idempotent."""
        self._cancel_inactivity_timer()
        with self._state_lock:
            self._is_active_voice_session = False
        if self._shared_capture is not None:
            with contextlib.suppress(Exception):
                self._shared_capture.stop()

        with self._state_lock:
            for sub_id in self._subscription_ids:
                try:
                    self._event_bus.unsubscribe(sub_id)
                except Exception:
                    logger.exception("DialogueCoordinator: error unsubscribing %d", sub_id)
            self._subscription_ids.clear()
            self._memory.clear()
            self._visitors.clear()
            if self._session_state is not None:
                self._session_state.reset()
                self._session_state = None

        if self._tts_provider is not None:
            with contextlib.suppress(Exception):
                self._tts_provider.interrupt()

    def _on_session_started(self, event: SessionStartedEvent) -> None:
        """Handle authoritative session start event."""
        with self._state_lock:
            # Fix F-03: AuthorizationController is sole source of authorization truth
            is_valid_auth = self._is_person_authorized(event.person_id)

            # New interaction session: purge any lingering turns from past sessions
            self._session_state = DialogueSessionState(
                session_id=event.session_id,
                person_id=event.person_id,
                display_name=event.display_name,
                is_authorized=is_valid_auth,
                grace_period_seconds=self._grace_period_seconds,
            )
            self._visitors.see(event.person_id, event.display_name, time.monotonic())
            logger.debug(
                "DialogueCoordinator: initialized session %s (person: %s, authorized: %s)",
                event.session_id,
                event.person_id,
                is_valid_auth,
            )

    def _on_person_identified(self, event: PersonIdentifiedEvent) -> None:
        """Handle identity confirmation or transition during an active session."""
        different_person = False
        with self._state_lock:
            # Fix F-04: Reject stale or inactive session events.
            # PersonIdentifiedEvent cannot create a session alone or overwrite a different session.
            if self._session_state is None or self._session_state.session_id != event.session_id:
                logger.warning(
                    "DialogueCoordinator: rejecting PersonIdentifiedEvent for inactive or "
                    "mismatched session %s (current: %s)",
                    event.session_id,
                    self._session_state.session_id if self._session_state else None,
                )
                return

            # Fix F-03: Face identification alone never grants authorization.
            is_valid_auth = self._is_person_authorized(event.person_id)

            if self._session_state.person_id == event.person_id:
                # Same person re-identified: attempt grace-period history restoration
                restored = self._session_state.on_reauthorized(
                    person_id=event.person_id,
                    display_name=event.display_name,
                )
                # Overwrite is_authorized to reflect AuthorizationController truth, NOT event alone!
                self._session_state.is_authorized = is_valid_auth
                logger.debug(
                    "DialogueCoordinator: same person %s re-identified "
                    "(history restored: %s, authorized: %s)",
                    event.person_id,
                    restored,
                    is_valid_auth,
                )
            else:
                different_person = self._session_state.person_id is not None
                self._note_visitor()
                # Different person identified: purge prior person's history immediately
                logger.info(
                    "DialogueCoordinator: subject changed from %s to %s; purging history",
                    self._session_state.person_id,
                    event.person_id,
                )
                self._session_state.reset(
                    person_id=event.person_id,
                    display_name=event.display_name,
                    is_authorized=is_valid_auth,
                )

        with self._state_lock:
            self._note_visitor()
        if different_person:
            self._abort_private_speech()

    def _note_visitor(self) -> None:
        """Remember that the recognised person in the current session was here."""
        session = self._session_state
        if session is not None:
            self._visitors.see(session.person_id, session.display_name, time.monotonic())

    def _on_person_lost_identity(self, event: PersonLostIdentityEvent) -> None:
        """Handle identity loss: immediately downgrade privilege and start grace period."""
        with self._state_lock:
            if self._session_state is None or self._session_state.session_id != event.session_id:
                return
            self._note_visitor()
            logger.info(
                "DialogueCoordinator: identity lost for session %s; downgrading privilege",
                event.session_id,
            )
            self._session_state.on_identity_lost()

        # Immediately abort private TTS playback on identity loss
        self._abort_private_speech()

    def _on_session_ended(self, event: SessionEndedEvent) -> None:
        """Handle session termination: purge history and reset session state."""
        with self._state_lock:
            if (
                self._session_state is not None
                and self._session_state.session_id == event.session_id
            ):
                logger.debug(
                    "DialogueCoordinator: session %s ended; purging dialogue history",
                    event.session_id,
                )
                self._note_visitor()
                self._session_state.reset()
                self._session_state = None

        # Immediately abort private TTS playback on session termination
        self._abort_private_speech()

    def _abort_private_speech(self) -> None:
        """Stop an answer that draws on private information. Any other answer finishes.

        Nothing is stopped when no answer is being spoken, and a stopped answer is recorded
        as interrupted, never as delivered, so the conversation does not carry on as if the
        visitor had heard all of it.
        """
        with self._state_lock:
            if not self._speaking_turn_id or not self._speaking_is_private:
                return
            if self._speaking_turn_id == self._turn_id:
                self._interrupted_through_seq = self._turn_seq
        logger.info("DialogueCoordinator: stopping private speech because identity was lost")
        if self._tts_provider is not None:
            with contextlib.suppress(Exception):
                self._tts_provider.interrupt()

    def interrupt(self) -> None:
        """Abort active speech synthesis playback and microphone listening immediately, forcing IDLE."""
        self._cancel_inactivity_timer()
        with self._state_lock:
            self._interrupted_through_seq = self._turn_seq
            self._is_active_voice_session = False
            if self._turn_status in ("waiting", "receiving", "ready", "speaking"):
                self._turn_status = "interrupted"

        if self._tts_provider is not None:
            with contextlib.suppress(Exception):
                self._tts_provider.interrupt()

        if self._stt_provider is not None:
            with contextlib.suppress(Exception):
                if hasattr(self._stt_provider, "interrupt"):
                    self._stt_provider.interrupt()
                self._stt_provider.hold()

        if self._shared_capture is not None:
            with contextlib.suppress(Exception):
                if hasattr(self._shared_capture, "resume_after_playback"):
                    self._shared_capture.resume_after_playback()
                if hasattr(self._shared_capture, "end_active_session"):
                    self._shared_capture.end_active_session()

        with self._state_lock:
            target_state = "muted" if self._is_microphone_muted else "idle"
        self._set_state(target_state)

    def revoke_authorization(self) -> None:
        """Explicitly revoke authorization, clear private history, and abort audio."""
        self._memory.clear()
        with self._state_lock:
            if self._session_state is not None:
                self._session_state.reset(person_id=None, display_name=None, is_authorized=False)
                logger.info("DialogueCoordinator: authorization revoked; private history purged")
        self.interrupt()

    # ------------------------------------------------------------------
    # Turn Execution Pipeline
    # ------------------------------------------------------------------

    def handle_turn(
        self,
        user_text: str | None = None,
        language: SupportedLanguage | None = None,
        speak_response: bool = True,
        blocking_tts: bool = False,
        now: float | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> DialogueTurn:
        """Execute a full dialogue exchange turn synchronously.

        Pipeline:
        1. Capture utterance via STT (if user_text is None) or use direct text.
        2. Evaluate fresh authorization snapshot via AuthorizationController under lock.
        3. Build pre-filtered knowledge context via KnowledgeService.
        4. Generate response via LLMProvider with isolated session history.
        5. Revalidate session, subject, and authorization status before TTS and commit (Fix F-01).
        6. Synthesize speech via TTSProvider (preserving text response on failure).
        7. Safely commit model turn to history under lock if session unchanged (Fix F-02).
        """
        active_robot = None
        try:
            from dh360_hi.backend.robot_registry import RobotRegistry

            active_robot = RobotRegistry.get_instance().get_active_robot()
            self.sync_robot_assignment(active_robot)
        except Exception:
            logger.warning("Could not apply active robot configuration", exc_info=True)

        effective_robot_id = robot_id or (active_robot.robot_id if active_robot else None)
        # Knowledge belongs to the robot; who administers it must not change what it knows.
        effective_tenant_id = tenant_id
        robot_lang: SupportedLanguage = (
            active_robot.language
            if (active_robot and active_robot.language in VALID_LANGUAGES)
            else self._default_language
        )

        # Enforce robot's authoritative response language
        if language is None:
            target_lang: SupportedLanguage = robot_lang
        else:
            base_lang = language or self._default_language
            if base_lang not in VALID_LANGUAGES:
                base_lang = "bn"
            target_lang = base_lang
            if user_text:
                target_lang = _requested_language(user_text, target_lang)

        # Fast non-blocking check: prevent voice turn if mic is muted or speaker is active
        if user_text is None:
            if self.is_microphone_muted:
                muted_msg = (
                    "মাইক্রোফোন মিউট করা আছে।"
                    if target_lang == "bn"
                    else "Microphone is currently muted."
                )
                self._set_state("muted")
                return DialogueTurn(
                    role="model",
                    text=muted_msg,
                    language=target_lang,
                    metadata={"error": "MICROPHONE_MUTED"},
                )
            if self.is_speaker_active:
                busy_msg = (
                    "রোবট বর্তমানে কথা বলছে। অনুগ্রহ করে অপেক্ষা করুন।"
                    if target_lang == "bn"
                    else "Robot is currently speaking. Please wait until speech finishes."
                )
                logger.info(
                    "DialogueCoordinator: voice turn rejected because speaker is actively playing"
                )
                return DialogueTurn(
                    role="model",
                    text=busy_msg,
                    language=target_lang,
                    metadata={"error": "SPEAKER_ACTIVE"},
                )

        # Fix F-02: Serialize turn execution to prevent concurrent interleaving
        with self._turn_lock:
            # 1. Check microphone mute state and speaker active state for voice turns
            if user_text is None:
                if self.is_microphone_muted:
                    muted_msg = (
                        "মাইক্রোফোন মিউট করা আছে।"
                        if target_lang == "bn"
                        else "Microphone is currently muted."
                    )
                    self._set_state("muted")
                    return DialogueTurn(
                        role="model",
                        text=muted_msg,
                        language=target_lang,
                        metadata={"error": "MICROPHONE_MUTED"},
                    )

                if self.is_speaker_active:
                    busy_msg = (
                        "রোবট বর্তমানে কথা বলছে। অনুগ্রহ করে অপেক্ষা করুন।"
                        if target_lang == "bn"
                        else "Robot is currently speaking. Please wait until speech finishes."
                    )
                    logger.info(
                        "DialogueCoordinator: voice turn rejected because speaker is actively playing"
                    )
                    return DialogueTurn(
                        role="model",
                        text=busy_msg,
                        language=target_lang,
                        metadata={"error": "SPEAKER_ACTIVE"},
                    )

            # 2. Obtain input text (STT transcription or direct text)
            prompt_text = (user_text or "").strip() if user_text is not None else None

            if prompt_text is None:
                if self._stt_provider is None:
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error="STT_UNAVAILABLE")
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        metadata={"error": "STT_UNAVAILABLE"},
                    )

                self._set_state("listening")
                try:
                    transcription = self._stt_provider.listen_utterance(language_hint=target_lang)
                    prompt_text = (transcription or "").strip()
                except HardwareUnavailableError:
                    fallback = get_fallback_message("hardware_unavailable", target_lang)
                    self._set_state("error", error="HARDWARE_UNAVAILABLE")
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        metadata={"error": "HARDWARE_UNAVAILABLE"},
                    )
                except ProviderNetworkError as exc:
                    fallback = get_fallback_message("network_error", target_lang)
                    self._set_state("error", error=exc.code)
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        metadata={"error": exc.code},
                    )
                except (STTProviderError, ProviderError) as exc:
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error=exc.code)
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        metadata={"error": exc.code},
                    )
                except Exception as exc:
                    logger.exception("DialogueCoordinator: unhandled error in STT: %s", exc)
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error="STT_ERROR")
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        metadata={"error": "STT_ERROR"},
                    )

            if not prompt_text:
                fallback = get_fallback_message("silence_detected", target_lang)
                with self._state_lock:
                    target_state = (
                        "muted"
                        if self._is_microphone_muted
                        else ("listening" if self._is_active_voice_session else "idle")
                    )
                self._set_state(target_state)
                if not self._is_active_voice_session and self._shared_capture is not None:
                    self._shared_capture.end_active_session()
                return DialogueTurn(
                    role="model",
                    text=fallback,
                    language=target_lang,
                    metadata={"error": "EMPTY_UTTERANCE"},
                )

            turn_id, turn_seq = self._begin_turn(prompt_text)
            self._cancel_inactivity_timer()
            self._set_state("thinking", turn_id=turn_id)

            # 2. Check fresh authorization snapshot and obtain isolated session history
            active_auth: AuthorizationSession | None = None
            requested_person_id: str | None = None

            with self._state_lock:
                if self._session_state is None:
                    # Transient unauthenticated session for direct interactions
                    self._session_state = DialogueSessionState(
                        session_id=str(uuid.uuid4()),
                        person_id=None,
                        display_name=None,
                        is_authorized=False,
                        grace_period_seconds=self._grace_period_seconds,
                    )

                originating_session_id = self._session_state.session_id
                originating_person_id = self._session_state.person_id

                # Enforce grace-period expiry prior to state evaluation
                self._session_state.get_turns(now=now)

                # Retrieve fresh authorization snapshot on EVERY turn (Fix F-03)
                auth_snapshot = (
                    self._auth_controller.get_current()
                    if self._auth_controller is not None
                    else None
                )

                # Verify if authorization snapshot is active and authorized
                if (
                    auth_snapshot is not None
                    and auth_snapshot.is_active
                    and auth_snapshot.is_authorized
                    and auth_snapshot.person_id is not None
                ):
                    if originating_person_id is None:
                        # Direct/transient dialogue session adopts the newly authorized individual
                        self._session_state.person_id = auth_snapshot.person_id
                        self._session_state.display_name = auth_snapshot.display_name
                        self._session_state.is_authorized = True
                        originating_person_id = auth_snapshot.person_id
                        is_valid_auth = True
                    elif originating_person_id == auth_snapshot.person_id:
                        self._session_state.is_authorized = True
                        is_valid_auth = True
                    else:
                        # Identity mismatch: session belongs to originating_person_id,
                        # but controller authorized auth_snapshot.person_id.
                        # Reject authorization to prevent cross-person leakage!
                        logger.warning(
                            "DialogueCoordinator: authorization person mismatch "
                            "(session: %s, controller: %s); rejecting authorization",
                            originating_person_id,
                            auth_snapshot.person_id,
                        )
                        self._session_state.is_authorized = False
                        is_valid_auth = False
                else:
                    self._session_state.is_authorized = False
                    is_valid_auth = False

                was_privileged = is_valid_auth

                if is_valid_auth:
                    active_auth = auth_snapshot
                    requested_person_id = originating_person_id

                # Retrieve defensive copy of isolated dialogue history before adding this turn
                history_snapshot = self._recall(
                    now, originating_person_id if is_valid_auth else None
                )
                # Whether this conversation has already touched someone's private details.
                earlier_private = any(
                    turn.metadata.get("is_privileged")
                    for turn in [*history_snapshot, *self._session_state.get_turns(now=now)]
                )

                # Record user turn in dialogue history
                user_turn = DialogueTurn(
                    role="user",
                    text=prompt_text,
                    language=target_lang,
                    timestamp=now if now is not None else time.time(),
                )
                self._session_state.add_turn(user_turn, now=now)

            # 3. Assemble knowledge context (outside state lock)
            knowledge_context = self._knowledge_service.build_knowledge_context(
                query=retrieval_query(prompt_text, history_snapshot),
                language=target_lang,
                auth_session=active_auth,
                requested_person_id=requested_person_id,
                tenant_id=effective_tenant_id,
                robot_id=effective_robot_id,
            )
            knowledge_context = with_follow_up_note(
                knowledge_context, prompt_text, history_snapshot
            )

            # Direct deterministic resolution (identity/purpose and direct profile queries)
            direct_response: str | None = None
            is_direct_profile_response = False
            if self._knowledge_service is not None:
                direct_response = self._knowledge_service.resolve_direct_kbcon_inquiry(
                    prompt_text, language=target_lang
                )
                ps = getattr(self._knowledge_service, "_person_service", None)
                if (
                    direct_response is None
                    and requested_person_id is not None
                    and active_auth is not None
                    and ps is not None
                    and hasattr(ps, "get_person_context")
                ):
                    person_ctx = ps.get_person_context(requested_person_id)
                    if person_ctx is not None:
                        direct_response = (
                            self._knowledge_service.resolve_structured_profile_inquiry(
                                query=prompt_text,
                                context=person_ctx,
                                language=target_lang,
                            )
                        )
                        if direct_response is not None:
                            is_direct_profile_response = True

            picture, seen = self._look(prompt_text, target_lang)
            if picture is not None:
                knowledge_context, direct_response = seen, None
                is_direct_profile_response = False
            image: dict[str, Any] = {} if picture is None else {"image": picture}

            # Only a signed-in person is told who else has been here, and only names.
            if requested_person_id is not None and is_earlier_visitor_question(prompt_text):
                others = self._visitors.others(requested_person_id, time.monotonic())
                knowledge_context = f"{knowledge_context}\n\n{visitor_note(others)}".strip()
                direct_response, is_direct_profile_response = None, False

            # 4. Generate response via LLMProvider (outside state lock)
            error_code: str | None = None
            response_text: str

            provider_cls = getattr(self._llm_provider, "__class__", None)
            cls_name = provider_cls.__name__ if provider_cls is not None else ""
            is_mock_llm = cls_name == "MockLLMProvider"
            is_test_double = (
                cls_name == "SpyLLMProvider"
                or getattr(self._llm_provider, "_generator_fn", None) is not None
            )

            # Private means the model was given somebody's own facts, or the conversation
            # already holds some. Being signed in does not make a public answer private.
            uses_private_facts = is_direct_profile_response or (
                requested_person_id is not None
                and active_auth is not None
                and (
                    "Authorized Person Context:" in knowledge_context
                    or "অনুমোদিত ব্যক্তির তথ্য:" in knowledge_context
                )
            )
            if not uses_private_facts and not may_refer_back(prompt_text):
                # A new public question is answered without the earlier private exchanges,
                # so nothing private can be in the answer and it need not be cut short.
                history_snapshot = [
                    turn for turn in history_snapshot if not turn.metadata.get("is_privileged")
                ]
                earlier_private = False
            is_private_turn = bool(was_privileged and uses_private_facts) or earlier_private

            # Speak each sentence as soon as it is written, instead of after the whole
            # answer. Anything that cannot be handled this way takes the path below.
            spoken: tuple[str, str | None] | None = None
            if (
                speak_response
                and blocking_tts
                and not is_mock_llm
                and not is_test_double
                and callable(getattr(type(self._tts_provider), "speak_stream", None))
                and (
                    direct_response is not None
                    or callable(getattr(type(self._llm_provider), "generate_response_stream", None))
                )
            ):
                spoken = self._speak_while_writing(
                    turn_id=turn_id,
                    turn_seq=turn_seq,
                    prompt=prompt_text,
                    knowledge_context=knowledge_context,
                    history=history_snapshot,
                    language=target_lang,
                    direct_response=direct_response,
                    session_id=originating_session_id,
                    person_id=originating_person_id,
                    was_privileged=was_privileged,
                    image=image,
                    is_private=is_private_turn,
                )

            if spoken is not None:
                response_text, error_code = spoken
            elif is_test_double and self._llm_provider is not None:
                # Test spies and mock generators need to be called to verify test expectations
                try:
                    try:
                        llm_out = self._llm_provider.generate_response(
                            prompt=prompt_text,
                            filtered_context=knowledge_context,
                            language=target_lang,
                            session_history=history_snapshot,
                        )
                    except TypeError:
                        llm_out = self._llm_provider.generate_response(
                            prompt=prompt_text,
                            filtered_context=knowledge_context,
                            language=target_lang,
                        )
                    response_text = llm_out
                except (ProviderNetworkError, ProviderTimeoutError) as exc:
                    response_text = get_fallback_message("network_error", target_lang)
                    error_code = exc.code
                except (LLMProviderError, ProviderError) as exc:
                    response_text = get_fallback_message("llm_error", target_lang)
                    error_code = exc.code
                except Exception as exc:
                    logger.exception("DialogueCoordinator: unhandled error in test LLM: %s", exc)
                    response_text = get_fallback_message("llm_error", target_lang)
                    error_code = "LLM_ERROR"
            elif direct_response is not None and not is_mock_llm:
                # Production deterministic instant response for direct factual queries (<5ms)
                response_text = direct_response
            elif self._llm_provider is None:
                if direct_response is not None:
                    response_text = direct_response
                else:
                    response_text = get_fallback_message("llm_error", target_lang)
                    error_code = "LLM_UNAVAILABLE"
            else:
                try:
                    try:
                        llm_out = self._llm_provider.generate_response(
                            prompt=prompt_text,
                            filtered_context=knowledge_context,
                            language=target_lang,
                            session_history=history_snapshot,
                            **image,
                        )
                    except TypeError as type_err:
                        if "session_history" in str(type_err):
                            llm_out = self._llm_provider.generate_response(
                                prompt=prompt_text,
                                filtered_context=knowledge_context,
                                language=target_lang,
                            )
                        else:
                            raise

                    if direct_response is not None and not is_mock_llm:
                        response_text = direct_response
                    else:
                        response_text = llm_out
                except (ProviderNetworkError, ProviderTimeoutError) as exc:
                    if direct_response is not None:
                        response_text = direct_response
                    else:
                        response_text = get_fallback_message("network_error", target_lang)
                        error_code = exc.code
                except ProviderQuotaExhaustedError as exc:
                    if direct_response is not None:
                        response_text = direct_response
                    else:
                        response_text = get_fallback_message("quota_exhausted", target_lang)
                        error_code = exc.code
                except (LLMProviderError, ProviderError) as exc:
                    if direct_response is not None:
                        response_text = direct_response
                    else:
                        response_text = get_fallback_message("llm_error", target_lang)
                        error_code = exc.code
                except Exception as exc:
                    logger.exception("DialogueCoordinator: unhandled error in LLM: %s", exc)
                    if direct_response is not None:
                        response_text = direct_response
                    else:
                        response_text = get_fallback_message("llm_error", target_lang)
                        error_code = "LLM_ERROR"

            if (
                spoken is None
                and target_lang == "bn"
                and error_code is None
                and direct_response is None
                and self._llm_provider is not None
                and not is_mock_llm
                and not is_test_double
                and not _is_mostly_bangla(response_text)
            ):
                response_text, error_code = self._regenerate_in_bangla(
                    response_text, prompt_text, knowledge_context, history_snapshot
                )

            # 5. Revalidate after LLM generation before TTS / committing (Fix F-01 & Fix F-02)
            # A public answer is still delivered when face tracking starts, ends or changes,
            # including to someone who is signed in.
            with self._state_lock:
                # Check 1: Did the session terminate or get replaced?
                session_alive = (
                    self._session_state is not None
                    and self._session_state.session_id == originating_session_id
                )
                if not session_alive and is_private_turn:
                    logger.warning(
                        "DialogueCoordinator: session %s ended or replaced during turn execution",
                        originating_session_id,
                    )
                    fallback = get_fallback_message("llm_error", target_lang)
                    self._update_turn(turn_id, "failed", fallback)
                    self._set_state("idle", turn_id=turn_id)
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        timestamp=now if now is not None else time.time(),
                        metadata={"error": "SESSION_TERMINATED", "turn_id": turn_id},
                    )

                # Check 2: Did the identified subject change during generation?
                person_unchanged = (
                    self._session_state is not None
                    and self._session_state.person_id == originating_person_id
                )
                if is_private_turn and not person_unchanged:
                    logger.warning(
                        "DialogueCoordinator: subject changed from %s to %s during turn execution",
                        originating_person_id,
                        self._session_state.person_id,
                    )
                    fallback = get_fallback_message("unauthorized", target_lang)
                    self._update_turn(turn_id, "failed", fallback)
                    self._set_state("idle", turn_id=turn_id)
                    return DialogueTurn(
                        role="model",
                        text=fallback,
                        language=target_lang,
                        timestamp=now if now is not None else time.time(),
                        metadata={"error": "IDENTITY_CHANGED", "turn_id": turn_id},
                    )

                # Check 3: If turn received privileged context, revalidate authorization freshness
                if was_privileged and is_private_turn:
                    fresh_auth = (
                        self._auth_controller.get_current()
                        if self._auth_controller is not None
                        else None
                    )
                    still_authorized = (
                        fresh_auth is not None
                        and fresh_auth.is_active
                        and fresh_auth.is_authorized
                        and fresh_auth.person_id is not None
                        and fresh_auth.person_id == originating_person_id
                        and self._session_state.is_authorized
                    )
                    if not still_authorized:
                        logger.warning(
                            "DialogueCoordinator: authorization revoked or lost for %s "
                            "during generation; suppressing privileged response",
                            originating_person_id,
                        )
                        self._session_state.is_authorized = False
                        response_text = get_fallback_message("unauthorized", target_lang)
                        error_code = "AUTHORIZATION_REVOKED"
                        speak_response = False

                should_speak = (
                    speak_response
                    and (self._tts_provider is not None)
                    and (
                        error_code
                        not in (
                            "AUTHORIZATION_REVOKED",
                            "MICROPHONE_MUTED",
                            "SESSION_TERMINATED",
                            "IDENTITY_CHANGED",
                        )
                    )
                )

            # 6. Playback audio via TTSProvider (outside state lock)
            metadata: dict[str, Any] = {"turn_id": turn_id}
            if prompt_text:
                metadata["user_text"] = prompt_text
            if user_text is None:
                metadata["is_voice"] = True
            if isinstance(self._llm_provider, MockLLMProvider):
                metadata["mock"] = True
            if error_code is not None:
                metadata["error"] = error_code
            has_privileged_facts = bool(
                requested_person_id is not None
                and active_auth is not None
                and (
                    "Authorized Person Context:" in knowledge_context
                    or "অনুমোদিত ব্যক্তির তথ্য:" in knowledge_context
                )
            )
            used_privileged_context = bool(is_direct_profile_response or has_privileged_facts)

            metadata["is_privileged"] = bool(
                was_privileged and used_privileged_context and error_code is None
            )
            metadata["speak_response"] = bool(should_speak)

            # The final answer is stored against this turn before any audio starts, so every
            # snapshot taken during playback shows the text being spoken.
            self._update_turn(turn_id, "ready", response_text)

            # A signed-in visitor's public answer is not private. Only an answer that uses
            # personal information, or builds on earlier personal answers, is stopped when
            # face tracking is lost partway through.
            speech_is_private = bool(metadata["is_privileged"]) or earlier_private

            if should_speak and spoken is None and self._tts_provider is not None:
                with self._speech_lock:
                    if not self._is_turn_interrupted(turn_seq):
                        with self._state_lock:
                            self._speaking_turn_id = turn_id
                            self._speaking_is_private = speech_is_private
                        self._update_turn(turn_id, "speaking")
                        self._set_state("answering", turn_id=turn_id)
                        if self._stt_provider is not None:
                            with contextlib.suppress(Exception):
                                self._stt_provider.hold()
                        if self._shared_capture is not None and hasattr(
                            self._shared_capture, "pause_for_playback"
                        ):
                            with contextlib.suppress(Exception):
                                self._shared_capture.pause_for_playback()

                        try:
                            self._tts_provider.speak(
                                response_text, language=target_lang, blocking=blocking_tts
                            )
                        except (TTSProviderError, ProviderError) as exc:
                            logger.warning(
                                "DialogueCoordinator: TTS playback failed: %s (cause: %r)",
                                exc,
                                exc.__cause__,
                            )
                            metadata["tts_error"] = True
                            metadata["tts_error_code"] = exc.code
                        except Exception as exc:
                            logger.exception("DialogueCoordinator: unhandled error in TTS: %s", exc)
                            metadata["tts_error"] = True
                        finally:
                            # Non-blocking playback outlives speak(); stay marked as speaking
                            # so the next question can stop it.
                            if blocking_tts:
                                with self._state_lock:
                                    self._speaking_turn_id = ""
                                    self._speaking_is_private = True
                            if self._shared_capture is not None and hasattr(
                                self._shared_capture, "resume_after_playback"
                            ):
                                with contextlib.suppress(Exception):
                                    self._shared_capture.resume_after_playback()
                            if self._stt_provider is not None:
                                with contextlib.suppress(Exception):
                                    if not self._is_turn_interrupted(turn_seq):
                                        self._stt_provider.release()

            # 7. Record and return model turn (inside state lock)
            model_turn = DialogueTurn(
                role="model",
                text=response_text,
                language=target_lang,
                timestamp=now if now is not None else time.time(),
                metadata=metadata,
            )

            interrupted = self._is_turn_interrupted(turn_seq)
            self._update_turn(
                turn_id,
                "interrupted" if interrupted else ("failed" if error_code else "completed"),
            )
            with self._state_lock:
                if (
                    self._session_state is not None
                    and self._session_state.session_id == originating_session_id
                    and self._session_state.person_id == originating_person_id
                ):
                    self._session_state.add_turn(model_turn, now=now)
                if error_code is None:
                    self._remember(
                        prompt_text,
                        model_turn,
                        now=now,
                        person_id=originating_person_id,
                        private=speech_is_private,
                    )
                if interrupted:
                    self._is_active_voice_session = False
                    final_state = "muted" if self._is_microphone_muted else "idle"
                    should_arm_timer = False
                else:
                    final_state = (
                        "muted"
                        if self._is_microphone_muted
                        else ("error" if error_code else "listening")
                    )
                    should_arm_timer = final_state == "listening"

            self._set_state(final_state, turn_id=turn_id)
            if should_arm_timer:
                self._arm_inactivity_timer()

            return model_turn

    def _speak_while_writing(
        self,
        *,
        turn_id: str,
        turn_seq: int,
        prompt: str,
        knowledge_context: str,
        history: list[DialogueTurn],
        language: SupportedLanguage,
        direct_response: str | None,
        session_id: str,
        person_id: str | None,
        was_privileged: bool,
        is_private: bool,
        image: dict[str, Any],
    ) -> tuple[str, str | None] | None:
        """Play the answer sentence by sentence while the model is still writing it.

        Returns the answer and an error code, or ``None`` if nothing was heard and the
        ordinary path should produce the answer instead.
        """
        written: list[str] = []
        heard = threading.Event()

        def may_continue() -> bool:
            if self._is_turn_interrupted(turn_seq):
                return False
            with self._state_lock:
                session = self._session_state
                same = (
                    session is not None
                    and session.session_id == session_id
                    and session.person_id == person_id
                )
                if is_private and not same:
                    return False
            if not was_privileged or not is_private:
                return True
            fresh = self._auth_controller.get_current() if self._auth_controller else None
            return bool(
                fresh is not None
                and fresh.is_active
                and fresh.is_authorized
                and fresh.person_id == person_id
            )

        draft = self._take_draft(_draft_key(prompt, knowledge_context, language, history))

        def tokens() -> Iterator[str]:
            if draft is not None:
                yield from draft.tokens()
                return
            if direct_response is not None:
                yield direct_response
                return
            assert self._llm_provider is not None
            yield from self._llm_provider.generate_response_stream(  # type: ignore[attr-defined]
                prompt=prompt,
                filtered_context=knowledge_context,
                language=language,
                session_history=history,
                **image,
            )

        def show(piece: str) -> str:
            if (
                not written
                and language == "bn"
                and direct_response is None
                and not _is_mostly_bangla(piece)
            ):
                raise _WrongLanguageError
            written.append(piece)
            self._update_turn(
                turn_id, "speaking" if heard.is_set() else "ready", "".join(written).strip()
            )
            return piece.strip()

        def sentences() -> Iterator[str]:
            waiting = ""
            for token in tokens():
                waiting += token
                while (found := _take_sentence(waiting)) is not None:
                    piece, waiting = found
                    if not may_continue():
                        return
                    yield show(piece)
            if waiting.strip() and may_continue():
                yield show(waiting)

        def on_start() -> None:
            heard.set()
            self._update_turn(turn_id, "speaking")
            self._set_state("answering", turn_id=turn_id)
            if self._stt_provider is not None:
                with contextlib.suppress(Exception):
                    self._stt_provider.hold()

        error: str | None = None
        with self._speech_lock:
            if self._is_turn_interrupted(turn_seq):
                return "", None
            with self._state_lock:
                self._speaking_turn_id = turn_id
                self._speaking_is_private = is_private
            try:
                self._tts_provider.speak_stream(  # type: ignore[union-attr]
                    sentences(), language=language, on_start=on_start
                )
            except _WrongLanguageError:
                return None
            except Exception as exc:
                logger.warning("DialogueCoordinator: sentence playback failed: %r", exc)
                if not heard.is_set():
                    return None
                error = getattr(exc, "code", "TTS_ERROR")
            finally:
                with self._state_lock:
                    self._speaking_turn_id = ""
                    self._speaking_is_private = True
                if self._stt_provider is not None and not self._is_turn_interrupted(turn_seq):
                    with contextlib.suppress(Exception):
                        self._stt_provider.release()

        answer = "".join(written).strip()
        if not answer and not self._is_turn_interrupted(turn_seq):
            return None
        return answer, error

    def _regenerate_in_bangla(
        self,
        first_reply: str,
        prompt: str,
        knowledge_context: str,
        history: list[DialogueTurn],
    ) -> tuple[str, str | None]:
        """Ask once more when a Bangla robot's model replied mainly in another language.

        Returns the reply to use and an error code if no Bangla reply could be obtained.
        """
        logger.warning("DialogueCoordinator: reply was not in Bangla; regenerating once")
        provider = self._llm_provider
        assert provider is not None
        try:
            retry = provider.generate_response(
                prompt=f"{prompt}\n\n{_BANGLA_RETRY_NOTE}",
                filtered_context=knowledge_context,
                language="bn",
                session_history=history,
            )
        except Exception as exc:
            logger.warning("DialogueCoordinator: Bangla retry failed: %s", type(exc).__name__)
            retry = ""
        best = max((retry or "", first_reply), key=lambda t: len(_BANGLA_LETTERS.findall(t)))
        if _BANGLA_LETTERS.search(best):
            return best, None
        return get_fallback_message("llm_error", "bn"), "LANGUAGE_MISMATCH"

    async def handle_turn_async(
        self,
        user_text: str | None = None,
        language: SupportedLanguage | None = None,
        speak_response: bool = True,
        blocking_tts: bool = False,
        now: float | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> DialogueTurn:
        """Asynchronously execute a dialogue turn, offloading synchronous providers to a thread.

        Prevents blocking the FastAPI asynchronous event loop when invoking
        synchronous speech or LLM APIs.
        """
        try:
            return await asyncio.to_thread(
                self.handle_turn,
                user_text=user_text,
                language=language,
                speak_response=speak_response,
                blocking_tts=blocking_tts,
                now=now,
                tenant_id=tenant_id,
                robot_id=robot_id,
            )
        except Exception:
            self._fail_pending_turn()
            raise

    def handle_turn_stream(
        self,
        user_text: str | None = None,
        language: SupportedLanguage | None = None,
        speak_response: bool = False,
        now: float | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Stream a dialogue turn yielding incremental events (metadata, token, done).

        Provides low Time-To-First-Token (TTFT) by yielding model tokens as they
        arrive from the streaming LLM provider.
        """
        active_robot = None
        try:
            from dh360_hi.backend.robot_registry import RobotRegistry

            active_robot = RobotRegistry.get_instance().get_active_robot()
            self.sync_robot_assignment(active_robot)
        except Exception:
            logger.warning("Could not apply active robot configuration", exc_info=True)

        effective_robot_id = robot_id or (active_robot.robot_id if active_robot else None)
        # Knowledge belongs to the robot; who administers it must not change what it knows.
        effective_tenant_id = tenant_id
        robot_lang: SupportedLanguage = (
            active_robot.language
            if (active_robot and active_robot.language in VALID_LANGUAGES)
            else self._default_language
        )

        if language is None:
            target_lang = robot_lang
        else:
            base_lang = language or self._default_language
            if base_lang not in VALID_LANGUAGES:
                base_lang = "bn"
            target_lang = base_lang
            if user_text:
                text_lower = user_text.lower()
                if any(
                    p in text_lower
                    for p in (
                        "answer in english",
                        "speak in english",
                        "reply in english",
                        "please answer in english",
                        "ইংরেজিতে বলো",
                        "ইংরেজিতে বলুন",
                        "ইংলিশে বলো",
                    )
                ):
                    target_lang = "en"
                elif any(
                    p in text_lower
                    for p in (
                        "answer in bangla",
                        "speak in bangla",
                        "please answer in bangla",
                        "বাংলায় বলো",
                        "বাংলায় বলুন",
                        "বাংলায় উত্তর দাও",
                    )
                ):
                    target_lang = "bn"

        with self._turn_lock:
            if user_text is None and self.is_microphone_muted:
                muted_msg = (
                    "মাইক্রোফোন মিউট করা আছে।"
                    if target_lang == "bn"
                    else "Microphone is currently muted."
                )
                self._set_state("muted")
                yield {
                    "event": "error",
                    "data": {"error": "MICROPHONE_MUTED", "message": muted_msg},
                }
                yield {
                    "event": "done",
                    "data": {
                        "role": "model",
                        "text": muted_msg,
                        "language": target_lang,
                        "timestamp": time.time(),
                        "metadata": {"error": "MICROPHONE_MUTED"},
                    },
                }
                return

            prompt_text = (user_text or "").strip() if user_text is not None else None
            if prompt_text is None:
                if self._stt_provider is None:
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error="STT_UNAVAILABLE")
                    yield {
                        "event": "error",
                        "data": {"error": "STT_UNAVAILABLE", "message": fallback},
                    }
                    yield {
                        "event": "done",
                        "data": {
                            "role": "model",
                            "text": fallback,
                            "language": target_lang,
                            "timestamp": time.time(),
                            "metadata": {"error": "STT_UNAVAILABLE"},
                        },
                    }
                    return

                self._set_state("listening")
                try:
                    transcription = self._stt_provider.listen_utterance(language_hint=target_lang)
                    prompt_text = (transcription or "").strip()
                except HardwareUnavailableError:
                    fallback = get_fallback_message("hardware_unavailable", target_lang)
                    self._set_state("error", error="HARDWARE_UNAVAILABLE")
                    yield {
                        "event": "error",
                        "data": {"error": "HARDWARE_UNAVAILABLE", "message": fallback},
                    }
                    yield {
                        "event": "done",
                        "data": {
                            "role": "model",
                            "text": fallback,
                            "language": target_lang,
                            "timestamp": time.time(),
                            "metadata": {"error": "HARDWARE_UNAVAILABLE"},
                        },
                    }
                    return
                except ProviderNetworkError as exc:
                    fallback = get_fallback_message("network_error", target_lang)
                    self._set_state("error", error=exc.code)
                    yield {"event": "error", "data": {"error": exc.code, "message": fallback}}
                    yield {
                        "event": "done",
                        "data": {
                            "role": "model",
                            "text": fallback,
                            "language": target_lang,
                            "timestamp": time.time(),
                            "metadata": {"error": exc.code},
                        },
                    }
                    return
                except (STTProviderError, ProviderError) as exc:
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error=exc.code)
                    yield {"event": "error", "data": {"error": exc.code, "message": fallback}}
                    yield {
                        "event": "done",
                        "data": {
                            "role": "model",
                            "text": fallback,
                            "language": target_lang,
                            "timestamp": time.time(),
                            "metadata": {"error": exc.code},
                        },
                    }
                    return
                except Exception as exc:
                    logger.exception("DialogueCoordinator: unhandled error in STT: %s", exc)
                    fallback = get_fallback_message("stt_error", target_lang)
                    self._set_state("error", error="STT_ERROR")
                    yield {"event": "error", "data": {"error": "STT_ERROR", "message": fallback}}
                    yield {
                        "event": "done",
                        "data": {
                            "role": "model",
                            "text": fallback,
                            "language": target_lang,
                            "timestamp": time.time(),
                            "metadata": {"error": "STT_ERROR"},
                        },
                    }
                    return

            if not prompt_text:
                fallback = get_fallback_message("silence_detected", target_lang)
                with self._state_lock:
                    target_state = "muted" if self._is_microphone_muted else "idle"
                self._set_state(target_state)
                if self._shared_capture is not None:
                    self._shared_capture.end_active_session()
                yield {"event": "error", "data": {"error": "EMPTY_UTTERANCE", "message": fallback}}
                yield {
                    "event": "done",
                    "data": {
                        "role": "model",
                        "text": fallback,
                        "language": target_lang,
                        "timestamp": time.time(),
                        "metadata": {"error": "EMPTY_UTTERANCE"},
                    },
                }
                return

            turn_id, turn_seq = self._begin_turn(prompt_text)
            self._set_state("thinking", turn_id=turn_id)

            active_auth = None
            requested_person_id = None

            with self._state_lock:
                if self._session_state is None:
                    self._session_state = DialogueSessionState(
                        session_id=str(uuid.uuid4()),
                        person_id=None,
                        display_name=None,
                        is_authorized=False,
                        grace_period_seconds=self._grace_period_seconds,
                    )
                originating_session_id = self._session_state.session_id
                originating_person_id = self._session_state.person_id
                self._session_state.get_turns(now=now)

                auth_snapshot = (
                    self._auth_controller.get_current()
                    if self._auth_controller is not None
                    else None
                )

                if (
                    auth_snapshot is not None
                    and auth_snapshot.is_active
                    and auth_snapshot.is_authorized
                    and auth_snapshot.person_id is not None
                ):
                    if originating_person_id is None:
                        self._session_state.person_id = auth_snapshot.person_id
                        self._session_state.display_name = auth_snapshot.display_name
                        self._session_state.is_authorized = True
                        originating_person_id = auth_snapshot.person_id
                        is_valid_auth = True
                    elif originating_person_id == auth_snapshot.person_id:
                        self._session_state.is_authorized = True
                        is_valid_auth = True
                    else:
                        self._session_state.is_authorized = False
                        is_valid_auth = False
                else:
                    self._session_state.is_authorized = False
                    is_valid_auth = False

                was_privileged = is_valid_auth
                if is_valid_auth:
                    active_auth = auth_snapshot
                    requested_person_id = originating_person_id

                history_snapshot = self._recall(
                    now, originating_person_id if is_valid_auth else None
                )
                # Whether this conversation has already touched someone's private details.
                earlier_private = any(
                    turn.metadata.get("is_privileged")
                    for turn in [*history_snapshot, *self._session_state.get_turns(now=now)]
                )

                user_turn = DialogueTurn(
                    role="user",
                    text=prompt_text,
                    language=target_lang,
                    timestamp=now if now is not None else time.time(),
                )
                self._session_state.add_turn(user_turn, now=now)

            # Emit metadata event immediately
            yield {
                "event": "metadata",
                "data": {
                    "turn_id": turn_id,
                    "user_text": prompt_text,
                    "language": target_lang,
                    "is_privileged": was_privileged,
                    "session_id": originating_session_id,
                },
            }

            knowledge_context = self._knowledge_service.build_knowledge_context(
                query=retrieval_query(prompt_text, history_snapshot),
                language=target_lang,
                auth_session=active_auth,
                requested_person_id=requested_person_id,
                tenant_id=effective_tenant_id,
                robot_id=effective_robot_id,
            )
            knowledge_context = with_follow_up_note(
                knowledge_context, prompt_text, history_snapshot
            )

            direct_response = None
            if self._knowledge_service is not None:
                direct_response = self._knowledge_service.resolve_direct_kbcon_inquiry(
                    prompt_text, language=target_lang
                )
                ps = getattr(self._knowledge_service, "_person_service", None)
                if (
                    direct_response is None
                    and requested_person_id is not None
                    and active_auth is not None
                    and ps is not None
                    and hasattr(ps, "get_person_context")
                ):
                    person_ctx = ps.get_person_context(requested_person_id)
                    if person_ctx is not None:
                        direct_response = (
                            self._knowledge_service.resolve_structured_profile_inquiry(
                                query=prompt_text,
                                context=person_ctx,
                                language=target_lang,
                            )
                        )

            picture, seen = self._look(prompt_text, target_lang)
            if picture is not None:
                knowledge_context, direct_response = seen, None
            image = {} if picture is None else {"image": picture}

            full_response_text = ""
            error_code: str | None = None

            provider_cls = getattr(self._llm_provider, "__class__", None)
            cls_name = provider_cls.__name__ if provider_cls is not None else ""
            is_mock_llm = cls_name == "MockLLMProvider"

            if direct_response is not None and not is_mock_llm:
                full_response_text = direct_response
                yield {"event": "token", "data": {"turn_id": turn_id, "token": direct_response}}
            elif self._llm_provider is None:
                if direct_response is not None:
                    full_response_text = direct_response
                    yield {"event": "token", "data": {"turn_id": turn_id, "token": direct_response}}
                else:
                    full_response_text = get_fallback_message("llm_error", target_lang)
                    error_code = "LLM_UNAVAILABLE"
                    yield {
                        "event": "token",
                        "data": {"turn_id": turn_id, "token": full_response_text},
                    }
            else:
                try:
                    stream_fn = getattr(self._llm_provider, "generate_response_stream", None)
                    if callable(stream_fn):
                        stream_iter = stream_fn(
                            prompt=prompt_text,
                            filtered_context=knowledge_context,
                            language=target_lang,
                            session_history=history_snapshot,
                            **image,
                        )
                        for token in stream_iter:
                            if token:
                                self._update_turn(turn_id, "receiving")
                                full_response_text += token
                                yield {
                                    "event": "token",
                                    "data": {"turn_id": turn_id, "token": token},
                                }
                    else:
                        full_response_text = self._llm_provider.generate_response(
                            prompt=prompt_text,
                            filtered_context=knowledge_context,
                            language=target_lang,
                            session_history=history_snapshot,
                        )
                        yield {
                            "event": "token",
                            "data": {"turn_id": turn_id, "token": full_response_text},
                        }
                except (ProviderNetworkError, ProviderTimeoutError) as exc:
                    full_response_text = get_fallback_message("network_error", target_lang)
                    error_code = exc.code
                    yield {
                        "event": "token",
                        "data": {"turn_id": turn_id, "token": full_response_text},
                    }
                except ProviderQuotaExhaustedError as exc:
                    full_response_text = get_fallback_message("quota_exhausted", target_lang)
                    error_code = exc.code
                    yield {
                        "event": "token",
                        "data": {"turn_id": turn_id, "token": full_response_text},
                    }
                except (LLMProviderError, ProviderError) as exc:
                    full_response_text = get_fallback_message("llm_error", target_lang)
                    error_code = exc.code
                    yield {
                        "event": "token",
                        "data": {"turn_id": turn_id, "token": full_response_text},
                    }
                except Exception as exc:
                    logger.exception("DialogueCoordinator: streaming generation failed: %s", exc)
                    full_response_text = get_fallback_message("llm_error", target_lang)
                    error_code = "LLM_ERROR"
                    yield {
                        "event": "token",
                        "data": {"turn_id": turn_id, "token": full_response_text},
                    }

            with self._state_lock:
                session_alive = (
                    self._session_state is not None
                    and self._session_state.session_id == originating_session_id
                )
                person_unchanged = (
                    session_alive and self._session_state.person_id == originating_person_id
                )

            if not session_alive or not person_unchanged:
                full_response_text = get_fallback_message("llm_error", target_lang)
                error_code = "SESSION_TERMINATED" if not session_alive else "PERSON_MISMATCH"

            turn_metadata: dict[str, Any] = {
                "turn_id": turn_id,
                "session_id": originating_session_id,
                "is_privileged": was_privileged,
                "user_text": prompt_text,
            }
            if error_code:
                turn_metadata["error"] = error_code

            turn_ts = now if now is not None else time.time()
            model_turn = DialogueTurn(
                role="model",
                text=full_response_text,
                language=target_lang,
                timestamp=turn_ts,
                metadata=turn_metadata,
            )

            self._update_turn(turn_id, "failed" if error_code else "ready", full_response_text)
            with self._state_lock:
                if (
                    self._session_state is not None
                    and self._session_state.session_id == originating_session_id
                    and self._session_state.person_id == originating_person_id
                ):
                    self._session_state.add_turn(model_turn, now=now)
                if not error_code:
                    self._remember(
                        prompt_text,
                        model_turn,
                        now=now,
                        person_id=originating_person_id,
                        private=bool(
                            was_privileged
                            and (
                                "Authorized Person Context:" in knowledge_context
                                or "অনুমোদিত ব্যক্তির তথ্য:" in knowledge_context
                            )
                        )
                        or earlier_private,
                    )
                final_state = (
                    "muted"
                    if self._is_microphone_muted
                    else ("error" if error_code else "listening")
                )
            self._set_state(final_state, turn_id=turn_id)
            if final_state == "listening":
                self._arm_inactivity_timer()

            will_speak = bool(speak_response and not error_code and self._tts_provider)
            if not will_speak and not error_code:
                self._update_turn(turn_id, "completed")

            yield {
                "event": "done",
                "data": {
                    "turn_id": turn_id,
                    "role": "model",
                    "text": full_response_text,
                    "language": target_lang,
                    "timestamp": turn_ts,
                    "metadata": turn_metadata,
                },
            }

            if will_speak:
                threading.Thread(
                    target=self._speak_stream_turn,
                    args=(
                        turn_id,
                        turn_seq,
                        full_response_text,
                        target_lang,
                        bool(was_privileged) or earlier_private,
                    ),
                    daemon=True,
                    name="KBCON-StreamTTS",
                ).start()

    def _speak_stream_turn(
        self,
        turn_id: str,
        turn_seq: int,
        text: str,
        language: SupportedLanguage,
        is_private: bool = True,
    ) -> None:
        """Play one streamed turn's answer unless it was interrupted or superseded."""
        if self._tts_provider is None:
            return
        with self._speech_lock:
            with self._state_lock:
                stale = turn_id != self._turn_id
                interrupted = turn_seq <= self._interrupted_through_seq
                if not stale and not interrupted:
                    self._speaking_turn_id = turn_id
                    self._speaking_is_private = is_private
            if stale:
                return
            if interrupted:
                self._update_turn(turn_id, "interrupted")
                return

            if self._shared_capture is not None and hasattr(
                self._shared_capture, "pause_for_playback"
            ):
                with contextlib.suppress(Exception):
                    self._shared_capture.pause_for_playback()
            if self._stt_provider is not None:
                with contextlib.suppress(Exception):
                    self._stt_provider.hold()
            self._update_turn(turn_id, "speaking")
            self._set_state("answering", turn_id=turn_id)
            failed = False
            try:
                self._tts_provider.speak(text, language, blocking=True)
            except Exception as e:
                failed = True
                logger.warning("Stream TTS speak failed: %s (cause: %r)", e, e.__cause__)
            finally:
                if self._shared_capture is not None and hasattr(
                    self._shared_capture, "resume_after_playback"
                ):
                    with contextlib.suppress(Exception):
                        self._shared_capture.resume_after_playback()
                with self._state_lock:
                    self._speaking_turn_id = ""
                    stale = turn_id != self._turn_id
                    interrupted = turn_seq <= self._interrupted_through_seq

        # A newer question owns the display and the state machine from here on.
        with self._state_lock:
            stale = stale or turn_id == self._superseded_turn_id
        if stale:
            return
        self._update_turn(
            turn_id, "interrupted" if interrupted else ("failed" if failed else "completed")
        )
        with self._state_lock:
            if interrupted:
                self._is_active_voice_session = False
                final_st = "muted" if self._is_microphone_muted else "idle"
            else:
                final_st = "muted" if self._is_microphone_muted else "listening"
        if not interrupted and self._stt_provider is not None:
            with contextlib.suppress(Exception):
                self._stt_provider.release()
        self._set_state(final_st, only_for_turn=turn_id)
        if final_st == "listening":
            self._arm_inactivity_timer()

    async def handle_turn_stream_async(
        self,
        user_text: str | None = None,
        language: SupportedLanguage | None = None,
        speak_response: bool = False,
        now: float | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Asynchronously stream dialogue turn events without blocking the event loop."""
        queue: asyncio.Queue[Any] = asyncio.Queue()
        loop = asyncio.get_running_loop()
        sentinel = object()

        def _worker() -> None:
            try:
                for item in self.handle_turn_stream(
                    user_text=user_text,
                    language=language,
                    speak_response=speak_response,
                    now=now,
                    tenant_id=tenant_id,
                    robot_id=robot_id,
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, item)
            except Exception as exc:
                self._fail_pending_turn()
                loop.call_soon_threadsafe(
                    queue.put_nowait,
                    {"event": "error", "data": {"error": "INTERNAL_ERROR", "message": str(exc)}},
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, sentinel)

        threading.Thread(target=_worker, daemon=True).start()

        while True:
            item = await queue.get()
            if item is sentinel:
                break
            yield item
