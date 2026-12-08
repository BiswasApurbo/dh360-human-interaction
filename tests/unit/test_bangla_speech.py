"""Bangla and brand pronunciation: spoken text is adjusted without changing the displayed answer."""

from __future__ import annotations

import re
from unittest.mock import MagicMock

import pytest

from dh360_hi.integrations.eliva.adapters import (
    MAX_BANGLA_SENTENCE_CHARS,
    ElivaGoogleTTSAdapter,
    prepare_bangla_speech,
    prepare_english_speech,
)


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("আমি কেবিসিওএন (KBCON), একটি রোবট।", "আমি কেবিকন, একটি রোবট।"),
        ("আমি KBCON।", "আমি কেবিকন।"),
        ("আমি kbcon, KB CON ও KB-CON।", "আমি কেবিকন, কেবিকন ও কেবিকন।"),
        ("KBCON (কেবিসিওএন) বলছি।", "কেবিকন বলছি।"),
        ("কেবিকন (KBCON) বলছি।", "কেবিকন বলছি।"),
        ("KBCON-এর কাজ এবং KBCONএর নাম।", "কেবিকন-এর কাজ এবং কেবিকনএর নাম।"),
        ("আমার নাম KBCON.", "আমার নাম কেবিকন."),
    ],
)
def test_brand_is_spoken_as_its_bengali_name(written: str, spoken: str) -> None:
    assert prepare_bangla_speech(written) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "হ্যালো, আমি কেবিকন। কীভাবে সাহায্য করতে পারি?",
        "বাংলাদেশ ইউনিভার্সিটি অব প্রফেশনালস (Bangladesh University of Professionals - BUP)।",
        "EWU-তে CSE এবং IT বিভাগ আছে।\nফোন: ০৯৬৬৬৭৭৫৫৭৭। GPA ৩.৫ লাগে।",
        "ওয়েবসাইট kbcon.vercel.app এবং ইমেইল info@kbcon.example।",
        "MKBCONX অন্য একটি শব্দ।",
    ],
)
def test_other_text_is_spoken_exactly_as_written(text: str) -> None:
    assert prepare_bangla_speech(text) == text


@pytest.mark.parametrize("joiner", [", ", " "])
def test_long_sentences_are_broken_without_losing_words(joiner: str) -> None:
    clause = "বিশ্ববিদ্যালয়টি শিক্ষার্থীদের জন্য আধুনিক শ্রেণিকক্ষ ও গ্রন্থাগার প্রদান করে"
    long_text = joiner.join([clause] * 12) + "। শেষ।"
    spoken = prepare_bangla_speech(long_text)
    sentences = [s for s in re.split(r"[।]", spoken) if s.strip()]
    assert max(len(s.strip()) for s in sentences) <= MAX_BANGLA_SENTENCE_CHARS
    assert re.findall(r"[^\s,।]+", spoken) == re.findall(r"[^\s,।]+", long_text)


def test_default_bangla_voice_is_natural_and_speech_uses_prepared_text(monkeypatch) -> None:
    monkeypatch.delenv("GOOGLE_TTS_VOICE_BN", raising=False)
    client, tts = MagicMock(), MagicMock()
    adapter = ElivaGoogleTTSAdapter(client=client)
    adapter._play_audio = MagicMock()  # type: ignore[method-assign]
    shown = "আমি কেবিসিওএন (KBCON)।"

    voice, locale = adapter._resolve_voice("bn")
    adapter._synthesize_and_stream(client, tts, shown, voice, locale)

    tts.VoiceSelectionParams.assert_called_once_with(
        language_code="bn-IN", name="bn-IN-Chirp3-HD-Aoede"
    )
    tts.SynthesisInput.assert_called_once_with(text="আমি কেবিকন।")
    assert shown == "আমি কেবিসিওএন (KBCON)।"


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("I'm KBCON, a humanoid robot assistant.", "I'm KB Khan, a humanoid robot assistant."),
        ("KBCon, kbcon, KB CON and KB-CON.", "KB Khan, KB Khan, KB Khan and KB Khan."),
        ("KBCON's job is to help. Ask KBCON.", "KB Khan's job is to help. Ask KB Khan."),
        ("I am KBCON (কেবিকন).", "I am KB Khan."),
        ("I am KBCON (KBCON).", "I am KB Khan."),
    ],
)
def test_english_speech_says_the_brand_as_one_name(written: str, spoken: str) -> None:
    assert prepare_english_speech(written) == spoken


@pytest.mark.parametrize(
    "text",
    [
        "EWU offers CSE, BBA and IT. The ICU is open 24/7.",
        "Visit kbcon.vercel.app or email info@kbcon.example.",
        "MKBCONX is a different word.",
        "Say hey KB to start.",
        "The Bengali name is কেবিকন.",
    ],
)
def test_other_english_text_is_spoken_exactly_as_written(text: str) -> None:
    assert prepare_english_speech(text) == text


def test_english_voice_receives_the_alias_and_the_displayed_answer_is_unchanged() -> None:
    client, tts = MagicMock(), MagicMock()
    adapter = ElivaGoogleTTSAdapter(client=client)
    adapter._play_audio = MagicMock()  # type: ignore[method-assign]
    shown = "I'm KBCON."

    voice, locale = adapter._resolve_voice("en")
    adapter._synthesize_and_stream(client, tts, shown, voice, locale)

    tts.SynthesisInput.assert_called_once_with(text="I'm KB Khan.")
    assert shown == "I'm KBCON."


def test_app_introductions_and_instructions_use_the_correct_bengali_name() -> None:
    """Text the app writes itself must not use the letter-spelled form."""
    from dh360_hi.integrations.eliva.adapters import build_kbcon_system_instruction

    for institution in ("university", "clinic"):
        prompt = build_kbcon_system_instruction(institution_type=institution, target_language="bn")
        assert "কেবিকন" in prompt
        assert "কেবিসিওএন" not in prompt


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("মোঃ আমিনুল ইসলাম", "মোহাম্মদ আমিনুল ইসলাম"),
        ("মো. ফখরুল এবং মো: হামিদ", "মোহাম্মদ ফখরুল এবং মোহাম্মদ হামিদ"),
        ("Md. Aminul, Md Sakib ও Md.Fakrul", "মোহাম্মদ Aminul, মোহাম্মদ Sakib ও মোহাম্মদ Fakrul"),
        ("অধ্যাপক ড. দীপ নন্দী ও ডা. হাসান", "অধ্যাপক ডক্টর দীপ নন্দী ও ডাক্তার হাসান"),
        ("Prof. Dr. J.M.A. Hannan", "প্রফেসর ডাক্তার J.M.A. Hannan"),
        ("আপনার নাম D. Engr. Mohon।", "আপনার নাম ডক্টর ইঞ্জিনিয়ার Mohon।"),
        ("Prof. D. Engr. Ibnat", "প্রফেসর ডক্টর ইঞ্জিনিয়ার Ibnat"),
    ],
)
def test_short_titles_are_spoken_in_full_in_bangla(written: str, spoken: str) -> None:
    assert prepare_bangla_speech(written) == spoken


def test_short_titles_are_spoken_in_full_in_english() -> None:
    written = "Brig. Gen. Karim, Prof. Dr. Hannan and Md. Aminul Islam."
    assert prepare_english_speech(written) == (
        "Brigadier General Karim, Professor Doctor Hannan and Mohammad Aminul Islam."
    )


@pytest.mark.parametrize("text", ["তিনি থাকেন গার্ডেন রোড. পরে আসুন।", "MD and Mdx stay.", "dr.com"])
def test_lookalikes_of_short_titles_are_left_alone(text: str) -> None:
    assert prepare_english_speech(text) == text


def test_a_lone_d_before_a_name_is_doctor_in_english() -> None:
    assert prepare_english_speech("Hello D. Engr. Mohon.") == "Hello Doctor Engineer Mohon."


@pytest.mark.parametrize(
    "text",
    ["A. D. Roy", "A.D. Roy", "D. K. Sen", "Vitamin D. It helps.", "ভিটামিন D. এটি", "Plan D."],
)
def test_a_d_that_is_not_a_title_is_left_alone(text: str) -> None:
    assert "Doctor" not in prepare_english_speech(text)
    assert "ডক্টর" not in prepare_bangla_speech(text)
