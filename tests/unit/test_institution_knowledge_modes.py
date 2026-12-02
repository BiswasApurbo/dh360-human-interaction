"""Unit tests for DH360 institution-based knowledge modes, admin management, and retrieval isolation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from dh360_hi.api.app import create_app
from dh360_hi.backend.database import DatabaseManager
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.backend.person_service import PersonService
from dh360_hi.backend.repository import SQLitePersonRepository


@pytest.fixture
def test_db_and_client(monkeypatch: pytest.MonkeyPatch):
    """Create in-memory SQLite database and authenticated FastAPI test client."""
    token = "test-operator-secret-token"
    monkeypatch.setenv("DH360_HI_API__OPERATOR_TOKEN", token)
    monkeypatch.setenv("DH360_HI_API__OPERATOR_SCOPES", "knowledge:manage,settings:manage")
    monkeypatch.delenv("DH360_HI_CONFIG_FILE", raising=False)
    monkeypatch.delenv("DH360_HI_CONFIG_PATH", raising=False)

    db = DatabaseManager(":memory:", auto_init=True)
    repo = SQLitePersonRepository(db)
    repo.ensure_builtin_knowledge_seeded()
    person_svc = PersonService(repo)
    knowledge_svc = KnowledgeService(person_service=person_svc, knowledge_mode_id="univ-ewu")

    app = create_app(knowledge_service=knowledge_svc)
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    return repo, knowledge_svc, client


def test_list_builtin_knowledge_modes(test_db_and_client):
    """Verify all 6 foundational institutions are present and categorized."""
    repo, ks, client = test_db_and_client

    response = client.get("/knowledge/modes")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] >= 6
    mode_ids = {m["mode_id"] for m in data["modes"]}
    assert "univ-ewu" in mode_ids
    assert "univ-bup" in mode_ids
    assert "univ-buhs" in mode_ids
    assert "hosp-square" in mode_ids
    assert "hosp-greenlife" in mode_ids
    assert "hosp-ewmch" in mode_ids

    # Check categories
    univ_modes = [m for m in data["modes"] if m["category"] == "university"]
    hosp_modes = [m for m in data["modes"] if m["category"] == "hospital"]
    assert len(univ_modes) >= 3
    assert len(hosp_modes) >= 3

    # Active mode
    assert data["active_mode_id"] == "univ-ewu"


def test_filter_modes_by_category_and_status(test_db_and_client):
    """Verify querying modes by category and status filters accurately."""
    _, _, client = test_db_and_client

    resp_univ = client.get("/knowledge/modes?category=university")
    assert resp_univ.status_code == 200
    for m in resp_univ.json()["modes"]:
        assert m["category"] == "university"

    resp_hosp = client.get("/knowledge/modes?category=hospital")
    assert resp_hosp.status_code == 200
    for m in resp_hosp.json()["modes"]:
        assert m["category"] == "hospital"


def test_get_active_mode_details(test_db_and_client):
    """Verify GET /knowledge/active-mode returns active institution details."""
    _, ks, client = test_db_and_client

    response = client.get("/knowledge/active-mode")
    assert response.status_code == 200
    data = response.json()

    assert data["mode_id"] == "univ-ewu"
    assert data["short_name"] == "EWU"
    assert "East West University" in data["name"]
    assert data["category"] == "university"
    assert data["is_active"] is True
    assert data["item_count"] >= 10


def test_activate_knowledge_mode(test_db_and_client):
    """Verify switching active knowledge mode updates service and persona."""
    repo, ks, client = test_db_and_client

    # Activate Square Hospital
    response = client.post("/knowledge/modes/hosp-square/activate")
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "activated"
    assert data["active_mode_id"] == "hosp-square"
    assert data["institution_type"] == "clinic"
    assert "Square" in data["institution_name"]

    # Verify KnowledgeService was updated
    assert ks.active_mode_id == "hosp-square"
    assert ks.institution_type == "clinic"
    assert "Square" in ks.institution_name

    # Check active mode endpoint reflects change
    active_resp = client.get("/knowledge/active-mode")
    assert active_resp.json()["mode_id"] == "hosp-square"


def test_mode_items_retrieval(test_db_and_client):
    """Verify Q&A items for a specific mode can be queried."""
    _, _, client = test_db_and_client

    response = client.get("/knowledge/modes/univ-ewu/items")
    assert response.status_code == 200
    data = response.json()

    assert data["mode_id"] == "univ-ewu"
    assert data["total"] >= 10
    questions = [it["question_en"] for it in data["items"]]
    assert any("East West University" in q for q in questions)


def test_crud_custom_knowledge_mode(test_db_and_client):
    """Verify admin can create, update, and delete a custom knowledge mode."""
    _, _, client = test_db_and_client

    # 1. Create custom mode
    payload = {
        "name": "Dhaka Medical College Hospital",
        "short_name": "DMCH",
        "category": "hospital",
        "description": "Premier public medical college and tertiary hospital.",
        "location": "Secretariat Road, Dhaka-1000",
        "status": "active",
    }
    create_resp = client.post("/knowledge/modes", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    mode_id = created["mode_id"]
    assert mode_id.startswith("custom-")
    assert created["short_name"] == "DMCH"
    assert created["is_builtin"] is False

    # 2. Update custom mode
    update_resp = client.put(
        f"/knowledge/modes/{mode_id}",
        json={"location": "Bakshibazar, Dhaka-1000", "description": "Updated description"},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["location"] == "Bakshibazar, Dhaka-1000"

    # 3. Add item to custom mode
    item_payload = {
        "question_en": "When was DMCH established?",
        "answer_en": "Dhaka Medical College Hospital was established on July 10, 1946.",
        "question_bn": "ডিএমসিএইচ কবে প্রতিষ্ঠিত হয়?",
        "answer_bn": "ঢাকা মেডিকেল কলেজ হাসপাতাল ১৯৪৬ সালের ১০ জুলাই প্রতিষ্ঠিত হয়।",
        "category": "about",
    }
    item_resp = client.post(f"/knowledge/modes/{mode_id}/items", json=item_payload)
    assert item_resp.status_code == 201
    item_id = item_resp.json()["item_id"]

    # 4. List items for custom mode
    list_items = client.get(f"/knowledge/modes/{mode_id}/items")
    assert list_items.status_code == 200
    assert list_items.json()["total"] == 1

    # 5. Delete item
    del_item = client.delete(f"/knowledge/modes/{mode_id}/items/{item_id}")
    assert del_item.status_code == 200

    # 6. Delete custom mode
    del_mode = client.delete(f"/knowledge/modes/{mode_id}")
    assert del_mode.status_code == 200
    assert del_mode.json()["status"] == "deleted"


def test_builtin_mode_deletion_protection(test_db_and_client):
    """Verify built-in institution modes cannot be deleted."""
    _, _, client = test_db_and_client

    del_resp = client.delete("/knowledge/modes/univ-ewu")
    assert del_resp.status_code == 400
    assert "Built-in" in del_resp.json()["detail"]


def test_active_mode_deletion_protection(test_db_and_client):
    """Verify an active custom mode cannot be deleted while active."""
    _, ks, client = test_db_and_client

    # Create custom mode
    payload = {
        "name": "Test University",
        "short_name": "TU",
        "category": "university",
        "description": "Test university description.",
        "location": "Dhaka",
    }
    create_resp = client.post("/knowledge/modes", json=payload)
    custom_id = create_resp.json()["mode_id"]

    # Activate it
    client.post(f"/knowledge/modes/{custom_id}/activate")
    assert ks.active_mode_id == custom_id

    # Try deleting active mode
    del_resp = client.delete(f"/knowledge/modes/{custom_id}")
    assert del_resp.status_code == 400
    assert "currently active" in del_resp.json()["detail"]

    # Switch back to EWU and then delete custom mode
    client.post("/knowledge/modes/univ-ewu/activate")
    del_ok = client.delete(f"/knowledge/modes/{custom_id}")
    assert del_ok.status_code == 200


def test_retrieval_isolation_between_institutions(test_db_and_client):
    """Verify strict retrieval isolation: hospital mode never returns university facts and vice versa."""
    _, ks, client = test_db_and_client

    # 1. Start in EWU mode
    ks.set_knowledge_mode("univ-ewu")
    ewu_facts = ks.get_public_facts("Who is the Vice-Chancellor?", language="en")
    assert any("Shams" in f or "Farashuddin" in f for f in ewu_facts)

    # University mode must NOT return hospital visiting hours
    hosp_facts_in_univ = ks.get_public_facts("What are the hospital visiting hours?", language="en")
    assert not any("visiting hours" in f.lower() for f in hosp_facts_in_univ)

    # 2. Switch to Square Hospital mode
    ks.set_knowledge_mode("hosp-square")
    sq_facts = ks.get_public_facts("What is the emergency hotline?", language="en")
    assert any("10616" in f for f in sq_facts)

    # Hospital mode must NOT return university VC or admissions
    univ_facts_in_hosp = ks.get_public_facts(
        "What are the university admissions requirements?", language="en"
    )
    assert not any("admission" in f.lower() for f in univ_facts_in_hosp)


def test_buhs_knowledge_base_and_vc_facts(test_db_and_client):
    """Verify BUHS knowledge base includes 5 faculties and Prof. Dr. J.M.A. Hannan in EN and BN."""
    repo, ks, _ = test_db_and_client
    ks.set_knowledge_mode("univ-buhs")

    # English queries
    vc_facts_en = ks.get_public_facts("Who is the current Vice-Chancellor of BUHS?", language="en")
    vc_joined_en = "\n".join(vc_facts_en)
    assert "J.M.A. Hannan" in vc_joined_en
    assert "1 June 2025" in vc_joined_en
    assert "University of Ulster" in vc_joined_en
    assert "Independent University, Bangladesh" in vc_joined_en
    assert "North South University" in vc_joined_en
    assert "East West University" in vc_joined_en
    assert "Medical & Pharmaceutical Statistics" in vc_joined_en
    assert "100 research publications" in vc_joined_en

    fac_facts_en = ks.get_public_facts("What are the faculties of BUHS?", language="en")
    fac_joined_en = "\n".join(fac_facts_en)
    for faculty in (
        "Allied Health Sciences",
        "Basic Sciences",
        "Health Engineering and Technology",
        "Pharmacy",
        "Public Health",
    ):
        assert faculty in fac_joined_en

    # Bangla queries
    vc_facts_bn = ks.get_public_facts("বিইউএইচএস-এর বর্তমান উপাচার্য কে?", language="bn")
    vc_joined_bn = "\n".join(vc_facts_bn)
    assert "হান্নান" in vc_joined_bn
    assert "২০২৫" in vc_joined_bn
    assert "আলস্টার" in vc_joined_bn

    fac_facts_bn = ks.get_public_facts("বিইউএইচএস-এর অনুষদগুলো কী কী?", language="bn")
    fac_joined_bn = "\n".join(fac_facts_bn)
    assert "ফার্মেসি" in fac_joined_bn
    assert "পাবলিক হেলথ" in fac_joined_bn

    # Verify ensure_builtin_knowledge_seeded updates stale builtin items
    buhs_04 = repo.get_knowledge_item("buhs-04")
    assert buhs_04 is not None
    assert "five faculties" in buhs_04.answer_en.lower()
