"""FastAPI router exposing knowledge base management operations."""

from __future__ import annotations

import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from dh360_hi.api.dependencies import get_knowledge_service
from dh360_hi.api.security import (
    OperatorPrincipal,
    OperatorScope,
    require_scope,
)
from dh360_hi.backend.knowledge_service import KnowledgeService
from dh360_hi.backend.models import KnowledgeItemRecord, KnowledgeModeRecord

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
_knowledge_manage = Depends(require_scope(OperatorScope.KNOWLEDGE_MANAGE))


def _resolve_repo(knowledge_service: KnowledgeService) -> Any:
    """Helper resolving backing repository from knowledge service person service."""
    ps = knowledge_service._person_service
    if ps is not None:
        repo = getattr(ps, "repository", None) or getattr(ps, "_repository", None)
        if repo is not None and hasattr(repo, "ensure_builtin_knowledge_seeded"):
            repo.ensure_builtin_knowledge_seeded()
            return repo
    return None


class KnowledgeModeResponse(BaseModel):
    """Public knowledge mode representation."""

    model_config = ConfigDict(extra="ignore")

    mode_id: str = Field(..., description="Unique mode identifier e.g. univ-ewu")
    name: str = Field(..., description="Full official institutional name")
    short_name: str = Field(..., description="Short display name e.g. EWU")
    category: str = Field(..., description="university or hospital")
    description: str = Field(default="", description="Institutional description")
    location: str = Field(default="", description="Campus or hospital location")
    status: str = Field(default="active", description="active or inactive")
    is_builtin: bool = Field(default=False, description="True for foundational 6 modes")
    logo_url: str | None = Field(default=None, description="Optional logo image URL")
    item_count: int = Field(default=0, description="Total Q&A items in this mode")
    is_active: bool = Field(default=False, description="Whether currently active on robot")
    created_at: str = Field(..., description="ISO creation timestamp")
    updated_at: str = Field(..., description="ISO last updated timestamp")


class KnowledgeModeCreate(BaseModel):
    """Payload to create a new custom knowledge mode."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=2, max_length=150, description="Full institution name")
    short_name: str = Field(..., min_length=1, max_length=30, description="Short code / acronym")
    category: str = Field(..., description="'university' or 'hospital'")
    description: str = Field(default="", max_length=1000, description="Institution description")
    location: str = Field(default="", max_length=300, description="Location / Address")
    logo_url: str | None = Field(default=None, description="Logo URL")
    status: str = Field(default="active", description="'active' or 'inactive'")


class KnowledgeModeUpdate(BaseModel):
    """Payload to update an existing knowledge mode."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=150)
    short_name: str | None = Field(default=None, min_length=1, max_length=30)
    category: str | None = Field(default=None, description="'university' or 'hospital'")
    description: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=300)
    logo_url: str | None = Field(default=None)
    status: str | None = Field(default=None, description="'active' or 'inactive'")


class KnowledgeModeListResponse(BaseModel):
    """Response containing list of knowledge modes."""

    model_config = ConfigDict(extra="ignore")

    modes: list[KnowledgeModeResponse]
    active_mode_id: str | None
    total: int
    timestamp: float


class KnowledgeModeActivateResponse(BaseModel):
    """Response after activating a knowledge mode."""

    model_config = ConfigDict(extra="ignore")

    status: str = "activated"
    active_mode_id: str
    name: str
    institution_type: str
    institution_name: str
    items_count: int
    timestamp: float


class ModeItemResponse(BaseModel):
    """Q&A item representation for a knowledge mode."""

    model_config = ConfigDict(extra="ignore")

    item_id: str
    mode_id: str | None
    question_en: str
    answer_en: str
    question_bn: str
    answer_bn: str
    category: str
    tenant_id: str | None = None
    robot_id: str | None = None
    created_at: str
    updated_at: str


class ModeItemListResponse(BaseModel):
    """List of Q&A items for a knowledge mode."""

    model_config = ConfigDict(extra="ignore")

    mode_id: str
    items: list[ModeItemResponse]
    total: int
    timestamp: float


class ModeItemCreate(BaseModel):
    """Payload to add a new Q&A item to a mode."""

    model_config = ConfigDict(extra="forbid")

    question_en: str = Field(default="", description="Question in English")
    answer_en: str = Field(default="", description="Answer in English")
    question_bn: str = Field(default="", description="Question in Bangla")
    answer_bn: str = Field(default="", description="Answer in Bangla")
    category: str = Field(default="general", description="Category tag")


class ModeItemUpdate(BaseModel):
    """Payload to update an existing Q&A item in a mode."""

    model_config = ConfigDict(extra="forbid")

    question_en: str | None = Field(default=None)
    answer_en: str | None = Field(default=None)
    question_bn: str | None = Field(default=None)
    answer_bn: str | None = Field(default=None)
    category: str | None = Field(default=None)


class KnowledgeItemResponse(BaseModel):
    """Public knowledge item representation."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., description="Unique knowledge item identifier e.g. kb-1")
    index: int = Field(..., description="Zero-based row index in CSV")
    question_en: str = Field(default="", description="Question in English")
    answer_en: str = Field(default="", description="Answer in English")
    question_bn: str = Field(default="", description="Question in Bangla")
    answer_bn: str = Field(default="", description="Answer in Bangla")
    institution_type: str = Field(default="general", description="university, clinic, or general")
    tenant_id: str | None = Field(default=None, description="Owning tenant/Admin UID")
    robot_id: str | None = Field(default=None, description="Owning Robot ID")


class KnowledgeListResponse(BaseModel):
    """List of institutional knowledge items."""

    model_config = ConfigDict(extra="forbid")

    items: list[KnowledgeItemResponse]
    total: int
    timestamp: float


class KnowledgeItemCreate(BaseModel):
    """Payload to create a new knowledge item."""

    model_config = ConfigDict(extra="forbid")

    question_en: str = Field(default="", description="Question in English")
    answer_en: str = Field(default="", description="Answer in English")
    question_bn: str = Field(default="", description="Question in Bangla")
    answer_bn: str = Field(default="", description="Answer in Bangla")
    institution_type: str = Field(default="general", description="university, clinic, or general")
    tenant_id: str | None = Field(default=None, description="Owning tenant/Admin UID")
    robot_id: str | None = Field(default=None, description="Owning Robot ID")


class KnowledgeItemUpdate(BaseModel):
    """Payload to update an existing knowledge item."""

    model_config = ConfigDict(extra="forbid")

    question_en: str | None = Field(default=None, description="Question in English")
    answer_en: str | None = Field(default=None, description="Answer in English")
    question_bn: str | None = Field(default=None, description="Question in Bangla")
    answer_bn: str | None = Field(default=None, description="Answer in Bangla")
    institution_type: str | None = Field(default=None, description="university, clinic, or general")
    tenant_id: str | None = Field(default=None, description="Owning tenant/Admin UID")
    robot_id: str | None = Field(default=None, description="Owning Robot ID")


class KnowledgeDeleteResponse(BaseModel):
    """Response confirming knowledge item deletion."""

    model_config = ConfigDict(extra="forbid")

    status: str = "deleted"
    id: str
    timestamp: float


class KnowledgeReloadResponse(BaseModel):
    """Sanitized response indicating the result of a knowledge reload."""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(
        default="reloaded",
        description="Status of the reload operation.",
    )
    facts_count: int = Field(
        ...,
        description="Total number of public facts currently loaded into runtime memory.",
    )
    timestamp: float = Field(
        ...,
        description="Epoch timestamp when reload completed.",
    )


@router.get(
    "/items",
    response_model=KnowledgeListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="List all institutional knowledge entries",
    description="Returns all public institutional facts with optional search query and mode filtering.",
)
async def list_knowledge_items(
    request: Request,
    query: str | None = Query(
        default=None, description="Search keyword matching across all Q&A fields"
    ),
    institution_type: str | None = Query(
        default=None, description="Filter by mode: university, clinic, general, or all"
    ),
    robot_id: str | None = Query(default=None, description="Filter by assigned Robot ID"),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeListResponse:
    """Fetch all knowledge items with optional query filter."""
    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID") or robot_id
    facts = knowledge_service.get_all_facts(
        query=query,
        institution_type=institution_type,
        tenant_id=tenant_id,
        robot_id=effective_robot_id,
    )
    return KnowledgeListResponse(
        items=[KnowledgeItemResponse(**f) for f in facts],
        total=len(facts),
        timestamp=time.time(),
    )


@router.post(
    "/items",
    response_model=KnowledgeItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_knowledge_manage],
    summary="Create a new institutional knowledge entry",
    description="Appends a new Q&A fact to persistent knowledge CSV and automatically reloads runtime facts.",
)
async def create_knowledge_item(
    payload: KnowledgeItemCreate,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeItemResponse:
    """Add a new fact to the knowledge base."""
    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID") or payload.robot_id
    try:
        created = knowledge_service.add_fact(
            question_en=payload.question_en,
            answer_en=payload.answer_en,
            question_bn=payload.question_bn,
            answer_bn=payload.answer_bn,
            institution_type=payload.institution_type,
            tenant_id=tenant_id,
            robot_id=effective_robot_id,
        )
        return KnowledgeItemResponse(**created)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e


@router.get(
    "/items/{item_id}",
    response_model=KnowledgeItemResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Get a knowledge item by ID",
)
async def get_knowledge_item(
    item_id: str,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeItemResponse:
    """Fetch a single knowledge item."""
    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID")
    item = knowledge_service.get_fact_by_id(
        item_id, tenant_id=tenant_id, robot_id=effective_robot_id
    )
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge item '{item_id}' not found.",
        )
    return KnowledgeItemResponse(**item)


@router.put(
    "/items/{item_id}",
    response_model=KnowledgeItemResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Update an existing knowledge entry",
    description="Updates an existing fact in persistent CSV and automatically reloads runtime facts.",
)
async def update_knowledge_item(
    item_id: str,
    payload: KnowledgeItemUpdate,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeItemResponse:
    """Update a fact in the knowledge base."""
    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID") or payload.robot_id
    try:
        updated = knowledge_service.update_fact(
            item_id=item_id,
            question_en=payload.question_en,
            answer_en=payload.answer_en,
            question_bn=payload.question_bn,
            answer_bn=payload.answer_bn,
            institution_type=payload.institution_type,
            tenant_id=tenant_id,
            robot_id=effective_robot_id,
        )
        return KnowledgeItemResponse(**updated)
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        ) from e


@router.delete(
    "/items/{item_id}",
    response_model=KnowledgeDeleteResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Delete a knowledge entry",
    description="Deletes a fact from persistent CSV and reloads runtime facts.",
)
async def delete_knowledge_item(
    item_id: str,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeDeleteResponse:
    """Delete a fact from the knowledge base."""
    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID")
    try:
        knowledge_service.delete_fact(item_id, tenant_id=tenant_id, robot_id=effective_robot_id)
        return KnowledgeDeleteResponse(
            status="deleted",
            id=item_id,
            timestamp=time.time(),
        )
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        ) from e
    except KeyError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        ) from e


@router.post(
    "/reload",
    response_model=KnowledgeReloadResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Reload public institutional knowledge from CSV",
    description=(
        "Reloads the knowledge CSV into runtime memory without restarting the robot service. "
        "Requires operator scope: knowledge:manage."
    ),
)
async def reload_knowledge(
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeReloadResponse:
    """Reload public facts from disk into memory."""
    count = knowledge_service.reload()
    return KnowledgeReloadResponse(
        status="reloaded",
        facts_count=count,
        timestamp=time.time(),
    )


# ==============================================================================
# Institutional Knowledge Modes Endpoints
# ==============================================================================


@router.get(
    "/modes",
    response_model=KnowledgeModeListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="List all institutional knowledge modes",
)
async def list_knowledge_modes(
    category: str | None = Query(
        default=None, description="Filter by category: university, hospital"
    ),
    status_filter: str | None = Query(
        default=None, alias="status", description="Filter by status: active, inactive"
    ),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeListResponse:
    """Fetch all available institutional knowledge modes."""
    repo = _resolve_repo(knowledge_service)
    active_id = knowledge_service.active_mode_id

    if repo is not None and hasattr(repo, "list_knowledge_modes"):
        raw_modes = repo.list_knowledge_modes(category=category, status=status_filter)
        counts = repo.count_items_by_mode()
    else:
        from dh360_hi.backend.institution_profiles import BUILTIN_KNOWLEDGE_MODES

        raw_modes = [
            m
            for m in BUILTIN_KNOWLEDGE_MODES
            if (not category or m.category == category)
            and (not status_filter or m.status == status_filter)
        ]
        counts = {m.mode_id: 10 for m in BUILTIN_KNOWLEDGE_MODES}

    modes = [
        KnowledgeModeResponse(
            mode_id=m.mode_id,
            name=m.name,
            short_name=m.short_name,
            category=m.category,
            description=m.description,
            location=m.location,
            status=m.status,
            is_builtin=m.is_builtin,
            logo_url=m.logo_url,
            item_count=counts.get(m.mode_id, 0),
            is_active=(m.mode_id == active_id),
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m in raw_modes
    ]
    return KnowledgeModeListResponse(
        modes=modes,
        active_mode_id=active_id,
        total=len(modes),
        timestamp=time.time(),
    )


@router.get(
    "/active-mode",
    response_model=KnowledgeModeResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Get the currently active knowledge mode",
)
async def get_active_mode(
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeResponse:
    """Fetch active knowledge mode details for the robot."""
    active_id = knowledge_service.active_mode_id or "univ-ewu"
    repo = _resolve_repo(knowledge_service)
    mode = None
    if repo is not None and hasattr(repo, "get_knowledge_mode"):
        mode = repo.get_knowledge_mode(active_id)
    if mode is None:
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        mode = BUILTIN_MODE_MAP.get(active_id)

    if mode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Active knowledge mode '{active_id}' not found.",
        )
    count = 0
    if repo is not None and hasattr(repo, "count_knowledge_items"):
        count = repo.count_knowledge_items(mode_id=active_id)
    else:
        count = len(knowledge_service._public_facts)

    return KnowledgeModeResponse(
        mode_id=mode.mode_id,
        name=mode.name,
        short_name=mode.short_name,
        category=mode.category,
        description=mode.description,
        location=mode.location,
        status=mode.status,
        is_builtin=mode.is_builtin,
        logo_url=mode.logo_url,
        item_count=count,
        is_active=True,
        created_at=mode.created_at,
        updated_at=mode.updated_at,
    )


@router.post(
    "/modes/{mode_id}/activate",
    response_model=KnowledgeModeActivateResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Activate an institutional knowledge mode for the robot",
)
async def activate_knowledge_mode(
    mode_id: str,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeActivateResponse:
    """Activate an institution knowledge mode and update robot persona."""
    repo = _resolve_repo(knowledge_service)
    mode = None
    if repo is not None and hasattr(repo, "get_knowledge_mode"):
        mode = repo.get_knowledge_mode(mode_id)
    if mode is None:
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        mode = BUILTIN_MODE_MAP.get(mode_id)

    if mode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge mode '{mode_id}' not found.",
        )

    # A provisioned robot's mode comes only from its persisted knowledgeModeId. This
    # endpoint must not act as a second assignment mechanism that overrides it.
    if knowledge_service.is_robot_bound and mode_id != knowledge_service.active_mode_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This robot's knowledge mode follows its assigned configuration. "
                "Change the robot's knowledge mode assignment instead."
            ),
        )

    # 1. Update KnowledgeService
    knowledge_service.set_knowledge_mode(mode_id)

    # 2. Update DialogueCoordinator LLM instruction if active
    coord: Any = getattr(request.app.state, "dialogue_coordinator", None)
    if coord is not None:
        llm = getattr(coord, "_llm_provider", None)
        if llm is not None and hasattr(llm, "update_system_instruction"):
            from dh360_hi.integrations.eliva.adapters import build_kbcon_system_instruction

            new_instruction = build_kbcon_system_instruction(
                institution_type=knowledge_service.institution_type,
                institution_name=knowledge_service.institution_name,
                knowledge_mode_id=knowledge_service.active_mode_id,
            )
            llm.update_system_instruction(new_instruction)

    return KnowledgeModeActivateResponse(
        status="activated",
        active_mode_id=mode.mode_id,
        name=mode.name,
        institution_type=knowledge_service.institution_type,
        institution_name=knowledge_service.institution_name,
        items_count=len(knowledge_service._public_facts),
        timestamp=time.time(),
    )


@router.post(
    "/modes",
    response_model=KnowledgeModeResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_knowledge_manage],
    summary="Create a custom institutional knowledge mode",
)
async def create_knowledge_mode(
    payload: KnowledgeModeCreate,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeResponse:
    """Add a new custom institution knowledge mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "create_knowledge_mode"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Mode persistence is not available in current storage backend.",
        )

    now_iso = datetime.now(UTC).isoformat()
    slug = re.sub(r"[^a-z0-9]+", "-", payload.short_name.lower()).strip("-")
    mode_id = f"custom-{slug}" if slug else f"custom-{uuid.uuid4().hex[:8]}"

    # Ensure unique mode_id
    if repo.get_knowledge_mode(mode_id):
        mode_id = f"{mode_id}-{uuid.uuid4().hex[:4]}"

    record = KnowledgeModeRecord(
        mode_id=mode_id,
        name=payload.name.strip(),
        short_name=payload.short_name.strip(),
        category=payload.category.strip().lower(),
        description=payload.description.strip(),
        location=payload.location.strip(),
        status=payload.status.strip().lower(),
        is_builtin=False,
        logo_url=payload.logo_url,
        created_at=now_iso,
        updated_at=now_iso,
    )
    created = repo.create_knowledge_mode(record)
    return KnowledgeModeResponse(
        mode_id=created.mode_id,
        name=created.name,
        short_name=created.short_name,
        category=created.category,
        description=created.description,
        location=created.location,
        status=created.status,
        is_builtin=created.is_builtin,
        logo_url=created.logo_url,
        item_count=0,
        is_active=False,
        created_at=created.created_at,
        updated_at=created.updated_at,
    )


@router.get(
    "/modes/{mode_id}",
    response_model=KnowledgeModeResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Get knowledge mode details by ID",
)
async def get_knowledge_mode(
    mode_id: str,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeResponse:
    """Fetch details of a single knowledge mode."""
    repo = _resolve_repo(knowledge_service)
    mode = None
    if repo is not None and hasattr(repo, "get_knowledge_mode"):
        mode = repo.get_knowledge_mode(mode_id)
    if mode is None:
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        mode = BUILTIN_MODE_MAP.get(mode_id)

    if mode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge mode '{mode_id}' not found.",
        )

    count = 0
    if repo is not None and hasattr(repo, "count_knowledge_items"):
        count = repo.count_knowledge_items(mode_id=mode_id)

    return KnowledgeModeResponse(
        mode_id=mode.mode_id,
        name=mode.name,
        short_name=mode.short_name,
        category=mode.category,
        description=mode.description,
        location=mode.location,
        status=mode.status,
        is_builtin=mode.is_builtin,
        logo_url=mode.logo_url,
        item_count=count,
        is_active=(mode.mode_id == knowledge_service.active_mode_id),
        created_at=mode.created_at,
        updated_at=mode.updated_at,
    )


@router.put(
    "/modes/{mode_id}",
    response_model=KnowledgeModeResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Update an existing knowledge mode",
)
async def update_knowledge_mode(
    mode_id: str,
    payload: KnowledgeModeUpdate,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> KnowledgeModeResponse:
    """Update settings of an existing knowledge mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "update_knowledge_mode"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Mode persistence is not available in current storage backend.",
        )

    existing = repo.get_knowledge_mode(mode_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge mode '{mode_id}' not found.",
        )

    now_iso = datetime.now(UTC).isoformat()
    new_name = existing.name
    new_short = existing.short_name
    new_cat = existing.category
    if not existing.is_builtin:
        if payload.name is not None:
            new_name = payload.name.strip()
        if payload.short_name is not None:
            new_short = payload.short_name.strip()
        if payload.category is not None:
            new_cat = payload.category.strip().lower()

    updated_record = KnowledgeModeRecord(
        mode_id=existing.mode_id,
        name=new_name,
        short_name=new_short,
        category=new_cat,
        description=payload.description.strip()
        if payload.description is not None
        else existing.description,
        location=payload.location.strip() if payload.location is not None else existing.location,
        status=payload.status.strip().lower() if payload.status is not None else existing.status,
        is_builtin=existing.is_builtin,
        logo_url=payload.logo_url if payload.logo_url is not None else existing.logo_url,
        created_at=existing.created_at,
        updated_at=now_iso,
    )
    updated = repo.update_knowledge_mode(updated_record)
    count = repo.count_knowledge_items(mode_id=mode_id)
    return KnowledgeModeResponse(
        mode_id=updated.mode_id,
        name=updated.name,
        short_name=updated.short_name,
        category=updated.category,
        description=updated.description,
        location=updated.location,
        status=updated.status,
        is_builtin=updated.is_builtin,
        logo_url=updated.logo_url,
        item_count=count,
        is_active=(updated.mode_id == knowledge_service.active_mode_id),
        created_at=updated.created_at,
        updated_at=updated.updated_at,
    )


@router.delete(
    "/modes/{mode_id}",
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Delete a custom knowledge mode",
)
async def delete_knowledge_mode(
    mode_id: str,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> dict[str, Any]:
    """Delete a custom knowledge mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "delete_knowledge_mode"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Mode persistence is not available in current storage backend.",
        )

    existing = repo.get_knowledge_mode(mode_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge mode '{mode_id}' not found.",
        )

    if existing.is_builtin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Built-in institution modes cannot be deleted.",
        )

    if existing.mode_id == knowledge_service.active_mode_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete the currently active knowledge mode. Switch to another mode first.",
        )

    repo.delete_knowledge_mode(mode_id)
    return {"status": "deleted", "mode_id": mode_id, "timestamp": time.time()}


@router.get(
    "/modes/{mode_id}/items",
    response_model=ModeItemListResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="List Q&A items for a knowledge mode",
)
async def list_mode_items(
    mode_id: str,
    query: str | None = Query(default=None),
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> ModeItemListResponse:
    """Fetch all Q&A items belonging to a knowledge mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is not None and hasattr(repo, "list_knowledge_items"):
        raw_items = repo.list_knowledge_items(mode_id=mode_id, query=query)
    else:
        from dh360_hi.backend.institution_profiles import BUILTIN_KNOWLEDGE_ITEMS

        raw_items = [
            it
            for it in BUILTIN_KNOWLEDGE_ITEMS
            if it.mode_id == mode_id
            and (
                not query
                or query.lower() in it.question_en.lower()
                or query.lower() in it.answer_en.lower()
            )
        ]

    items = [
        ModeItemResponse(
            item_id=it.item_id,
            mode_id=it.mode_id,
            question_en=it.question_en,
            answer_en=it.answer_en,
            question_bn=it.question_bn,
            answer_bn=it.answer_bn,
            category=it.category,
            tenant_id=it.tenant_id,
            robot_id=it.robot_id,
            created_at=it.created_at,
            updated_at=it.updated_at,
        )
        for it in raw_items
    ]
    return ModeItemListResponse(
        mode_id=mode_id,
        items=items,
        total=len(items),
        timestamp=time.time(),
    )


@router.post(
    "/modes/{mode_id}/items",
    response_model=ModeItemResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_knowledge_manage],
    summary="Create a new Q&A item for a knowledge mode",
)
async def create_mode_item(
    mode_id: str,
    payload: ModeItemCreate,
    request: Request,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> ModeItemResponse:
    """Add a new Q&A item to a mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "create_knowledge_item"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Item persistence is not available in current storage backend.",
        )
    mode = repo.get_knowledge_mode(mode_id)
    if mode is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Knowledge mode '{mode_id}' not found.",
        )

    tenant_id = request.headers.get("X-Tenant-ID")
    effective_robot_id = request.headers.get("X-Robot-ID")
    now_iso = datetime.now(UTC).isoformat()
    new_item = KnowledgeItemRecord(
        item_id=str(uuid.uuid4()),
        mode_id=mode_id,
        question_en=payload.question_en.strip(),
        answer_en=payload.answer_en.strip(),
        question_bn=payload.question_bn.strip(),
        answer_bn=payload.answer_bn.strip(),
        category=payload.category.strip(),
        tenant_id=tenant_id,
        robot_id=effective_robot_id,
        created_at=now_iso,
        updated_at=now_iso,
    )
    created = repo.create_knowledge_item(new_item)
    if knowledge_service.active_mode_id == mode_id:
        knowledge_service.reload()

    return ModeItemResponse(
        item_id=created.item_id,
        mode_id=created.mode_id,
        question_en=created.question_en,
        answer_en=created.answer_en,
        question_bn=created.question_bn,
        answer_bn=created.answer_bn,
        category=created.category,
        tenant_id=created.tenant_id,
        robot_id=created.robot_id,
        created_at=created.created_at,
        updated_at=created.updated_at,
    )


@router.put(
    "/modes/{mode_id}/items/{item_id}",
    response_model=ModeItemResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Update a Q&A item in a mode",
)
async def update_mode_item(
    mode_id: str,
    item_id: str,
    payload: ModeItemUpdate,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> ModeItemResponse:
    """Update a specific Q&A item."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "update_knowledge_item"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Item persistence is not available in current storage backend.",
        )
    existing = repo.get_knowledge_item(item_id)
    if existing is None or existing.mode_id != mode_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found in mode '{mode_id}'.",
        )

    now_iso = datetime.now(UTC).isoformat()
    updated_item = KnowledgeItemRecord(
        item_id=existing.item_id,
        mode_id=existing.mode_id,
        question_en=payload.question_en.strip()
        if payload.question_en is not None
        else existing.question_en,
        answer_en=payload.answer_en.strip()
        if payload.answer_en is not None
        else existing.answer_en,
        question_bn=payload.question_bn.strip()
        if payload.question_bn is not None
        else existing.question_bn,
        answer_bn=payload.answer_bn.strip()
        if payload.answer_bn is not None
        else existing.answer_bn,
        category=payload.category.strip() if payload.category is not None else existing.category,
        tenant_id=existing.tenant_id,
        robot_id=existing.robot_id,
        created_at=existing.created_at,
        updated_at=now_iso,
    )
    updated = repo.update_knowledge_item(updated_item)
    if knowledge_service.active_mode_id == mode_id:
        knowledge_service.reload()

    return ModeItemResponse(
        item_id=updated.item_id,
        mode_id=updated.mode_id,
        question_en=updated.question_en,
        answer_en=updated.answer_en,
        question_bn=updated.question_bn,
        answer_bn=updated.answer_bn,
        category=updated.category,
        tenant_id=updated.tenant_id,
        robot_id=updated.robot_id,
        created_at=updated.created_at,
        updated_at=updated.updated_at,
    )


@router.delete(
    "/modes/{mode_id}/items/{item_id}",
    status_code=status.HTTP_200_OK,
    dependencies=[_knowledge_manage],
    summary="Delete a Q&A item from a mode",
)
async def delete_mode_item(
    mode_id: str,
    item_id: str,
    knowledge_service: KnowledgeService = Depends(get_knowledge_service),
    _principal: OperatorPrincipal = _knowledge_manage,
) -> dict[str, Any]:
    """Delete a specific Q&A item from a mode."""
    repo = _resolve_repo(knowledge_service)
    if repo is None or not hasattr(repo, "delete_knowledge_item"):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Item persistence is not available in current storage backend.",
        )
    existing = repo.get_knowledge_item(item_id)
    if existing is None or existing.mode_id != mode_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{item_id}' not found in mode '{mode_id}'.",
        )

    repo.delete_knowledge_item(item_id)
    if knowledge_service.active_mode_id == mode_id:
        knowledge_service.reload()

    return {"status": "deleted", "item_id": item_id, "timestamp": time.time()}
