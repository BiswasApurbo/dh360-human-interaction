"""Short-term conversation memory and the two kinds of question that need extra help.

The dialogue session follows the face in front of the camera, and so ends whenever the
speaker looks away. A conversation does not end there, so the recent exchanges are also
kept here for a few minutes after the last one.
"""

from __future__ import annotations

import re
import threading

from dh360_hi.contracts.dialogue import DialogueTurn

MEMORY_SECONDS = 180.0
MEMORY_TURNS = 16


class ConversationMemory:
    """Recent exchanges, kept in memory only and forgotten after a quiet spell.

    An exchange that drew on somebody's private profile is returned only while that same
    person is authorized. A different recognised face starts an empty conversation.
    """

    def __init__(self, seconds: float = MEMORY_SECONDS) -> None:
        self._seconds = seconds
        self._lock = threading.Lock()
        self._turns: list[tuple[DialogueTurn, str | None]] = []
        self._person_id: str | None = None
        self._last = 0.0

    def _expire(self, now: float, person_id: str | None) -> None:
        stale = now - self._last > self._seconds
        other = person_id is not None and self._person_id not in (None, person_id)
        if stale or other:
            self._turns.clear()
            self._person_id = None

    def record(
        self,
        question: DialogueTurn,
        answer: DialogueTurn,
        *,
        now: float,
        person_id: str | None,
        private_owner: str | None,
    ) -> None:
        with self._lock:
            self._expire(now, person_id)
            self._turns += [(question, private_owner), (answer, private_owner)]
            del self._turns[:-MEMORY_TURNS]
            self._person_id = person_id or self._person_id
            self._last = now

    def recall(
        self, *, now: float, person_id: str | None, authorized_id: str | None
    ) -> list[DialogueTurn]:
        with self._lock:
            self._expire(now, person_id)
            return [turn for turn, owner in self._turns if owner in (None, authorized_id)]

    def clear(self) -> None:
        with self._lock:
            self._turns.clear()
            self._person_id = None


def _words(text: str) -> list[str]:
    # Python's \w leaves out Bangla vowel signs, so the Bangla block is listed.
    return re.findall(r"[\wঀ-৿']+", text.lower())


_REFERS_BACK = frozenset(  # noqa: SIM905
    [
        "he",
        "him",
        "his",
        "she",
        "her",
        "hers",
        "they",
        "them",
        "their",
        "তিনি",
        "তার",
        "তাঁর",
        "তাকে",
        "তাঁকে",
        "তাদের",
        "ওনার",
        "ওনাকে",
        "উনার",
        "উনাকে",
        "উনি",
        "ওনি",
        "এনার",
    ]
)
_ASKS_FOR_MORE = re.compile(
    r"\b(more (information|info|details?|about)|tell me more|anything else|"
    r"that (person|one)|this person)\b|আরও|আরো|আর কিছু"
)
# Words that say nothing about what is being asked and would match unrelated facts.
_FILLER = _REFERS_BACK | frozenset(  # noqa: SIM905
    [
        "do",
        "you",
        "know",
        "any",
        "more",
        "information",
        "info",
        "details",
        "about",
        "tell",
        "me",
        "can",
        "could",
        "would",
        "please",
        "further",
        "anything",
        "else",
        "that",
        "this",
        "person",
        "one",
        "some",
        "also",
        "and",
        "আপনি",
        "তুমি",
        "জানেন",
        "জানো",
        "কি",
        "কী",
        "আরও",
        "আরো",
        "আর",
        "কিছু",
        "তথ্য",
        "সম্পর্কে",
        "বলুন",
        "বলো",
        "বলতে",
        "পারেন",
        "পারো",
        "দিন",
    ]
)


_POINTS_BACK = re.compile(
    r"\b(again|repeat|that|it|its|those|these|previous|earlier|before|same)\b|"
    r"আবার|ওটা|সেটা|ওখানে|সেখানে|আগের"
)


def may_refer_back(text: str) -> bool:
    """Whether the question could need anything said before. Errs towards yes."""
    return is_follow_up(text) or bool(_POINTS_BACK.search(text.lower()))


def is_follow_up(text: str) -> bool:
    """Whether the question only makes sense with the one before it."""
    return bool(_REFERS_BACK.intersection(_words(text)) or _ASKS_FOR_MORE.search(text.lower()))


def followed_question(prompt: str, history: list[DialogueTurn]) -> str | None:
    """The earlier question a follow-up is about, or None for a question of its own."""
    if not is_follow_up(prompt):
        return None
    for turn in reversed(history):
        if turn.role == "user" and not is_follow_up(turn.text):
            return turn.text
    return None


def retrieval_query(prompt: str, history: list[DialogueTurn]) -> str:
    """The text to look facts up with: a follow-up also names what it follows."""
    earlier = followed_question(prompt, history)
    if earlier is None:
        return prompt
    return " ".join(word for word in _words(f"{earlier} {prompt}") if word not in _FILLER)


def with_follow_up_note(context: str, prompt: str, history: list[DialogueTurn]) -> str:
    """Tell the model who a follow-up is about, so unrelated facts do not take over."""
    earlier = followed_question(prompt, history)
    if earlier is None:
        return context
    note = (
        f'This question follows on from "{earlier}". Answer about that same subject. '
        "Ignore any fact about a different person or thing."
    )
    return f"{context}\n\n{note}".strip()


_CAMERA_ENGLISH = re.compile(
    r"\bwhat (can|do) you see\b|\bwhat are you seeing\b|\b(can|do) you see\b|"
    r"\b(your|the) camera\b.*\bsee\b|\bsee\b.*\b(your|the) camera\b|\bin your camera\b|"
    r"\bin front of you\b|\b(can|do) you (recogni[sz]e|know) me\b|\bwho am i\b|"
    r"\bwhat am i (holding|wearing|doing)\b|\bin my hand\b|\blook at (me|this)\b"
)
_CAMERA_BANGLA = re.compile(
    r"ক্যামেরা.*দেখ|দেখ.*ক্যামেরা|(কি|কী) দেখ(ছ|তে)|দেখতে পা(চ্ছ|ও|ন|রছ)|"
    r"আমাকে (চিন|দেখ)|(^| )আমি কে($| )|সামনে (কি|কী|কে)($| )|হাতে (কি|কী)($| )"
)


def is_camera_question(text: str) -> bool:
    """Whether answering needs a look through the camera."""
    plain = " ".join(_words(text))
    return bool(_CAMERA_ENGLISH.search(plain) or _CAMERA_BANGLA.search(plain))


def camera_note(name: str | None, authorized: bool, language: str) -> str:
    """What the model is told alongside the camera picture."""
    lines = [
        "The attached picture is what you see through your camera right now. Describe only what "
        "is really visible, briefly and kindly, and speak to the person in it as 'you'."
    ]
    if name:
        who = f"Face recognition identifies the person in front of you as {name}."
        if authorized:
            who += " They are an authorized user of this system."
        lines.append(f"{who} Call them by this name.")
    else:
        lines.append(
            "Face recognition does not know the person in front of you. Do not guess who they "
            "are; if asked, say you do not recognise them yet."
        )
    lines.append("Write the name in Bangla letters." if language == "bn" else "Answer in English.")
    return "\n".join(lines)


VISITOR_SECONDS = 1800.0


class RecentVisitors:
    """Who the robot has recognised lately: names and times only, never what was said."""

    def __init__(self, seconds: float = VISITOR_SECONDS) -> None:
        self._seconds = seconds
        self._lock = threading.Lock()
        self._seen: dict[str, tuple[str, float]] = {}

    def see(self, person_id: str | None, name: str | None, now: float) -> None:
        if person_id and name:
            with self._lock:
                self._seen[person_id] = (name, now)

    def others(self, person_id: str, now: float) -> list[tuple[str, int]]:
        """Up to three other people, latest first, with the minutes since each was seen."""
        with self._lock:
            found = sorted(
                (
                    (when, name)
                    for other, (name, when) in self._seen.items()
                    if other != person_id and now - when <= self._seconds
                ),
                reverse=True,
            )
        return [(name, int((now - when) // 60)) for when, name in found[:3]]

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


_EARLIER_VISITOR = re.compile(
    r"\b(who|whom|name|person|someone|somebody|man|woman)\b.*"
    r"\b(before|earlier|ago|previous|previously|just now)\b|"
    r"\b(before|earlier|ago|previous|previously)\b.*\b(who|name|person|someone|somebody)\b|"
    r"\b(previous|last|other) (person|visitor|user|one)\b|\bwho else\b|"
    r"(আগে|একটু আগে|কিছুক্ষণ আগে).*(কে |কার|নাম|ব্যক্তি|লোক|জন)|আগের (জন|ব্যক্তি|লোক)"
)


def is_earlier_visitor_question(text: str) -> bool:
    """Whether the question asks about somebody who was here before."""
    return bool(_EARLIER_VISITOR.search(" ".join(_words(text))))


def visitor_note(others: list[tuple[str, int]]) -> str:
    """What the model is told when asked who was here before."""
    if others:
        seen = "; ".join(
            f"{name} ({'just now' if minutes < 1 else f'about {minutes} minutes ago'})"
            for name, minutes in others
        )
        known = f"Before this person, face recognition saw: {seen}."
    else:
        known = "Face recognition has not seen anyone else in the last half hour."
    return (
        f"[EARLIER VISITORS]: {known} If asked who was here earlier, answer from this. "
        "Give names only; what they talked about is private and you do not repeat it."
    )
