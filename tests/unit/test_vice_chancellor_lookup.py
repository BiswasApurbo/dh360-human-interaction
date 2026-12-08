"""Every common way of asking for the Vice-Chancellor must reach the stored fact."""

from __future__ import annotations

import pytest

from dh360_hi.backend.knowledge_service import KnowledgeService, _mentions_vice_chancellor
from dh360_hi.backend.person_service import PersonContextDTO
from dh360_hi.integrations.eliva.adapters import build_kbcon_system_instruction

ASKING = [
    "Who is our VC?",
    "Do you know who the V.C. is?",
    "Who is the vice chancellor?",
    "ভি.সি. কে?",
    "ভিসির নাম কি?",
    "ভাইস চান্সেলর কে?",
    "ভাইস-চ্যান্সেলরের নাম বলো",
    "আমাদের ভার্সিটির ভিসির নাম কি?",
    "আমাকে ভিসির নাম বলো",
    "উপাচার্যের নাম কী?",
]


@pytest.fixture
def service(tmp_path):
    csv_path = tmp_path / "knowledge.csv"
    csv_path.write_text(
        "Question (English),Answer (English),প্রশ্ন (বাংলা),উত্তর (বাংলা)\n"
        "What is the name of the library?,The library is on level two.,"
        "আমাদের লাইব্রেরির নাম কি?,আমাদের লাইব্রেরি দ্বিতীয় তলায়।\n"
        "Who is the current Vice-Chancellor?,The Vice-Chancellor is Professor Hannan.,"
        "বর্তমান উপাচার্য কে?,বর্তমান উপাচার্য অধ্যাপক হান্নান।\n",
        encoding="utf-8",
    )
    return KnowledgeService(csv_path=csv_path)


@pytest.mark.parametrize("query", ASKING)
def test_vice_chancellor_fact_is_retrieved_first(service, query):
    facts = service.get_public_facts(query, language="bn", max_results=1)
    assert facts and "হান্নান" in facts[0]


@pytest.mark.parametrize("query", ASKING)
def test_recognised_person_is_not_told_their_own_name(service, query):
    context = PersonContextDTO.__new__(PersonContextDTO)
    for name, value in {"preferred_name": None, "display_name": "Apurbo", "qa_pairs": ()}.items():
        object.__setattr__(context, name, value)
    assert service.resolve_structured_profile_inquiry(query, context, "bn") is None


@pytest.mark.parametrize("query", ["ভিসা কিভাবে পাব?", "Do you have a TVC?", "লাইব্রেরি কোথায়?"])
def test_other_words_are_not_read_as_vice_chancellor(query):
    assert not _mentions_vice_chancellor(query)


def test_model_is_told_not_to_name_office_holders_from_memory():
    instruction = build_kbcon_system_instruction(institution_type="university")
    assert "Office holders" in instruction
