"""Knowledge service for public institutional facts and authorized person context.

Invariants:
1. Public Facts Isolation: Institutional facts from CSV are accessible to anyone
   (including unidentified or unauthenticated subjects).
2. Confidential Context Protection: Personal profile details (role, office room,
   working hours, profile description) and personal Q&A pairs are strictly excluded
   by default.
3. Trusted Authorization Verification: Privileged context requires a trusted, active
   `AuthorizationSession` whose status is strictly `AuthorizationStatus.AUTHORIZED`
   and whose `person_id` matches the target `requested_person_id`.
   Untrusted flags (e.g. caller-asserted booleans) and finalized/ended sessions
   are never trusted.
4. Minimal & Relevant Exposure: Profile fields and personal Q&A pairs are only
   included when the user's query meaningfully relates to them. Stop words are
   filtered to avoid false-positive token overlaps.
5. Language Support: Supports both Bangla ('bn') and English ('en') responses.
"""

from __future__ import annotations

import contextlib
import csv
import logging
import os
import re
import shutil
import string
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dh360_hi.contracts.dialogue import SupportedLanguage

if TYPE_CHECKING:
    from dh360_hi.backend.person_service import BasePersonService, PersonContextDTO
    from dh360_hi.contracts.authorization import AuthorizationSession

logger = logging.getLogger(__name__)

# Default explicit path to the packaged knowledge.csv file (tracked seed)
DEFAULT_KNOWLEDGE_CSV_PATH = (
    Path(__file__).resolve().parent.parent
    / "integrations"
    / "eliva"
    / "resources"
    / "knowledge.csv"
)

# Persistent runtime knowledge CSV path: lives in persistent directory outside Git
RUNTIME_KNOWLEDGE_CSV_PATH = (
    Path("/home/eliva/.config/dh360/knowledge.csv")
    if Path("/home/eliva").exists()
    else (Path.home() / ".config" / "dh360" / "knowledge.csv")
)

# Legacy persistent knowledge CSV path: lives in data/ directory inside repository
LEGACY_PERSISTENT_KNOWLEDGE_CSV_PATH = Path("data") / "knowledge.csv"

# Backward compatibility alias
PERSISTENT_KNOWLEDGE_CSV_PATH = RUNTIME_KNOWLEDGE_CSV_PATH

# Common grammatical stop words in English and Bangla
STOP_WORDS: frozenset[str] = frozenset(
    {
        # English stop words
        "a",
        "an",
        "the",
        "is",
        "am",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "to",
        "at",
        "in",
        "on",
        "for",
        "from",
        "by",
        "with",
        "about",
        "of",
        "and",
        "or",
        "not",
        "no",
        "yes",
        "i",
        "me",
        "my",
        "myself",
        "we",
        "our",
        "ours",
        "you",
        "your",
        "yours",
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "it",
        "its",
        "they",
        "them",
        "their",
        "theirs",
        "this",
        "that",
        "these",
        "those",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "where",
        "when",
        "why",
        "how",
        "can",
        "could",
        "would",
        "should",
        "will",
        "shall",
        "tell",
        "please",
        "know",
        # Bangla stop words
        "কি",
        "কী",
        "কে",
        "কার",
        "কাকে",
        "কখন",
        "কোথায়",
        "কোথায়",
        "কেন",
        "কিভাবে",
        "কীভাবে",
        "কোন",
        "কোনটি",
        "এবং",
        "ও",
        "বা",
        "কিন্তু",
        "না",
        "হ্যাঁ",
        "হাঁ",
        "হয়",
        "হয়",
        "হলো",
        "হল",
        "হচ্ছে",
        "হবে",
        "ছিল",
        "ছিলেন",
        "আছে",
        "আছেন",
        "নেই",
        "একটি",
        "একটা",
        "এই",
        "ওই",
        "সে",
        "তার",
        "তাকে",
        "তাঁর",
        "তাঁকে",
        "তিনি",
        "তারা",
        "তাদের",
        "আমি",
        "আমার",
        "আমায়",
        "আমাকে",
        "আমরা",
        "আমাদের",
        "তুমি",
        "তোমার",
        "তোমাকে",
        "তোমরা",
        "তোমাদের",
        "আপনি",
        "আপনার",
        "আপনাকে",
        "আপনারা",
        "আপনাদের",
        "এর",
        "তে",
        "এ",
        "থেকে",
        "চেয়ে",
        "দ্বারা",
        "দিয়ে",
        "দিয়ে",
        "জন্য",
        "বলো",
        "বল",
        "বলুন",
    }
)

PROFILE_FIELD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "office_room": (
        "office",
        "room",
        "cabin",
        "chamber",
        "desk",
        "location",
        "sit",
        "sitting",
        "floor",
        "suite",
        "রুম",
        "রুমে",
        "রুমের",
        "কক্ষ",
        "কক্ষে",
        "কক্ষের",
        "অফিস",
        "অফিসে",
        "অফিসের",
        "চেম্বার",
        "চেম্বারে",
        "কেবিন",
        "কেবিনে",
        "ফ্লোর",
        "ফ্লোরে",
        "তলা",
        "তলায়",
        "তলায়",
        "বসেন",
        "বসার",
    ),
    "working_hours": (
        "hours",
        "working",
        "work",
        "schedule",
        "time",
        "timing",
        "available",
        "availability",
        "duty",
        "days",
        "shift",
        "কর্মঘণ্টা",
        "কর্মঘন্টা",
        "সময়সূচি",
        "সময়সূচি",
        "সময়সূচী",
        "সময়সূচী",
        "সময়",
        "সময়",
        "সময়ে",
        "সময়ে",
        "ডিউটি",
        "ডিউটির",
        "শিফট",
        "কখন বসেন",
        "কখন থাকেন",
        "কখন পাওয়া যাবে",
        "কখন পাওয়া যাবে",
        "কাজের সময়",
        "কাজের সময়",
    ),
    "department": (
        "department",
        "dept",
        "faculty",
        "discipline",
        "division",
        "unit",
        "school",
        "বিভাগ",
        "বিভাগে",
        "বিভাগের",
        "ডিপার্টমেন্ট",
        "ডিপার্টমেন্টে",
        "ডিপার্টমেন্টের",
        "অনুষদ",
        "অনুষদে",
        "অনুষদের",
    ),
    "role": (
        "role",
        "designation",
        "title",
        "position",
        "post",
        "rank",
        "job",
        "profession",
        "occupation",
        "professor",
        "lecturer",
        "dean",
        "officer",
        "assistant",
        "doctor",
        "cardiologist",
        "lead",
        "engineer",
        "পদবি",
        "পদবীর",
        "পদবিতে",
        "পদবী",
        "পদ",
        "পদে",
        "পদের",
        "দায়িত্ব",
        "দায়িত্ব",
        "দায়িত্বে",
        "ডেজিগনেশন",
        "ডেজিগনেশনে",
        "পজিশন",
        "পজিশনে",
        "হিসেবে",
        "হিসাবে",
    ),
    "profile_description": (
        "bio",
        "profile",
        "description",
        "background",
        "specialist",
        "specialty",
        "speciality",
        "expertise",
        "research",
        "experience",
        "area",
        "about me",
        "details",
        "বিবরণ",
        "বিবরণে",
        "বিশেষজ্ঞ",
        "বিশেষত্ব",
        "গবেষণা",
        "অভিজ্ঞতা",
        "প্রোফাইল",
        "প্রোফাইলের",
    ),
}

# A question is about the speaker only when it asks for something their profile holds, or
# who they are. "My" alone is not enough: "which university for my master's" is public.
_ABOUT_SELF = re.compile(
    r"\bmy (?:own )?(?:name|role|position|designation|job|title|post|department|office|room|"
    r"floor|cabin|seat|working|work hours|hours|schedule|shift|profile|details|information|info|"
    r"data|contact|phone|email|salary|identity|bio|expertise|research|lab)\b|"
    r"\bwho am i\b|\bam i (?:in|a|an|the)\b|\bdo i (?:sit|work|belong)\b|"
    r"\b(?:about|know|recogni[sz]e) me\b|"
    r"আমার (?:নাম|পদবি|বিভাগ|ডিপার্টমেন্ট|অফিস|রুম|ফ্লোর|কাজ|সময়|সময়|প্রোফাইল|তথ্য|বিস্তারিত|"
    r"পরিচয়|পরিচয়|সম্পর্কে|ব্যাপারে)|আমি (?:কে|কোন|কোথায়|কোথায়)|আমাকে (?:চেন|চিন)|নিজের"
)

SELF_REFERENTIAL_TOKENS: frozenset[str] = frozenset(
    {"i", "me", "my", "myself", "am", "আমি", "আমার", "আমায়", "আমাকে", "নিজেকে"}
)

IDENTITY_QUESTION_TOKENS: frozenset[str] = frozenset(
    {
        "who",
        "name",
        "identity",
        "profile",
        "info",
        "details",
        "information",
        "about",
        "কে",
        "নাম",
        "পরিচয়",
        "পরিচয়",
        "প্রোফাইল",
        "প্রোফাইলের",
        "তথ্য",
        "সম্পর্কে",
        "বৃত্তান্ত",
        "বিস্তারিত",
    }
)


@dataclass(frozen=True)
class PublicFact:
    """Immutable representation of a public institutional question-and-answer fact."""

    question_en: str
    answer_en: str
    question_bn: str
    answer_bn: str
    institution_type: str = "general"
    tenant_id: str | None = None
    robot_id: str | None = None
    mode_id: str | None = None
    item_id: str | None = None

    def get_question(self, language: SupportedLanguage) -> str:
        """Return question in requested language with fallback."""
        if language == "bn":
            return self.question_bn or self.question_en
        return self.question_en or self.question_bn

    def get_answer(self, language: SupportedLanguage) -> str:
        """Return answer in requested language with fallback."""
        if language == "bn":
            return self.answer_bn or self.answer_en
        return self.answer_en or self.answer_bn

    def format_fact(self, language: SupportedLanguage) -> str:
        """Format fact as question/answer pair in target language."""
        q = self.get_question(language)
        a = self.get_answer(language)
        if language == "bn":
            return f"প্রশ্ন: {q}\nউত্তর: {a}"
        return f"Question: {q}\nAnswer: {a}"


_PUNCTUATION_CHARS = string.punctuation + "।?¿!.,;:—–/\\()[]{}<>\"'`~@#$%^&*+=| "


# The office is asked for in many ways (VC, ভি.সি., ভাইস চান্সেলর, উপাচার্য) that share no
# word with each other, so word overlap alone misses the stored fact.
_VICE_CHANCELLOR_PATTERN = re.compile(
    r"(?<![\w\u0980-\u09ff])"
    r"(?:v\.?\s?c\.?(?![a-z])|vice[\s-]*chancellor|ভি\.?\s?সি|ভাইস[\s-]*চ(?:্যা|া)ন্সেল|উপাচার্য)",
    re.IGNORECASE,
)


def _mentions_vice_chancellor(text: str) -> bool:
    return bool(_VICE_CHANCELLOR_PATTERN.search(text or ""))


def _tokenize(text: str, filter_stop_words: bool = False) -> set[str]:
    """Extract lowercased word tokens with length >= 2 or 'i', optionally filtering stop words.

    Uses whitespace splitting and unicode punctuation stripping so Indic/Bengali
    combining vowel characters (matras) remain attached to their base characters.
    """
    if not text:
        return set()
    tokens = set()
    for raw_word in text.split():
        cleaned = raw_word.strip(_PUNCTUATION_CHARS).lower()
        if len(cleaned) >= 2 or cleaned == "i":
            tokens.add(cleaned)
    if filter_stop_words:
        tokens = {t for t in tokens if t not in STOP_WORDS}
    return tokens


_ASKS_WHO_YOU_ARE = re.compile(
    r"\bwho (are|r) (you|u)\b|\b(tumi|apni) (ke|k)\b|\bke (tumi|apni)\b|"
    r"(^| )(তুমি|আপনি) কে($|[ ?।])|(^| )কে (তুমি|আপনি)($|[ ?।])"
)


_NAMED_PERSON = re.compile(
    r"(?:Professor|Prof\.|Dr\.?|Mr\.|Mrs\.|Ms\.)[ ]+(?:(?:Dr|Md|Mrs|Mr)\.?[ ]+)*"
    r"((?:[A-Z][\w.'-]*[ ]?){1,4})"
)
_ASKED_ABOUT = re.compile(r"^Who is ((?:[A-Z][\w.'-]*[ ]?){2,6})\s*\?")
_ABBREVIATION = re.compile(r"\b[A-Z]{3,6}\b")


class KnowledgeService:
    """Service mediating access to public facts and authorized person context."""

    def __init__(
        self,
        person_service: BasePersonService | None = None,
        csv_path: Path | str | None = None,
        institution_type: str | None = None,
        institution_name: str | None = None,
        knowledge_mode_id: str | None = None,
    ) -> None:
        self._person_service = person_service
        self._io_lock = threading.Lock()

        if csv_path is not None:
            self._csv_path = Path(csv_path)
        else:
            env_path = os.getenv("DH360_KNOWLEDGE_CSV_PATH")
            if env_path:
                self._csv_path = Path(env_path)
            else:
                self._csv_path = RUNTIME_KNOWLEDGE_CSV_PATH
                if not self._csv_path.exists():
                    if LEGACY_PERSISTENT_KNOWLEDGE_CSV_PATH.exists():
                        try:
                            self._csv_path.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(LEGACY_PERSISTENT_KNOWLEDGE_CSV_PATH, self._csv_path)
                            with contextlib.suppress(OSError):
                                self._csv_path.chmod(0o600)
                            logger.info(
                                "Migrated legacy knowledge CSV from %s to %s",
                                LEGACY_PERSISTENT_KNOWLEDGE_CSV_PATH,
                                self._csv_path,
                            )
                        except Exception:
                            logger.warning("Failed to migrate legacy knowledge CSV")
                    elif DEFAULT_KNOWLEDGE_CSV_PATH.exists():
                        try:
                            self._csv_path.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(DEFAULT_KNOWLEDGE_CSV_PATH, self._csv_path)
                            with contextlib.suppress(OSError):
                                self._csv_path.chmod(0o600)
                            logger.info(
                                "Initialized persistent knowledge CSV at %s from template",
                                self._csv_path,
                            )
                        except Exception:
                            logger.warning("Failed to initialize persistent knowledge template")

        self._public_facts: list[PublicFact] = []
        # True once a provisioned robot record drives the active mode. From then on the
        # persisted settings below are only a mirror of that assignment, never a source.
        self._is_robot_bound = False

        # Resolve persistent institution settings and knowledge mode
        resolved_type = institution_type
        resolved_name = institution_name
        resolved_mode = knowledge_mode_id

        if self._person_service is not None:
            repo = getattr(self._person_service, "repository", None) or getattr(
                self._person_service, "_repository", None
            )
            if repo is not None and hasattr(repo, "ensure_builtin_knowledge_seeded"):
                with contextlib.suppress(Exception):
                    repo.ensure_builtin_knowledge_seeded()

            if resolved_mode is None:
                try:
                    val = self._person_service.get_setting("knowledge_mode_id")
                    resolved_mode = val if isinstance(val, str) else None
                except Exception:
                    resolved_mode = None

            if resolved_type is None:
                try:
                    val = self._person_service.get_setting("institution_type")
                    resolved_type = val if isinstance(val, str) else None
                except Exception:
                    resolved_type = None

            if resolved_name is None:
                try:
                    val = self._person_service.get_setting("institution_name")
                    resolved_name = val if isinstance(val, str) else None
                except Exception:
                    resolved_name = None

        if resolved_mode is None:
            resolved_mode = (
                "hosp-square"
                if resolved_type in ("clinic", "hospital", "healthcare", "medical")
                else "univ-ewu"
            )

        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        if resolved_mode in BUILTIN_MODE_MAP:
            b_mode = BUILTIN_MODE_MAP[resolved_mode]
            if not resolved_type:
                resolved_type = b_mode.category
            if not resolved_name:
                resolved_name = b_mode.name

        self._active_mode_id: str | None = resolved_mode
        self._institution_type = self._normalize_institution_type(
            resolved_type if isinstance(resolved_type, str) else "university"
        )
        self._institution_name = resolved_name.strip() if isinstance(resolved_name, str) else ""
        with self._io_lock:
            self._load_public_facts_unlocked()

    @staticmethod
    def _normalize_institution_type(inst_type: str | None) -> str:
        """Standardize institution mode to 'university' or 'clinic'."""
        cleaned = (inst_type or "").strip().lower()
        if cleaned in ("clinic", "hospital", "healthcare", "medical"):
            return "clinic"
        if cleaned in ("university", "campus", "academic", "education"):
            return "university"
        return "university"

    @property
    def institution_type(self) -> str:
        """Active institution configuration ('university' or 'clinic')."""
        return self._institution_type

    @property
    def institution_name(self) -> str:
        """Configured institution name string."""
        return self._institution_name

    @property
    def active_mode_id(self) -> str | None:
        """Active institution knowledge mode ID."""
        return self._active_mode_id

    @property
    def is_robot_bound(self) -> bool:
        """Whether the active mode is dictated by the local robot's persisted assignment."""
        return self._is_robot_bound

    def _find_mode_record(self, mode_id: str) -> Any:
        """Look up a mode in the repository, falling back to the built-in catalogue."""
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        repo = getattr(self._person_service, "repository", None) or getattr(
            self._person_service, "_repository", None
        )
        record = None
        if repo is not None and hasattr(repo, "get_knowledge_mode"):
            record = repo.get_knowledge_mode(mode_id)
        return record if record is not None else BUILTIN_MODE_MAP.get(mode_id)

    def apply_robot_assignment(self, robot: Any) -> bool:
        """Follow the local robot's authoritative ``knowledge_mode_id``.

        A missing, unknown or category-incompatible assignment leaves the robot with no
        institution mode (only general knowledge). Unprovisioned devices are ignored.

        Returns:
            True when the active mode, institution or binding changed.
        """
        robot_id = getattr(robot, "robot_id", None)
        if not isinstance(robot_id, str) or robot_id in ("", "UNPROVISIONED"):
            return False

        category = getattr(robot, "category", "institution")
        mode_id = getattr(robot, "knowledge_mode_id", None)
        record = self._find_mode_record(mode_id) if mode_id else None
        required = "clinic" if category == "healthcare" else "university"
        if record is not None and self._normalize_institution_type(record.category) != required:
            record = None

        target_mode = mode_id if record is not None else None
        target_name = record.name if record is not None else ""

        with self._io_lock:
            changed = (
                not self._is_robot_bound
                or self._active_mode_id != target_mode
                or self._institution_type != required
                or self._institution_name != target_name
            )
            if not changed:
                return False
            self._is_robot_bound = True
            self._active_mode_id = target_mode
            self._institution_type = required
            self._institution_name = target_name
            self._load_public_facts_unlocked()

        if self._person_service is not None:
            try:
                self._person_service.set_setting("knowledge_mode_id", target_mode or "")
                self._person_service.set_setting("institution_type", required)
                self._person_service.set_setting("institution_name", target_name)
            except Exception:
                logger.exception("Failed to mirror robot knowledge assignment to repository")

        logger.info(
            "Knowledge mode now follows robot '%s' assignment: %s", robot_id, target_mode or "none"
        )
        return True

    def set_institution(self, institution_type: str, institution_name: str = "") -> None:
        """Update active institution configuration, persist to database, and reload knowledge."""
        self._institution_type = self._normalize_institution_type(institution_type)
        self._institution_name = (institution_name or "").strip()
        if self._institution_type == "clinic" and (
            not self._active_mode_id or self._active_mode_id.startswith("univ-")
        ):
            self._active_mode_id = "hosp-square"
        elif self._institution_type == "university" and (
            not self._active_mode_id or self._active_mode_id.startswith("hosp-")
        ):
            self._active_mode_id = "univ-ewu"
        if self._person_service is not None:
            try:
                self._person_service.set_setting("institution_type", self._institution_type)
                self._person_service.set_setting("institution_name", self._institution_name)
                if self._active_mode_id:
                    self._person_service.set_setting("knowledge_mode_id", self._active_mode_id)
            except Exception:
                logger.exception("Failed to persist institution settings to repository")
        self.reload()

    def set_knowledge_mode(self, mode_id: str) -> None:
        """Set active institution knowledge mode, update persona details, persist, and reload."""
        cleaned_id = mode_id.strip()
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        mode_record = None
        repo = getattr(self._person_service, "repository", None) or getattr(
            self._person_service, "_repository", None
        )
        if repo is not None and hasattr(repo, "get_knowledge_mode"):
            mode_record = repo.get_knowledge_mode(cleaned_id)

        if mode_record is None and cleaned_id in BUILTIN_MODE_MAP:
            mode_record = BUILTIN_MODE_MAP[cleaned_id]

        self._active_mode_id = cleaned_id
        if mode_record is not None:
            self._institution_type = self._normalize_institution_type(mode_record.category)
            self._institution_name = mode_record.name

        if self._person_service is not None:
            try:
                self._person_service.set_setting("knowledge_mode_id", self._active_mode_id)
                self._person_service.set_setting("institution_type", self._institution_type)
                self._person_service.set_setting("institution_name", self._institution_name)
            except Exception:
                logger.exception("Failed to persist knowledge mode settings to repository")

        self.reload()

    def _ensure_storage_ready(self, for_write: bool = False) -> None:
        """Ensure active CSV path exists and has initial data if newly provisioned."""
        if self._csv_path.exists():
            return

        if (
            for_write
            or self._csv_path in (RUNTIME_KNOWLEDGE_CSV_PATH, LEGACY_PERSISTENT_KNOWLEDGE_CSV_PATH)
        ) and DEFAULT_KNOWLEDGE_CSV_PATH.exists():
            try:
                self._csv_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(DEFAULT_KNOWLEDGE_CSV_PATH, self._csv_path)
                with contextlib.suppress(OSError):
                    self._csv_path.chmod(0o600)
                logger.info(
                    "Initialized persistent knowledge CSV at %s from template", self._csv_path
                )
            except Exception:
                logger.warning("Failed to copy packaged knowledge template to %s", self._csv_path)

    def _load_public_facts_unlocked(self) -> None:
        """Load public institutional facts from repository (or CSV fallback)."""
        facts: list[PublicFact] = []
        # A robot with no assigned mode gets general knowledge only. Without this guard an
        # empty mode filter would return every institution's documents.
        unassigned = self._is_robot_bound and not self._active_mode_id

        # 1. Attempt loading from SQLite repository if available
        repo = getattr(self._person_service, "repository", None) or getattr(
            self._person_service, "_repository", None
        )

        loaded_from_repo = False
        if repo is not None and hasattr(repo, "list_knowledge_items"):
            try:
                if hasattr(repo, "ensure_builtin_knowledge_seeded"):
                    repo.ensure_builtin_knowledge_seeded()

                db_items = repo.list_knowledge_items(
                    mode_id=self._active_mode_id, include_general=True
                )
                if unassigned:
                    db_items = [it for it in db_items if it.mode_id in (None, "general")]
                if not db_items and self._active_mode_id:
                    from dh360_hi.backend.institution_profiles import BUILTIN_KNOWLEDGE_ITEMS

                    db_items = [
                        it for it in BUILTIN_KNOWLEDGE_ITEMS if it.mode_id == self._active_mode_id
                    ]

                if db_items or unassigned:
                    for it in db_items:
                        facts.append(
                            PublicFact(
                                question_en=it.question_en,
                                answer_en=it.answer_en,
                                question_bn=it.question_bn,
                                answer_bn=it.answer_bn,
                                institution_type=self._institution_type,
                                tenant_id=it.tenant_id,
                                robot_id=it.robot_id,
                                mode_id=it.mode_id,
                                item_id=it.item_id,
                            )
                        )
                    loaded_from_repo = True
                    logger.info(
                        "Loaded %d public facts for mode '%s' from repository",
                        len(facts),
                        self._active_mode_id,
                    )
            except Exception:
                logger.exception("Failed to load knowledge facts from repository")

        # 2. If not loaded from repository, load from CSV
        if not loaded_from_repo:
            self._ensure_storage_ready(for_write=False)
            if self._csv_path.exists():
                try:
                    with open(self._csv_path, encoding="utf-8-sig") as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            if not row:
                                continue
                            q_en = row.get("Question (English)", "").strip()
                            a_en = row.get("Answer (English)", "").strip()
                            q_bn = row.get("প্রশ্ন (বাংলা)", "").strip()
                            a_bn = row.get("উত্তর (বাংলা)", "").strip()

                            row_type = (row.get("Institution Type") or "").strip().lower()
                            if not row_type:
                                row_type = "university"
                            elif row_type in ("clinic", "hospital", "healthcare", "medical"):
                                row_type = "clinic"
                            elif row_type in ("university", "campus", "academic", "education"):
                                row_type = "university"

                            row_tenant = (row.get("tenant_id") or "").strip() or None
                            row_robot = (row.get("robot_id") or "").strip() or None
                            row_mode = (
                                row.get("mode_id") or row.get("knowledge_mode_id") or ""
                            ).strip() or None

                            if ((q_en and a_en) or (q_bn and a_bn)) and (
                                (row_mode and row_mode == self._active_mode_id)
                                or (
                                    not row_mode
                                    and (
                                        row_type == "general"
                                        or (not unassigned and row_type == self._institution_type)
                                    )
                                )
                            ):
                                facts.append(
                                    PublicFact(
                                        question_en=q_en,
                                        answer_en=a_en,
                                        question_bn=q_bn,
                                        answer_bn=a_bn,
                                        institution_type=row_type,
                                        tenant_id=row_tenant,
                                        robot_id=row_robot,
                                        mode_id=row_mode or self._active_mode_id,
                                        item_id=row.get("id"),
                                    )
                                )
                    logger.info(
                        "Loaded %d public facts for mode '%s' from %s",
                        len(facts),
                        self._institution_type,
                        self._csv_path,
                    )
                except Exception:
                    logger.exception("Failed to load knowledge CSV from %s", self._csv_path)

        self._public_facts = facts

    def _load_public_facts(self) -> None:
        """Thread-safe public facts loader."""
        with self._io_lock:
            self._load_public_facts_unlocked()

    def reload(self) -> int:
        """Reload public institutional facts from the CSV file and return the count."""
        with self._io_lock:
            self._load_public_facts_unlocked()
            return len(self._public_facts)

    @property
    def csv_path(self) -> Path:
        """Active path to the loaded knowledge CSV file."""
        return self._csv_path

    @staticmethod
    def _parse_item_index(item_id: str) -> int | None:
        """Parse numerical row index from 'kb-X' or integer string."""
        s = (item_id or "").strip()
        if s.lower().startswith("kb-"):
            s = s[3:]
        try:
            val = int(s)
            return val - 1 if val > 0 else None
        except ValueError:
            return None

    def _read_all_raw_rows_unlocked(self) -> tuple[list[dict[str, str]], bool]:
        """Read all rows from the active CSV file in original order (must hold _io_lock)."""
        self._ensure_storage_ready(for_write=False)
        if not self._csv_path.exists():
            return [], False

        rows: list[dict[str, str]] = []
        needs_migration = False

        with open(self._csv_path, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row:
                    continue
                row_id = (row.get("id") or row.get("ID") or row.get("Id") or "").strip()
                if not row_id:
                    row_id = str(uuid.uuid4())
                    needs_migration = True

                rows.append(
                    {
                        "id": row_id,
                        "Question (English)": (row.get("Question (English)") or "").strip(),
                        "Answer (English)": (row.get("Answer (English)") or "").strip(),
                        "প্রশ্ন (বাংলা)": (row.get("প্রশ্ন (বাংলা)") or "").strip(),
                        "উত্তর (বাংলা)": (row.get("উত্তর (বাংলা)") or "").strip(),
                        "Institution Type": (row.get("Institution Type") or "general")
                        .strip()
                        .lower(),
                        "tenant_id": (row.get("tenant_id") or "").strip(),
                        "robot_id": (row.get("robot_id") or "").strip(),
                    }
                )

        return rows, needs_migration

    def _atomic_write_rows_unlocked(self, rows: list[dict[str, str]]) -> None:
        """Write rows atomically using a temp file and backup (must hold _io_lock)."""
        # Switch to persistent runtime path on first write if pointing to packaged resource
        if self._csv_path == DEFAULT_KNOWLEDGE_CSV_PATH and not os.getenv(
            "DH360_KNOWLEDGE_CSV_PATH"
        ):
            RUNTIME_KNOWLEDGE_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
            self._csv_path = RUNTIME_KNOWLEDGE_CSV_PATH

        target_path = self._csv_path
        target_path.parent.mkdir(parents=True, exist_ok=True)

        # 1. Create backup if target file exists
        if target_path.exists():
            backup_path = target_path.with_suffix(".csv.bak")
            try:
                shutil.copy2(target_path, backup_path)
                with contextlib.suppress(OSError):
                    backup_path.chmod(0o600)
            except Exception:
                logger.warning("Could not create backup of knowledge CSV at %s", backup_path)

        # 2. Write to temporary file
        temp_path = target_path.with_suffix(".csv.tmp")
        fieldnames = [
            "id",
            "Question (English)",
            "Answer (English)",
            "প্রশ্ন (বাংলা)",
            "উত্তর (বাংলা)",
            "Institution Type",
            "tenant_id",
            "robot_id",
        ]
        with open(temp_path, mode="w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            for r in rows:
                writer.writerow(r)
            f.flush()
            os.fsync(f.fileno())

        # 3. Secure file permissions and atomic replacement
        try:
            temp_path.chmod(0o600)
        except OSError:
            pass
        os.replace(temp_path, target_path)
        try:
            target_path.chmod(0o600)
        except OSError:
            pass

    def _find_row_index(self, rows: list[dict[str, str]], item_id: str) -> int | None:
        """Find row index matching stable UUID id, with legacy index fallback."""
        cleaned_id = (item_id or "").strip()
        if not cleaned_id:
            return None
        # 1. Match stable UUID
        for idx, r in enumerate(rows):
            if r.get("id") == cleaned_id:
                return idx
        # 2. Backward compatibility fallback for legacy 'kb-X' or integer strings
        fallback_idx = self._parse_item_index(cleaned_id)
        if fallback_idx is not None and 0 <= fallback_idx < len(rows):
            return fallback_idx
        return None

    def get_all_facts(
        self,
        query: str | None = None,
        institution_type: str | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return all raw knowledge facts with stable IDs and optional filtering."""
        with self._io_lock:
            rows, needs_migration = self._read_all_raw_rows_unlocked()
            if (
                needs_migration
                and rows
                and (
                    self._csv_path != DEFAULT_KNOWLEDGE_CSV_PATH or os.getenv("DH360_MIGRATE_SEED")
                )
            ):
                try:
                    self._atomic_write_rows_unlocked(rows)
                except Exception:
                    logger.warning("Could not persist migrated UUIDs back to %s", self._csv_path)

            cleaned_query = (query or "").strip().lower()
            target_type: str | None = (institution_type or "").strip().lower()
            if target_type in ("all", "*", ""):
                target_type = None

            facts: list[dict[str, Any]] = []
            for idx, row in enumerate(rows):
                row_tenant = (row.get("tenant_id") or "").strip()
                row_robot = (row.get("robot_id") or "").strip()

                # Multi-tenant scoping: exclude other tenants' rows
                if tenant_id and row_tenant and row_tenant != tenant_id:
                    continue

                # Multi-robot scoping:
                # If robot_id is provided, only return rows explicitly belonging to that robot,
                # or shared institutional baseline rows (unassigned to tenant and unassigned to robot).
                if robot_id:
                    if row_robot and row_robot != robot_id:
                        continue
                    if row_tenant and not row_robot:
                        # Private tenant fact unassigned to a robot: include if same tenant
                        pass
                elif row_robot and not tenant_id:
                    # System query without tenant: preserve all
                    pass

                q_en = row.get("Question (English)", "")
                a_en = row.get("Answer (English)", "")
                q_bn = row.get("প্রশ্ন (বাংলা)", "")
                a_bn = row.get("উত্তর (বাংলা)", "")
                itype = row.get("Institution Type", "general")
                if itype not in ("university", "clinic", "general"):
                    if itype in ("hospital", "healthcare", "medical"):
                        itype = "clinic"
                    elif itype in ("academic", "campus", "education"):
                        itype = "university"
                    else:
                        itype = "general"

                if target_type and itype != target_type:
                    continue

                if cleaned_query:
                    searchable = f"{q_en} {a_en} {q_bn} {a_bn}".lower()
                    if cleaned_query not in searchable:
                        continue

                facts.append(
                    {
                        "id": row.get("id") or str(uuid.uuid4()),
                        "index": idx,
                        "question_en": q_en,
                        "answer_en": a_en,
                        "question_bn": q_bn,
                        "answer_bn": a_bn,
                        "institution_type": itype,
                        "tenant_id": row_tenant,
                        "robot_id": row_robot,
                    }
                )
            return facts

    def get_fact_by_id(
        self,
        item_id: str,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Fetch a single knowledge entry by stable UUID ID or legacy index."""
        with self._io_lock:
            rows, needs_migration = self._read_all_raw_rows_unlocked()
            if (
                needs_migration
                and rows
                and (
                    self._csv_path != DEFAULT_KNOWLEDGE_CSV_PATH or os.getenv("DH360_MIGRATE_SEED")
                )
            ):
                try:
                    self._atomic_write_rows_unlocked(rows)
                except Exception:
                    pass

            target_idx = self._find_row_index(rows, item_id)
            if target_idx is None:
                return None
            r = rows[target_idx]
            row_tenant = (r.get("tenant_id") or "").strip()
            row_robot = (r.get("robot_id") or "").strip()
            if tenant_id and row_tenant and row_tenant != tenant_id:
                return None
            if robot_id and row_robot and row_robot != robot_id:
                return None
            itype = r.get("Institution Type", "general")
            if itype not in ("university", "clinic", "general"):
                itype = (
                    "clinic"
                    if itype in ("hospital", "healthcare", "medical")
                    else (
                        "university" if itype in ("academic", "campus", "education") else "general"
                    )
                )
            return {
                "id": r.get("id") or str(uuid.uuid4()),
                "index": target_idx,
                "question_en": r.get("Question (English)", ""),
                "answer_en": r.get("Answer (English)", ""),
                "question_bn": r.get("প্রশ্ন (বাংলা)", ""),
                "answer_bn": r.get("উত্তর (বাংলা)", ""),
                "institution_type": itype,
                "tenant_id": row_tenant,
                "robot_id": row_robot,
            }

    def add_fact(
        self,
        question_en: str = "",
        answer_en: str = "",
        question_bn: str = "",
        answer_bn: str = "",
        institution_type: str = "general",
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        """Add a new institutional fact with persistent UUID, persist to CSV, and reload memory."""
        q_en = (question_en or "").strip()
        a_en = (answer_en or "").strip()
        q_bn = (question_bn or "").strip()
        a_bn = (answer_bn or "").strip()

        if not ((q_en and a_en) or (q_bn and a_bn)):
            raise ValueError(
                "Knowledge entry must have at least one complete Question and Answer pair in English or Bangla."
            )

        itype = (institution_type or "general").strip().lower()
        if itype not in ("university", "clinic", "general"):
            itype = (
                "clinic"
                if itype in ("hospital", "healthcare", "medical")
                else ("university" if itype in ("academic", "campus", "education") else "general")
            )

        with self._io_lock:
            rows, _ = self._read_all_raw_rows_unlocked()
            new_id = str(uuid.uuid4())
            new_row = {
                "id": new_id,
                "Question (English)": q_en,
                "Answer (English)": a_en,
                "প্রশ্ন (বাংলা)": q_bn,
                "উত্তর (বাংলা)": a_bn,
                "Institution Type": itype,
                "tenant_id": (tenant_id or "").strip(),
                "robot_id": (robot_id or "").strip(),
            }
            rows.append(new_row)
            self._atomic_write_rows_unlocked(rows)
            self._load_public_facts_unlocked()

            new_idx = len(rows) - 1
            return {
                "id": new_id,
                "index": new_idx,
                "question_en": q_en,
                "answer_en": a_en,
                "question_bn": q_bn,
                "answer_bn": a_bn,
                "institution_type": itype,
                "tenant_id": (tenant_id or "").strip(),
                "robot_id": (robot_id or "").strip(),
            }

    def update_fact(
        self,
        item_id: str,
        question_en: str | None = None,
        answer_en: str | None = None,
        question_bn: str | None = None,
        answer_bn: str | None = None,
        institution_type: str | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing knowledge entry by stable UUID ID, persist to CSV, and reload memory."""
        with self._io_lock:
            rows, _ = self._read_all_raw_rows_unlocked()
            idx = self._find_row_index(rows, item_id)
            if idx is None:
                raise KeyError(f"Knowledge item '{item_id}' not found.")

            current = rows[idx]
            row_tenant = (current.get("tenant_id") or "").strip()
            row_robot = (current.get("robot_id") or "").strip()
            if tenant_id:
                if not row_tenant:
                    raise PermissionError(
                        "Institutional baseline knowledge facts cannot be modified by tenant administrators."
                    )
                if row_tenant != tenant_id:
                    raise KeyError(f"Knowledge item '{item_id}' not found.")
            if robot_id and row_robot and row_robot != robot_id:
                raise KeyError(f"Knowledge item '{item_id}' not found.")

            q_en = (
                current.get("Question (English)", "")
                if question_en is None
                else question_en.strip()
            )
            a_en = current.get("Answer (English)", "") if answer_en is None else answer_en.strip()
            q_bn = current.get("প্রশ্ন (বাংলা)", "") if question_bn is None else question_bn.strip()
            a_bn = current.get("উত্তর (বাংলা)", "") if answer_bn is None else answer_bn.strip()

            if not ((q_en and a_en) or (q_bn and a_bn)):
                raise ValueError(
                    "Knowledge entry must have at least one complete Question and Answer pair in English or Bangla."
                )

            if institution_type is not None:
                itype = institution_type.strip().lower()
                if itype not in ("university", "clinic", "general"):
                    itype = (
                        "clinic"
                        if itype in ("hospital", "healthcare", "medical")
                        else (
                            "university"
                            if itype in ("academic", "campus", "education")
                            else "general"
                        )
                    )
            else:
                itype = current.get("Institution Type", "general")

            current_id = current.get("id") or str(uuid.uuid4())
            final_robot = (robot_id if robot_id is not None else row_robot).strip()
            rows[idx] = {
                "id": current_id,
                "Question (English)": q_en,
                "Answer (English)": a_en,
                "প্রশ্ন (বাংলা)": q_bn,
                "উত্তর (বাংলা)": a_bn,
                "Institution Type": itype,
                "tenant_id": row_tenant or (tenant_id or "").strip(),
                "robot_id": final_robot,
            }
            self._atomic_write_rows_unlocked(rows)
            self._load_public_facts_unlocked()

            return {
                "id": current_id,
                "index": idx,
                "question_en": q_en,
                "answer_en": a_en,
                "question_bn": q_bn,
                "answer_bn": a_bn,
                "institution_type": itype,
                "tenant_id": rows[idx]["tenant_id"],
                "robot_id": rows[idx]["robot_id"],
            }

    def delete_fact(
        self,
        item_id: str,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> bool:
        """Delete an existing knowledge entry by stable UUID ID from CSV and reload memory."""
        with self._io_lock:
            rows, _ = self._read_all_raw_rows_unlocked()
            idx = self._find_row_index(rows, item_id)
            if idx is None:
                raise KeyError(f"Knowledge item '{item_id}' not found.")

            row_tenant = (rows[idx].get("tenant_id") or "").strip()
            row_robot = (rows[idx].get("robot_id") or "").strip()
            if tenant_id:
                if not row_tenant:
                    raise PermissionError(
                        "Institutional baseline knowledge facts cannot be deleted by tenant administrators."
                    )
                if row_tenant != tenant_id:
                    raise KeyError(f"Knowledge item '{item_id}' not found.")
            if robot_id and row_robot and row_robot != robot_id:
                raise KeyError(f"Knowledge item '{item_id}' not found.")

            rows.pop(idx)
            self._atomic_write_rows_unlocked(rows)
            self._load_public_facts_unlocked()
            return True

    @property
    def public_facts_count(self) -> int:
        """Return the number of loaded public facts."""
        return len(self._public_facts)

    def speech_terms(self) -> list[str]:
        """Names from the public facts, to help speech recognition spell them.

        Only public facts are used: registered people's names are never sent.
        """
        texts: list[str] = []
        for fact in self._public_facts:
            if self._active_mode_id and fact.mode_id not in (
                None,
                "",
                "general",
                self._active_mode_id,
            ):
                continue
            texts += [fact.question_en, fact.answer_en, fact.question_bn, fact.answer_bn]

        from dh360_hi.backend.institution_profiles import (
            BUILTIN_KNOWLEDGE_ITEMS,
            BUILTIN_MODE_MAP,
        )

        # The built-in profile names the institution's leaders even when the robot's own
        # facts do not.
        mode = BUILTIN_MODE_MAP.get(self._active_mode_id or "")
        if mode is not None:
            texts += [
                text
                for item in BUILTIN_KNOWLEDGE_ITEMS
                if item.mode_id == mode.mode_id
                for text in (item.question_en, item.answer_en)
            ]

        # Titles that are otherwise heard as similar words ("voice control").
        terms = ["KB", "KBCON", "কেবিকন", "Vice Chancellor", "Pro Vice Chancellor", "Registrar"]
        if self._institution_name:
            terms.append(self._institution_name)
        if mode is not None and mode.short_name:
            terms.append(mode.short_name)
        for text in texts:
            terms += _ASKED_ABOUT.findall(text or "")
            terms += _NAMED_PERSON.findall(text or "")
            terms += _ABBREVIATION.findall(text or "")

        chosen: list[str] = []
        size = 0
        for term in dict.fromkeys(t.strip(" .") for t in terms):
            # Well inside the service's limit; a longer request is refused outright.
            if size + len(term) > 2500:
                break
            chosen.append(term)
            size += len(term)
        return chosen

    def get_public_facts(
        self,
        query: str,
        language: SupportedLanguage = "bn",
        max_results: int = 3,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> list[str]:
        """Search and format relevant public institutional facts for the given query.

        Args:
            query: User utterance or inquiry text.
            language: Target language ('bn' or 'en').
            max_results: Maximum number of matched facts to return.
            tenant_id: Optional tenant UUID for multi-tenant scoping.
            robot_id: Optional robot ID for robot-specific scoping.

        Returns:
            List of formatted fact strings. Empty if no query or no matches found.
        """
        query_tokens = _tokenize(query, filter_stop_words=True)
        asks_vice_chancellor = _mentions_vice_chancellor(query)
        if not query_tokens and not asks_vice_chancellor:
            return []

        scored_matches: list[tuple[int, PublicFact]] = []
        for fact in self._public_facts:
            # Multi-tenant and multi-robot isolation:
            if tenant_id and fact.tenant_id and fact.tenant_id != tenant_id:
                continue
            if robot_id and fact.robot_id and fact.robot_id != robot_id:
                continue
            if fact.robot_id and not robot_id:
                continue
            # Mode isolation:
            if (
                self._active_mode_id
                and fact.mode_id
                and fact.mode_id not in (self._active_mode_id, "general")
            ):
                continue
            # Tokenize meaningful text fields of the fact
            fact_tokens = (
                _tokenize(fact.question_en, filter_stop_words=True)
                | _tokenize(fact.answer_en, filter_stop_words=True)
                | _tokenize(fact.question_bn, filter_stop_words=True)
                | _tokenize(fact.answer_bn, filter_stop_words=True)
            )
            overlap = len(query_tokens & fact_tokens)
            if asks_vice_chancellor:
                # Facts about the office outrank facts that only share filler words.
                if _mentions_vice_chancellor(f"{fact.question_en} {fact.question_bn}"):
                    overlap += 100
                elif _mentions_vice_chancellor(f"{fact.answer_en} {fact.answer_bn}"):
                    overlap += 50
            if overlap > 0:
                scored_matches.append((overlap, fact))

        # Sort descending by match score
        scored_matches.sort(key=lambda x: x[0], reverse=True)
        return [fact.format_fact(language) for _, fact in scored_matches[:max_results]]

    @staticmethod
    def _matches_field_keywords(field_name: str, query_text: str, query_tokens: set[str]) -> bool:
        """Check if query matches field keywords via token intersection or substring stem matching."""
        keywords = PROFILE_FIELD_KEYWORDS.get(field_name, ())
        if any(kw in query_tokens for kw in keywords):
            return True
        q_lower = query_text.lower()
        return any(kw in q_lower for kw in keywords)

    def get_privileged_context(
        self,
        requested_person_id: str,
        auth_session: AuthorizationSession | None,
        language: SupportedLanguage = "bn",
        query: str | None = None,
    ) -> list[str]:
        """Retrieve privileged personal profile and Q&A context for an authorized individual.

        CRITICAL SECURITY INVARIANTS:
        1. `auth_session` MUST be a valid `AuthorizationSession` instance from DH360.
        2. `auth_session.is_active` MUST be True (session is still active and not finalized).
        3. `auth_session.is_authorized` MUST be True (status == AUTHORIZED).
        4. `auth_session.person_id` MUST exactly match `requested_person_id`.
        5. If query has no meaningful tokens and is not a self-referential identity inquiry,
           returns an empty list immediately.
        6. Only returns fields and Q&A pairs meaningfully relevant to the query.

        Args:
            requested_person_id: Target person UUID whose context is requested.
            auth_session: Trusted DH360 AuthorizationSession snapshot.
            language: Target language ('bn' or 'en').
            query: Optional user query to filter relevant personal facts and Q&A pairs.

        Returns:
            List of formatted privileged personal facts.
        """
        # 1. Verify authorization boundary
        from dh360_hi.contracts.authorization import AuthorizationSession, AuthorizationStatus

        if (
            auth_session is None
            or not isinstance(auth_session, AuthorizationSession)
            or not auth_session.is_active
            or not auth_session.is_authorized
            or auth_session.status is not AuthorizationStatus.AUTHORIZED
            or auth_session.person_id != requested_person_id
            or not requested_person_id
            or not requested_person_id.strip()
        ):
            return []

        if self._person_service is None:
            return []

        # 2. Retrieve person context from repository via PersonService
        context: PersonContextDTO | None = self._person_service.get_person_context(
            requested_person_id
        )
        if context is None:
            return []

        # 3. Analyze query tokens to ensure only meaningfully relevant fields are returned
        query_text = (query or "").strip()
        meaningful_query_tokens = _tokenize(query_text, filter_stop_words=True)
        raw_query_tokens = _tokenize(query_text, filter_stop_words=False)

        # Self-referential identity inquiry (e.g. "who am i", "my name", "আমি কে", "আমার নাম", "আমার প্রোফাইলের তথ্য")
        has_self_token = bool(_ABOUT_SELF.search(query_text.lower()))
        has_id_token = bool(raw_query_tokens & IDENTITY_QUESTION_TOKENS) or any(
            any(id_kw in t for id_kw in ("প্রোফাইল", "তথ্য", "পরিচয়", "পরিচয়", "profile", "ident"))
            for t in raw_query_tokens
        )
        is_self_identity_query = has_self_token and has_id_token

        name = context.preferred_name or context.display_name
        name_tokens = _tokenize(name, filter_stop_words=True)

        # Named identity inquiry about the authorized person
        # (e.g. "who is Apurbo", "tell me about Apurbo", "Apurbo কে")
        # The whole name: sharing one part of it with someone else is not being asked about.
        names_speaker = bool(name_tokens) and name_tokens <= meaningful_query_tokens
        is_named_identity_query = bool(
            names_speaker
            and (
                raw_query_tokens & IDENTITY_QUESTION_TOKENS
                or any(
                    kw in raw_query_tokens
                    for kw in (
                        "about",
                        "details",
                        "info",
                        "information",
                        "tell",
                        "কে",
                        "সম্পর্কে",
                        "সম্পর্কেও",
                        "তথ্য",
                        "বলো",
                        "বল",
                        "বলুন",
                    )
                )
            )
        )

        is_identity_query = is_self_identity_query or is_named_identity_query

        # If query has no meaningful tokens and is not an identity inquiry, expose nothing
        if not meaningful_query_tokens and not is_identity_query:
            return []

        facts: list[str] = []
        include_name = is_identity_query or bool(meaningful_query_tokens & name_tokens)

        # Check role
        asked_role = self._matches_field_keywords("role", query_text, raw_query_tokens)
        if context.role:
            role_tokens = _tokenize(context.role, filter_stop_words=True)
            if asked_role or bool(meaningful_query_tokens & role_tokens) or is_identity_query:
                include_name = True
                label = "পদবি" if language == "bn" else "Role"
                facts.append(f"{label}: {context.role}")
        elif asked_role or is_identity_query:
            include_name = True
            label = "পদবি" if language == "bn" else "Role"
            not_rec = (
                "প্রোফাইলে কোনো পদবি উল্লেখ নেই" if language == "bn" else "Not recorded in profile"
            )
            facts.append(f"{label}: {not_rec}")

        # Check department
        asked_dept = self._matches_field_keywords("department", query_text, raw_query_tokens)
        if context.department:
            dept_tokens = _tokenize(context.department, filter_stop_words=True)
            if asked_dept or bool(meaningful_query_tokens & dept_tokens) or is_identity_query:
                include_name = True
                label = "বিভাগ" if language == "bn" else "Department"
                facts.append(f"{label}: {context.department}")
        elif asked_dept or is_identity_query:
            include_name = True
            label = "বিভাগ" if language == "bn" else "Department"
            not_rec = (
                "প্রোফাইলে কোনো বিভাগ উল্লেখ নেই" if language == "bn" else "Not recorded in profile"
            )
            facts.append(f"{label}: {not_rec}")

        # Check office_room
        asked_room = self._matches_field_keywords("office_room", query_text, raw_query_tokens)
        if context.office_room:
            room_tokens = _tokenize(context.office_room, filter_stop_words=True)
            if asked_room or bool(meaningful_query_tokens & room_tokens) or is_identity_query:
                include_name = True
                label = "অফিস রুম" if language == "bn" else "Office Room"
                facts.append(f"{label}: {context.office_room}")
        elif asked_room or is_identity_query:
            include_name = True
            label = "অফিস রুম" if language == "bn" else "Office Room"
            not_rec = (
                "প্রোফাইলে কোনো অফিস রুম উল্লেখ নেই" if language == "bn" else "Not recorded in profile"
            )
            facts.append(f"{label}: {not_rec}")

        # Check working_hours
        asked_hours = self._matches_field_keywords("working_hours", query_text, raw_query_tokens)
        if context.working_hours:
            hours_tokens = _tokenize(context.working_hours, filter_stop_words=True)
            if asked_hours or bool(meaningful_query_tokens & hours_tokens) or is_identity_query:
                include_name = True
                label = "কর্মঘণ্টা" if language == "bn" else "Working Hours"
                facts.append(f"{label}: {context.working_hours}")
        elif asked_hours or is_identity_query:
            include_name = True
            label = "কর্মঘণ্টা" if language == "bn" else "Working Hours"
            not_rec = (
                "প্রোফাইলে কোনো সময়সূচি উল্লেখ নেই" if language == "bn" else "Not recorded in profile"
            )
            facts.append(f"{label}: {not_rec}")

        # Check profile_description
        asked_desc = self._matches_field_keywords(
            "profile_description", query_text, raw_query_tokens
        )
        if context.profile_description:
            desc_tokens = _tokenize(context.profile_description, filter_stop_words=True)
            if asked_desc or bool(meaningful_query_tokens & desc_tokens) or is_identity_query:
                include_name = True
                label = "বিবরণ" if language == "bn" else "Description"
                facts.append(f"{label}: {context.profile_description}")
        elif asked_desc or is_identity_query:
            include_name = True
            label = "বিবরণ" if language == "bn" else "Description"
            not_rec = (
                "প্রোফাইলে কোনো বিবরণ উল্লেখ নেই" if language == "bn" else "Not recorded in profile"
            )
            facts.append(f"{label}: {not_rec}")

        # Profile fields belong to questions about this person. A word shared with a field
        # ("university") must not turn a public question into a private one.
        about_speaker = has_self_token or is_identity_query or names_speaker
        if not about_speaker:
            facts, include_name = [], False

        # 4. Filter personal Q&A pairs with meaningful token overlap (stop words excluded)
        matched_qas: list[tuple[int, Any]] = []
        if meaningful_query_tokens:
            for qa in context.qa_pairs:
                qa_tokens = _tokenize(qa.question, filter_stop_words=True) | _tokenize(
                    qa.answer, filter_stop_words=True
                )
                score = len(meaningful_query_tokens & qa_tokens)
                if not about_speaker:
                    # A question not about the speaker must be asking this very question.
                    asked = _tokenize(qa.question, filter_stop_words=True)
                    shared = len(meaningful_query_tokens & asked)
                    if shared < 2 or shared < 0.6 * len(asked):
                        continue
                if score > 0:
                    matched_qas.append((score, qa))

        matched_qas.sort(key=lambda x: x[0], reverse=True)
        for _, qa in matched_qas[:5]:
            include_name = True
            if language == "bn":
                facts.append(f"ব্যক্তিগত প্রশ্নোত্তর:\nপ্রশ্ন: {qa.question}\nউত্তর: {qa.answer}")
            else:
                facts.append(f"Personal Q&A:\nQuestion: {qa.question}\nAnswer: {qa.answer}")

        # If any personal facts or Q&A matched, or query specifically asked for identity,
        # include person name
        if (include_name or facts) and name:
            name_label = "ব্যক্তির নাম" if language == "bn" else "Person Name"
            facts.insert(0, f"{name_label}: {name}")

        return facts

    def build_knowledge_context(
        self,
        query: str,
        language: SupportedLanguage = "bn",
        auth_session: AuthorizationSession | None = None,
        requested_person_id: str | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> str:
        """Construct unified filtered context string for language model prompt assembly.

        Only includes public facts by default. Includes privileged personal context
        strictly when matching, active DH360 authorization is validated and query
        meaningfully relates to those personal details.
        """
        context_blocks: list[str] = []

        # 1. Public institutional facts (accessible to all, filtered by tenant & robot)
        public_facts = self.get_public_facts(
            query, language=language, tenant_id=tenant_id, robot_id=robot_id
        )
        if public_facts:
            inst_note = f" ({self._institution_name})" if self._institution_name else ""
            header = (
                f"প্রাতিষ্ঠানিক তথ্য:{inst_note}"
                if language == "bn"
                else f"Institutional Facts:{inst_note}"
            )
            context_blocks.append(f"{header}\n" + "\n---\n".join(public_facts))

        # 2. Privileged context (only if explicitly authorized and relevant)
        if requested_person_id is not None and auth_session is not None:
            privileged_facts = self.get_privileged_context(
                requested_person_id=requested_person_id,
                auth_session=auth_session,
                language=language,
                query=query,
            )
            if privileged_facts:
                header = "অনুমোদিত ব্যক্তির তথ্য:" if language == "bn" else "Authorized Person Context:"
                context_blocks.append(f"{header}\n" + "\n".join(privileged_facts))

        return "\n\n".join(context_blocks).strip()

    def resolve_structured_profile_inquiry(
        self,
        query: str,
        context: PersonContextDTO,
        language: SupportedLanguage = "bn",
    ) -> str | None:
        """Deterministically resolve factual personal profile inquiries without LLM hallucination.

        Returns a formatted response string for direct profile questions, or None if the query
        is not a direct profile inquiry and should proceed to generative LLM.
        """
        query_text = (query or "").strip()
        if not query_text:
            return None

        raw_query_tokens = _tokenize(query_text, filter_stop_words=False)
        name = context.preferred_name or context.display_name

        # Detect self-referential or direct target
        is_self = bool(raw_query_tokens & SELF_REFERENTIAL_TOKENS) or any(
            p in query_text.lower()
            for p in (
                "who am i",
                "about me",
                "my ",
                " me ",
                "myself",
                "mine",
                "আমার",
                "আমি",
                "আমায়",
                "আমাকে",
                "নিজের",
                "নিজেকে",
            )
        )
        # The whole name: sharing one part of it with someone else is not being asked about.
        name_words = _tokenize(name, filter_stop_words=True) if name else set()
        is_named = bool(
            name
            and (
                (name_words and name_words <= raw_query_tokens)
                or name.lower() in query_text.lower()
            )
        )

        # A long question that is not about the speaker is for the model, however it is worded.
        if not (_ABOUT_SELF.search(query_text.lower()) or is_named or len(raw_query_tokens) <= 4):
            return None

        # Disallow general/third-party knowledge queries from being intercepted as personal profile
        has_third_party_entity = any(
            entity in query_text.lower()
            for entity in (
                "shakib",
                "mitochondria",
                "dna",
                "library",
                "লাইব্রেরি",
                "লাইব্রেরির",
                "fair",
                "মেলা",
                "মেলার",
                "বিশ্ববিদ্যালয়",
                "বিশ্ববিদ্যালয়ের",
                "বিশ্ববিদ্যালয়ের",
                "university",
                "clinic",
                "হাসপাতাল",
                "robotech",
                "admission",
                "ভর্তি",
                "weather",
                "আবহাওয়া",
                "আবহাওয়া",
                "প্রধানমন্ত্রী",
                "president",
                "minister",
                "capital",
                "রাজধানী",
                "currency",
                "টাকা",
            )
        )
        # "আমাকে ভিসির নাম বলো" asks for the VC's name, not the speaker's.
        if _mentions_vice_chancellor(query_text):
            return None
        if has_third_party_entity and not is_named:
            return None

        # Short attribute question targeting the user (e.g. "রুম কত?", "রুম নম্বর কত?", "পদবি কি?", "কোন ডিপার্টমেন্ট?")
        is_short_attribute_query = len(raw_query_tokens) <= 4 and not has_third_party_entity
        is_target_match = is_self or is_named or is_short_attribute_query

        # 1. Full Profile Inquiry (e.g. "আমার প্রোফাইলের তথ্য বলো", "tell me my profile details", "আমার প্রোফাইল কি")
        is_profile_kw = any(
            kw in query_text.lower()
            for kw in (
                "প্রোফাইল",
                "প্রোফাইলের তথ্য",
                "profile",
                "my profile",
                "details about me",
                "আমার তথ্য",
                "আমার বিস্তারিত",
                "সব তথ্য",
            )
        )
        if (is_self or is_named) and is_profile_kw:
            if language == "bn":
                lines = ["আপনার সংরক্ষিত প্রোফাইল তথ্য:"]
                lines.append(f"• নাম: {name}")
                lines.append(f"• পদবি: {context.role or 'প্রোফাইলে কোনো পদবি উল্লেখ নেই'}")
                lines.append(f"• বিভাগ: {context.department or 'প্রোফাইলে কোনো বিভাগ উল্লেখ নেই'}")
                lines.append(
                    f"• অফিস রুম: {context.office_room or 'প্রোফাইলে কোনো অফিস রুম উল্লেখ নেই'}"
                )
                lines.append(
                    f"• কর্মঘণ্টা: {context.working_hours or 'প্রোফাইলে কোনো সময়সূচি উল্লেখ নেই'}"
                )
                if context.profile_description:
                    lines.append(f"• বিবরণ: {context.profile_description}")
                return "\n".join(lines)
            else:
                lines = ["Your recorded profile details:"]
                lines.append(f"• Name: {name}")
                lines.append(f"• Role: {context.role or 'Not recorded in profile'}")
                lines.append(f"• Department: {context.department or 'Not recorded in profile'}")
                lines.append(f"• Office/Room: {context.office_room or 'Not recorded in profile'}")
                lines.append(
                    f"• Working Hours: {context.working_hours or 'Not recorded in profile'}"
                )
                if context.profile_description:
                    lines.append(f"• Description: {context.profile_description}")
                return "\n".join(lines)

        # 2. Specific Field Inquiries
        # Role inquiry (e.g. "আমার পদবি কি?", "what is my role?", "what is my position?")
        if is_target_match and self._matches_field_keywords("role", query_text, raw_query_tokens):
            if context.role:
                return (
                    f"আপনার পদবি হলো {context.role}।"
                    if language == "bn"
                    else f"Your role is {context.role}."
                )
            return (
                "আপনার প্রোফাইলে কোনো পদবি উল্লেখ করা নেই।"
                if language == "bn"
                else "No role is recorded in your profile."
            )

        # Department inquiry (e.g. "আমার বিভাগ কি?", "what is my department?", "আমি কোন ডিপার্টমেন্টে?")
        if is_target_match and self._matches_field_keywords(
            "department", query_text, raw_query_tokens
        ):
            if context.department:
                return (
                    f"আপনার বিভাগ হলো {context.department}।"
                    if language == "bn"
                    else f"Your department is {context.department}."
                )
            return (
                "আপনার প্রোফাইলে কোনো বিভাগ উল্লেখ করা নেই।"
                if language == "bn"
                else "No department is recorded in your profile."
            )

        # Office/Room inquiry (e.g. "আমার রুম কত?", "where is my office?", "আমার অফিস কোথায়?", "আমার ফ্লোর কত?")
        if is_target_match and self._matches_field_keywords(
            "office_room", query_text, raw_query_tokens
        ):
            if context.office_room:
                return (
                    f"আপনার অফিস রুম হলো {context.office_room}।"
                    if language == "bn"
                    else f"Your office room is {context.office_room}."
                )
            return (
                "আপনার প্রোফাইলে কোনো অফিস রুম উল্লেখ করা নেই।"
                if language == "bn"
                else "No office room is recorded in your profile."
            )

        # Working Hours inquiry (e.g. "আমার কাজের সময় কি?", "what are my working hours?")
        if is_target_match and self._matches_field_keywords(
            "working_hours", query_text, raw_query_tokens
        ):
            if context.working_hours:
                return (
                    f"আপনার কাজের সময়সূচি হলো {context.working_hours}।"
                    if language == "bn"
                    else f"Your working hours are {context.working_hours}."
                )
            return (
                "আপনার প্রোফাইলে কোনো কাজের সময়সূচি উল্লেখ করা নেই।"
                if language == "bn"
                else "No working hours are recorded in your profile."
            )

        # Name / Identity inquiry (e.g. "আমার নাম কি?", "who am i?")
        if is_self and any(kw in raw_query_tokens for kw in ("name", "who", "নাম", "কে")):
            return f"আপনার নাম {name}।" if language == "bn" else f"Your name is {name}."

        # Description inquiry
        if is_target_match and self._matches_field_keywords(
            "profile_description", query_text, raw_query_tokens
        ):
            if context.profile_description:
                return (
                    f"আপনার প্রোফাইলের বিবরণ: {context.profile_description}"
                    if language == "bn"
                    else f"Your profile description: {context.profile_description}"
                )
            return (
                "আপনার প্রোফাইলে কোনো বিবরণ উল্লেখ নেই।"
                if language == "bn"
                else "No profile description is recorded."
            )

        # 3. Direct personal Q&A match
        meaningful_tokens = _tokenize(query_text, filter_stop_words=True)
        if meaningful_tokens and (is_self or is_named):
            for qa in context.qa_pairs:
                qa_q_tokens = _tokenize(qa.question, filter_stop_words=True)
                if qa_q_tokens and (
                    meaningful_tokens == qa_q_tokens or qa_q_tokens.issubset(meaningful_tokens)
                ):
                    return qa.answer

        return None

    def resolve_direct_kbcon_inquiry(
        self,
        query: str,
        language: SupportedLanguage = "bn",
    ) -> str | None:
        """Resolve direct assistant identity and purpose inquiries deterministically."""
        q_clean = (query or "").strip().lower()
        if not q_clean:
            return None

        # Clean punctuation
        tokens = {t.strip(string.punctuation) for t in q_clean.split()}

        is_identity = (
            q_clean
            in (
                "who are you",
                "who are you?",
                "who r u",
                "who r u?",
                "what is your name",
                "what is your name?",
                "your name",
                "your name?",
                "তুমি কে",
                "তুমি কে?",
                "তোমার নাম কি",
                "তোমার নাম কি?",
                "তোমার নাম কী",
                "তোমার নাম কী?",
                "tumi ke",
                "tumi ke?",
                "tumi k",
                "tumi k?",
                "tomar nam ki",
                "tomar nam ki?",
                "tomar naam ki",
                "tomar naam ki?",
            )
            # The words must be together: "can you tell me who is ..." is about someone else.
            or _ASKS_WHO_YOU_ARE.search(q_clean) is not None
        )

        is_purpose = (
            q_clean
            in (
                "what is your purpose",
                "what is your purpose?",
                "your purpose",
                "your purpose?",
                "what do you do",
                "what do you do?",
                "what is your job",
                "what is your job?",
                "তোমার উদ্দেশ্য কি",
                "তোমার উদ্দেশ্য কি?",
                "তোমার উদ্দেশ্য কী",
                "তোমার উদ্দেশ্য কী?",
                "তোমার কাজ কি",
                "তোমার কাজ কি?",
                "তোমার কাজ কী",
                "তোমার কাজ কী?",
                "কেন তৈরি করা হয়েছে",
                "কেন তৈরি করা হয়েছে?",
            )
            # Only the robot's own purpose: "what is his job" is about someone else.
            or ("purpose" in tokens and "your" in tokens)
            or ("উদ্দেশ্য" in tokens and bool(tokens & {"তোমার", "আপনার"}))
            or ("কাজ" in tokens and bool(tokens & {"তোমার", "আপনার"}))
        )

        inst_name = f" {self._institution_name}" if self._institution_name else ""

        if is_identity:
            if self._institution_type == "clinic":
                if language == "bn":
                    return (
                        f"আমি কেবিকন, একটি মানবাকৃতির রোবট সহকারী। "
                        f"আমি এই স্বাস্থ্যসেবা কেন্দ্রে{inst_name} রোগী, দর্শনার্থী ও কর্মীদের সহায়তা করার জন্য প্রস্তুত।"
                    )
                return (
                    f"I'm KBCON, a humanoid robot assistant designed to help patients, "
                    f"visitors, and healthcare staff at this healthcare facility{inst_name}."
                )
            else:
                if language == "bn":
                    return (
                        f"আমি কেবিকন, একটি মানবাকৃতির রোবট সহকারী। "
                        f"আমি এই বিশ্ববিদ্যালয়ের{inst_name} ছাত্র-ছাত্রী, শিক্ষক ও দর্শনার্থীদের সহায়তা করার জন্য প্রস্তুত।"
                    )
                return (
                    f"I'm KBCON, a humanoid robot assistant designed to support students, "
                    f"faculty, and visitors at this university{inst_name}."
                )

        if is_purpose:
            if self._institution_type == "clinic":
                if language == "bn":
                    return (
                        f"আমার উদ্দেশ্য হলো স্বাস্থ্যসেবা কেন্দ্রে{inst_name} রোগী ও দর্শনার্থীদের সঠিক তথ্য প্রদান, "
                        f"বহির্বিভাগ ও জরুরি বিভাগের দিকনির্দেশনা দেওয়া এবং স্বাস্থ্যসেবা কর্মীদের সহায়তা করা।"
                    )
                return (
                    f"My purpose is to guide patients and visitors, provide information about outpatient, "
                    f"emergency, and diagnostic services, and assist healthcare staff at this facility{inst_name}."
                )
            else:
                if language == "bn":
                    return (
                        f"আমার উদ্দেশ্য হলো বিশ্ববিদ্যালয়ের{inst_name} বিভিন্ন বিভাগ, ভর্তি তথ্য, ল্যাব ও লাইব্রেরি সম্পর্কে "
                        f"দিকনির্দেশনা দেওয়া এবং শিক্ষার্থী ও শিক্ষকদের প্রয়োজনীয় তথ্য দিয়ে সহায়তা করা।"
                    )
                return (
                    f"My purpose is to assist with university information, guide visitors across departments "
                    f"and facilities, and support students and faculty{inst_name}."
                )

        return None
