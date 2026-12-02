"""SQLite repository implementation for Person and Face Embedding persistence."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from dh360_hi.backend.database import DatabaseManager
from dh360_hi.backend.exceptions import (
    DuplicateEmbeddingError,
    DuplicatePersonError,
    ForeignKeyViolationError,
    PersonNotFoundError,
)
from dh360_hi.backend.models import (
    ConsentStatus,
    EmbeddingRecord,
    KnowledgeItemRecord,
    KnowledgeModeRecord,
    PersonRecord,
    PersonStatus,
    validate_uuid,
)


class BasePersonRepository(ABC):
    """Abstract interface for Person and Face Embedding persistence operations."""

    @abstractmethod
    def create_person(self, person: PersonRecord) -> PersonRecord:
        """Persist a new person record."""

    @abstractmethod
    def get_person(self, person_id: str) -> PersonRecord | None:
        """Retrieve a person record by person ID."""

    @abstractmethod
    def list_persons(
        self,
        status: PersonStatus | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> list[PersonRecord]:
        """List person records, optionally filtered by lifecycle status, tenant, and robot."""

    @abstractmethod
    def update_person(self, person: PersonRecord) -> PersonRecord:
        """Update an existing person record."""

    @abstractmethod
    def delete_person(self, person_id: str) -> bool:
        """Delete a person record and cascade delete their embeddings."""

    @abstractmethod
    def add_embedding(self, embedding: EmbeddingRecord) -> EmbeddingRecord:
        """Persist a single face embedding vector."""

    @abstractmethod
    def add_embeddings(self, embeddings: list[EmbeddingRecord]) -> list[EmbeddingRecord]:
        """Persist a batch of face embeddings in a single atomic transaction."""

    @abstractmethod
    def get_embedding(self, embedding_id: str) -> EmbeddingRecord | None:
        """Retrieve a single face embedding record by ID."""

    @abstractmethod
    def get_embeddings_for_person(self, person_id: str) -> list[EmbeddingRecord]:
        """Retrieve all embedding records associated with a specific person ID."""

    @abstractmethod
    def get_all_embeddings(
        self,
        model_name: str | None = None,
        model_version: str | None = None,
    ) -> list[EmbeddingRecord]:
        """Retrieve all stored embeddings, optionally filtered by model name/version."""

    @abstractmethod
    def delete_embedding(self, embedding_id: str) -> bool:
        """Delete a specific face embedding record by ID."""

    @abstractmethod
    def delete_embeddings_for_person(self, person_id: str) -> int:
        """Delete all face embeddings associated with a specific person ID."""

    @abstractmethod
    def replace_embeddings_for_person(
        self,
        person_id: str,
        embeddings: list[EmbeddingRecord],
    ) -> list[EmbeddingRecord]:
        """Atomically delete old embeddings for a person and persist a new batch."""

    @abstractmethod
    def count_persons(self, status: PersonStatus | None = None) -> int:
        """Count total person records in the repository."""

    @abstractmethod
    def count_embeddings(self, person_id: str | None = None) -> int:
        """Count total embedding records in the repository."""

    @abstractmethod
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Retrieve a persistent setting value by key."""

    @abstractmethod
    def set_setting(self, key: str, value: str) -> None:
        """Store or update a persistent setting value by key."""

    @abstractmethod
    def record_consent_audit(
        self,
        person_id: str,
        previous_status: str,
        new_status: str,
        changed_by_uid: str,
        changed_by_name: str | None = None,
        notes: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an immutable audit log entry for a consent status transition."""

    @abstractmethod
    def get_consent_audit_history(
        self,
        person_id: str,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve chronological consent audit logs for a person."""

    @abstractmethod
    def list_knowledge_modes(
        self,
        category: str | None = None,
        status: str | None = None,
    ) -> list[KnowledgeModeRecord]:
        """List knowledge modes with optional category and status filtering."""

    @abstractmethod
    def get_knowledge_mode(self, mode_id: str) -> KnowledgeModeRecord | None:
        """Get a single knowledge mode by ID."""

    @abstractmethod
    def create_knowledge_mode(self, mode: KnowledgeModeRecord) -> KnowledgeModeRecord:
        """Create a new knowledge mode."""

    @abstractmethod
    def update_knowledge_mode(self, mode: KnowledgeModeRecord) -> KnowledgeModeRecord:
        """Update an existing knowledge mode."""

    @abstractmethod
    def delete_knowledge_mode(self, mode_id: str) -> bool:
        """Delete a knowledge mode and its associated items."""

    @abstractmethod
    def list_knowledge_items(
        self,
        mode_id: str | None = None,
        query: str | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
        include_general: bool = False,
    ) -> list[KnowledgeItemRecord]:
        """List knowledge items with optional mode, search query, and scoping."""

    @abstractmethod
    def get_knowledge_item(self, item_id: str) -> KnowledgeItemRecord | None:
        """Get a single knowledge item by ID."""

    @abstractmethod
    def create_knowledge_item(self, item: KnowledgeItemRecord) -> KnowledgeItemRecord:
        """Create a new knowledge item."""

    @abstractmethod
    def update_knowledge_item(self, item: KnowledgeItemRecord) -> KnowledgeItemRecord:
        """Update an existing knowledge item."""

    @abstractmethod
    def delete_knowledge_item(self, item_id: str) -> bool:
        """Delete a knowledge item by ID."""

    @abstractmethod
    def count_knowledge_items(self, mode_id: str | None = None) -> int:
        """Count knowledge items in a mode or overall."""

    @abstractmethod
    def count_items_by_mode(self) -> dict[str, int]:
        """Return a mapping of mode_id to count of knowledge items."""


class SQLitePersonRepository(BasePersonRepository):
    """SQLite-backed implementation of BasePersonRepository."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    @property
    def db_manager(self) -> DatabaseManager:
        """Underlying DatabaseManager instance."""
        return self._db

    @staticmethod
    def _row_to_person(row: sqlite3.Row) -> PersonRecord:
        """Convert a database row to a PersonRecord instance."""
        keys = row.keys() if hasattr(row, "keys") else ()
        return PersonRecord(
            person_id=row["person_id"],
            display_name=row["display_name"],
            preferred_name=row["preferred_name"],
            status=PersonStatus(row["status"]),
            consent_status=ConsentStatus(row["consent_status"]),
            consent_timestamp=row["consent_timestamp"],
            notes=row["notes"],
            role=row["role"] if "role" in keys else None,
            department=row["department"] if "department" in keys else None,
            office_room=row["office_room"] if "office_room" in keys else None,
            working_hours=row["working_hours"] if "working_hours" in keys else None,
            profile_description=(
                row["profile_description"] if "profile_description" in keys else None
            ),
            ai_qa_pairs_json=(
                row["ai_qa_pairs"]
                if "ai_qa_pairs" in keys and row["ai_qa_pairs"] is not None
                else "[]"
            ),
            tenant_id=row["tenant_id"] if "tenant_id" in keys else None,
            robot_id=row["robot_id"] if "robot_id" in keys else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_embedding(row: sqlite3.Row) -> EmbeddingRecord:
        """Convert a database row to an EmbeddingRecord instance."""
        return EmbeddingRecord(
            embedding_id=row["embedding_id"],
            person_id=row["person_id"],
            embedding=bytes(row["embedding"]),
            dimension=int(row["dimension"]),
            model_name=row["model_name"],
            model_version=row["model_version"],
            quality_score=float(row["quality_score"]) if row["quality_score"] is not None else None,
            enrollment_batch_id=row["enrollment_batch_id"],
            created_at=row["created_at"],
        )

    def create_person(self, person: PersonRecord) -> PersonRecord:
        """Persist a new person record."""
        query = """
        INSERT INTO persons (
            person_id, display_name, preferred_name, status,
            consent_status, consent_timestamp, notes,
            role, department, office_room, working_hours, profile_description, ai_qa_pairs,
            tenant_id, robot_id,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        try:
            with self._db.transaction() as cur:
                cur.execute(
                    query,
                    (
                        person.person_id,
                        person.display_name,
                        person.preferred_name,
                        person.status.value,
                        person.consent_status.value,
                        person.consent_timestamp,
                        person.notes,
                        person.role,
                        person.department,
                        person.office_room,
                        person.working_hours,
                        person.profile_description,
                        person.ai_qa_pairs_json,
                        person.tenant_id,
                        person.robot_id,
                        person.created_at,
                        person.updated_at,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            msg = f"Person with ID '{person.person_id}' already exists: {exc}"
            raise DuplicatePersonError(msg) from exc

        return person

    def get_person(self, person_id: str) -> PersonRecord | None:
        """Retrieve a person record by person ID."""
        valid_id = validate_uuid(person_id, "person_id")
        query = "SELECT * FROM persons WHERE person_id = ?;"
        with self._db.readonly_cursor() as cur:
            cur.execute(query, (valid_id,))
            row = cur.fetchone()
            return self._row_to_person(row) if row else None

    def list_persons(
        self,
        status: PersonStatus | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
    ) -> list[PersonRecord]:
        """List person records, optionally filtered by lifecycle status, tenant, and robot."""
        conditions: list[str] = []
        params_list: list[Any] = []

        if status is not None:
            conditions.append("status = ?")
            params_list.append(status.value)
        if tenant_id is not None:
            conditions.append("tenant_id = ?")
            params_list.append(tenant_id)
        if robot_id is not None:
            conditions.append("robot_id = ?")
            params_list.append(robot_id)

        where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT * FROM persons{where_clause} ORDER BY created_at ASC;"

        with self._db.readonly_cursor() as cur:
            cur.execute(query, tuple(params_list))
            rows = cur.fetchall()
            return [self._row_to_person(r) for r in rows]

    def update_person(self, person: PersonRecord) -> PersonRecord:
        """Update an existing person record."""
        query = """
        UPDATE persons SET
            display_name = ?,
            preferred_name = ?,
            status = ?,
            consent_status = ?,
            consent_timestamp = ?,
            notes = ?,
            role = ?,
            department = ?,
            office_room = ?,
            working_hours = ?,
            profile_description = ?,
            ai_qa_pairs = ?,
            tenant_id = COALESCE(?, tenant_id),
            robot_id = ?,
            updated_at = ?
        WHERE person_id = ?;
        """
        with self._db.transaction() as cur:
            cur.execute(
                query,
                (
                    person.display_name,
                    person.preferred_name,
                    person.status.value,
                    person.consent_status.value,
                    person.consent_timestamp,
                    person.notes,
                    person.role,
                    person.department,
                    person.office_room,
                    person.working_hours,
                    person.profile_description,
                    person.ai_qa_pairs_json,
                    person.tenant_id,
                    person.robot_id,
                    person.updated_at,
                    person.person_id,
                ),
            )
            if cur.rowcount == 0:
                msg = f"Cannot update: person '{person.person_id}' not found"
                raise PersonNotFoundError(msg)

        return person

    def delete_person(self, person_id: str) -> bool:
        """Delete a person record and cascade delete their embeddings."""
        valid_id = validate_uuid(person_id, "person_id")
        query = "DELETE FROM persons WHERE person_id = ?;"
        with self._db.transaction() as cur:
            cur.execute(query, (valid_id,))
            return cur.rowcount > 0

    def add_embedding(self, embedding: EmbeddingRecord) -> EmbeddingRecord:
        """Persist a single face embedding vector."""
        query = """
        INSERT INTO face_embeddings (
            embedding_id, person_id, embedding, dimension,
            model_name, model_version, quality_score, enrollment_batch_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        try:
            with self._db.transaction() as cur:
                cur.execute(
                    query,
                    (
                        embedding.embedding_id,
                        embedding.person_id,
                        embedding.embedding,
                        embedding.dimension,
                        embedding.model_name,
                        embedding.model_version,
                        embedding.quality_score,
                        embedding.enrollment_batch_id,
                        embedding.created_at,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            err_msg = str(exc).lower()
            if "foreign key" in err_msg:
                msg = f"Foreign key violation: Person '{embedding.person_id}' does not exist"
                raise ForeignKeyViolationError(msg) from exc
            if "unique" in err_msg or "primary key" in err_msg:
                msg = f"Embedding with ID '{embedding.embedding_id}' already exists"
                raise DuplicateEmbeddingError(msg) from exc
            raise

        return embedding

    def add_embeddings(self, embeddings: list[EmbeddingRecord]) -> list[EmbeddingRecord]:
        """Persist a batch of face embeddings in a single atomic transaction."""
        if not embeddings:
            return []

        query = """
        INSERT INTO face_embeddings (
            embedding_id, person_id, embedding, dimension,
            model_name, model_version, quality_score, enrollment_batch_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        payload = [
            (
                e.embedding_id,
                e.person_id,
                e.embedding,
                e.dimension,
                e.model_name,
                e.model_version,
                e.quality_score,
                e.enrollment_batch_id,
                e.created_at,
            )
            for e in embeddings
        ]
        try:
            with self._db.transaction() as cur:
                cur.executemany(query, payload)
        except sqlite3.IntegrityError as exc:
            err_msg = str(exc).lower()
            if "foreign key" in err_msg:
                msg = f"Foreign key violation inserting embeddings batch: {exc}"
                raise ForeignKeyViolationError(msg) from exc
            if "unique" in err_msg or "primary key" in err_msg:
                msg = f"Duplicate embedding key violation in batch: {exc}"
                raise DuplicateEmbeddingError(msg) from exc
            raise

        return embeddings

    def get_embedding(self, embedding_id: str) -> EmbeddingRecord | None:
        """Retrieve a single face embedding record by ID."""
        valid_id = validate_uuid(embedding_id, "embedding_id")
        query = "SELECT * FROM face_embeddings WHERE embedding_id = ?;"
        with self._db.readonly_cursor() as cur:
            cur.execute(query, (valid_id,))
            row = cur.fetchone()
            return self._row_to_embedding(row) if row else None

    def get_embeddings_for_person(self, person_id: str) -> list[EmbeddingRecord]:
        """Retrieve all embedding records associated with a specific person ID."""
        valid_id = validate_uuid(person_id, "person_id")
        query = "SELECT * FROM face_embeddings WHERE person_id = ? ORDER BY created_at ASC;"
        with self._db.readonly_cursor() as cur:
            cur.execute(query, (valid_id,))
            rows = cur.fetchall()
            return [self._row_to_embedding(r) for r in rows]

    def get_all_embeddings(
        self,
        model_name: str | None = None,
        model_version: str | None = None,
    ) -> list[EmbeddingRecord]:
        """Retrieve all stored embeddings, optionally filtered by model name/version."""
        clauses = []
        params: list[str] = []
        if model_name is not None:
            clauses.append("model_name = ?")
            params.append(model_name)
        if model_version is not None:
            clauses.append("model_version = ?")
            params.append(model_version)

        where_str = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM face_embeddings {where_str} ORDER BY created_at ASC;"

        with self._db.readonly_cursor() as cur:
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_embedding(r) for r in rows]

    def delete_embedding(self, embedding_id: str) -> bool:
        """Delete a specific face embedding record by ID."""
        valid_id = validate_uuid(embedding_id, "embedding_id")
        query = "DELETE FROM face_embeddings WHERE embedding_id = ?;"
        with self._db.transaction() as cur:
            cur.execute(query, (valid_id,))
            return cur.rowcount > 0

    def delete_embeddings_for_person(self, person_id: str) -> int:
        """Delete all face embeddings associated with a specific person ID."""
        valid_id = validate_uuid(person_id, "person_id")
        query = "DELETE FROM face_embeddings WHERE person_id = ?;"
        with self._db.transaction() as cur:
            cur.execute(query, (valid_id,))
            return int(cur.rowcount)

    def replace_embeddings_for_person(
        self,
        person_id: str,
        embeddings: list[EmbeddingRecord],
    ) -> list[EmbeddingRecord]:
        """Atomically delete old embeddings for a person and persist a new batch."""
        valid_id = validate_uuid(person_id, "person_id")
        person = self.get_person(valid_id)
        if person is None:
            msg = f"Cannot replace embeddings: person '{valid_id}' not found"
            raise PersonNotFoundError(msg)

        delete_query = "DELETE FROM face_embeddings WHERE person_id = ?;"
        insert_query = """
        INSERT INTO face_embeddings (
            embedding_id, person_id, embedding, dimension,
            model_name, model_version, quality_score, enrollment_batch_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        payload = [
            (
                e.embedding_id,
                e.person_id,
                e.embedding,
                e.dimension,
                e.model_name,
                e.model_version,
                e.quality_score,
                e.enrollment_batch_id,
                e.created_at,
            )
            for e in embeddings
        ]
        try:
            with self._db.transaction() as cur:
                cur.execute(delete_query, (valid_id,))
                if payload:
                    cur.executemany(insert_query, payload)
        except sqlite3.IntegrityError as exc:
            err_msg = str(exc).lower()
            if "foreign key" in err_msg:
                msg = f"Foreign key violation replacing embeddings for person '{valid_id}': {exc}"
                raise ForeignKeyViolationError(msg) from exc
            if "unique" in err_msg or "primary key" in err_msg:
                msg = f"Duplicate embedding key violation in replacement batch: {exc}"
                raise DuplicateEmbeddingError(msg) from exc
            raise

        return embeddings

    def count_persons(self, status: PersonStatus | None = None) -> int:
        """Count total person records in the repository."""
        if status is not None:
            query = "SELECT COUNT(*) FROM persons WHERE status = ?;"
            params: tuple[str, ...] = (status.value,)
        else:
            query = "SELECT COUNT(*) FROM persons;"
            params = ()

        with self._db.readonly_cursor() as cur:
            cur.execute(query, params)
            row = cur.fetchone()
            return int(row[0]) if row else 0

    def count_embeddings(self, person_id: str | None = None) -> int:
        """Count total embedding records in the repository."""
        if person_id is not None:
            valid_id = validate_uuid(person_id, "person_id")
            query = "SELECT COUNT(*) FROM face_embeddings WHERE person_id = ?;"
            params: tuple[str, ...] = (valid_id,)
        else:
            query = "SELECT COUNT(*) FROM face_embeddings;"
            params = ()

        with self._db.readonly_cursor() as cur:
            cur.execute(query, params)
            row = cur.fetchone()
            return int(row[0]) if row else 0

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        """Retrieve a persistent setting value by key."""
        query = "SELECT value FROM system_settings WHERE key = ?;"
        with self._db.readonly_cursor() as cur:
            cur.execute(query, (key,))
            row = cur.fetchone()
            if row is not None and row[0] is not None:
                return str(row[0])
            return default

    def set_setting(self, key: str, value: str) -> None:
        """Store or update a persistent setting value by key."""
        query = """
        INSERT INTO system_settings (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at;
        """
        now_iso = datetime.now(UTC).isoformat()
        with self._db.transaction() as cur:
            cur.execute(query, (key, value, now_iso))

    def record_consent_audit(
        self,
        person_id: str,
        previous_status: str,
        new_status: str,
        changed_by_uid: str,
        changed_by_name: str | None = None,
        notes: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        """Record an immutable audit log entry for a consent status transition."""
        import uuid

        audit_id = str(uuid.uuid4())
        now_iso = datetime.now(UTC).isoformat()
        query = """
        INSERT INTO consent_audit_log (
            audit_id, person_id, tenant_id, previous_status, new_status,
            changed_by_uid, changed_by_name, notes, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        with self._db.transaction() as cur:
            cur.execute(
                query,
                (
                    audit_id,
                    person_id,
                    tenant_id,
                    previous_status,
                    new_status,
                    changed_by_uid,
                    changed_by_name,
                    notes,
                    now_iso,
                ),
            )
        return {
            "audit_id": audit_id,
            "person_id": person_id,
            "tenant_id": tenant_id,
            "previous_status": previous_status,
            "new_status": new_status,
            "changed_by_uid": changed_by_uid,
            "changed_by_name": changed_by_name,
            "notes": notes,
            "timestamp": now_iso,
        }

    def get_consent_audit_history(
        self,
        person_id: str,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve chronological consent audit logs for a person."""
        if tenant_id:
            query = """
            SELECT audit_id, person_id, tenant_id, previous_status, new_status,
                   changed_by_uid, changed_by_name, notes, timestamp
            FROM consent_audit_log
            WHERE person_id = ? AND tenant_id = ?
            ORDER BY timestamp DESC;
            """
            params: tuple[str, ...] = (person_id, tenant_id)
        else:
            query = """
            SELECT audit_id, person_id, tenant_id, previous_status, new_status,
                   changed_by_uid, changed_by_name, notes, timestamp
            FROM consent_audit_log
            WHERE person_id = ?
            ORDER BY timestamp DESC;
            """
            params = (person_id,)

        with self._db.readonly_cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
            return [
                {
                    "audit_id": r[0],
                    "person_id": r[1],
                    "tenant_id": r[2],
                    "previous_status": r[3],
                    "new_status": r[4],
                    "changed_by_uid": r[5],
                    "changed_by_name": r[6],
                    "notes": r[7],
                    "timestamp": r[8],
                }
                for r in rows
            ]

    def list_knowledge_modes(
        self,
        category: str | None = None,
        status: str | None = None,
    ) -> list[KnowledgeModeRecord]:
        """List knowledge modes with optional category and status filtering."""
        sql = "SELECT mode_id, name, short_name, category, description, location, status, is_builtin, logo_url, created_at, updated_at FROM knowledge_modes WHERE 1=1"
        params: list[Any] = []
        if category:
            sql += " AND category = ?"
            params.append(category.strip().lower())
        if status:
            sql += " AND status = ?"
            params.append(status.strip().lower())
        sql += " ORDER BY is_builtin DESC, name ASC;"

        with self._db.readonly_cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            return [
                KnowledgeModeRecord(
                    mode_id=r[0],
                    name=r[1],
                    short_name=r[2],
                    category=r[3],
                    description=r[4] or "",
                    location=r[5] or "",
                    status=r[6] or "active",
                    is_builtin=bool(r[7]),
                    logo_url=r[8],
                    created_at=r[9],
                    updated_at=r[10],
                )
                for r in rows
            ]

    def get_knowledge_mode(self, mode_id: str) -> KnowledgeModeRecord | None:
        """Get a single knowledge mode by ID."""
        sql = "SELECT mode_id, name, short_name, category, description, location, status, is_builtin, logo_url, created_at, updated_at FROM knowledge_modes WHERE mode_id = ?;"
        with self._db.readonly_cursor() as cur:
            cur.execute(sql, (mode_id,))
            r = cur.fetchone()
            if not r:
                return None
            return KnowledgeModeRecord(
                mode_id=r[0],
                name=r[1],
                short_name=r[2],
                category=r[3],
                description=r[4] or "",
                location=r[5] or "",
                status=r[6] or "active",
                is_builtin=bool(r[7]),
                logo_url=r[8],
                created_at=r[9],
                updated_at=r[10],
            )

    def create_knowledge_mode(self, mode: KnowledgeModeRecord) -> KnowledgeModeRecord:
        """Create a new knowledge mode."""
        sql = """
        INSERT INTO knowledge_modes (mode_id, name, short_name, category, description, location, status, is_builtin, logo_url, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        with self._db.transaction() as cur:
            cur.execute(
                sql,
                (
                    mode.mode_id,
                    mode.name,
                    mode.short_name,
                    mode.category,
                    mode.description,
                    mode.location,
                    mode.status,
                    1 if mode.is_builtin else 0,
                    mode.logo_url,
                    mode.created_at,
                    mode.updated_at,
                ),
            )
        return mode

    def update_knowledge_mode(self, mode: KnowledgeModeRecord) -> KnowledgeModeRecord:
        """Update an existing knowledge mode."""
        sql = """
        UPDATE knowledge_modes
        SET name = ?, short_name = ?, category = ?, description = ?, location = ?, status = ?, logo_url = ?, updated_at = ?
        WHERE mode_id = ?;
        """
        with self._db.transaction() as cur:
            cur.execute(
                sql,
                (
                    mode.name,
                    mode.short_name,
                    mode.category,
                    mode.description,
                    mode.location,
                    mode.status,
                    mode.logo_url,
                    mode.updated_at,
                    mode.mode_id,
                ),
            )
        return mode

    def delete_knowledge_mode(self, mode_id: str) -> bool:
        """Delete a knowledge mode and its associated items."""
        sql = "DELETE FROM knowledge_modes WHERE mode_id = ?;"
        with self._db.transaction() as cur:
            cur.execute(sql, (mode_id,))
            return cur.rowcount > 0

    def list_knowledge_items(
        self,
        mode_id: str | None = None,
        query: str | None = None,
        tenant_id: str | None = None,
        robot_id: str | None = None,
        include_general: bool = False,
    ) -> list[KnowledgeItemRecord]:
        """List knowledge items with optional mode, search query, and scoping."""
        sql = """
        SELECT item_id, mode_id, question_en, answer_en, question_bn, answer_bn,
               category, tenant_id, robot_id, created_at, updated_at
        FROM knowledge_items
        WHERE 1=1
        """
        params: list[Any] = []
        if mode_id:
            if include_general:
                sql += " AND (mode_id = ? OR mode_id = 'general' OR mode_id IS NULL)"
            else:
                sql += " AND mode_id = ?"
            params.append(mode_id)
        if tenant_id:
            sql += " AND (tenant_id IS NULL OR tenant_id = ?)"
            params.append(tenant_id)
        if robot_id:
            sql += " AND (robot_id IS NULL OR robot_id = ?)"
            params.append(robot_id)
        if query and query.strip():
            q_like = f"%{query.strip().lower()}%"
            sql += " AND (LOWER(question_en) LIKE ? OR LOWER(answer_en) LIKE ? OR LOWER(question_bn) LIKE ? OR LOWER(answer_bn) LIKE ?)"
            params.extend([q_like, q_like, q_like, q_like])
        sql += " ORDER BY created_at ASC;"

        with self._db.readonly_cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            return [
                KnowledgeItemRecord(
                    item_id=r[0],
                    mode_id=r[1],
                    question_en=r[2] or "",
                    answer_en=r[3] or "",
                    question_bn=r[4] or "",
                    answer_bn=r[5] or "",
                    category=r[6] or "general",
                    tenant_id=r[7],
                    robot_id=r[8],
                    created_at=r[9],
                    updated_at=r[10],
                )
                for r in rows
            ]

    def get_knowledge_item(self, item_id: str) -> KnowledgeItemRecord | None:
        """Get a single knowledge item by ID."""
        sql = """
        SELECT item_id, mode_id, question_en, answer_en, question_bn, answer_bn,
               category, tenant_id, robot_id, created_at, updated_at
        FROM knowledge_items
        WHERE item_id = ?;
        """
        with self._db.readonly_cursor() as cur:
            cur.execute(sql, (item_id,))
            r = cur.fetchone()
            if not r:
                return None
            return KnowledgeItemRecord(
                item_id=r[0],
                mode_id=r[1],
                question_en=r[2] or "",
                answer_en=r[3] or "",
                question_bn=r[4] or "",
                answer_bn=r[5] or "",
                category=r[6] or "general",
                tenant_id=r[7],
                robot_id=r[8],
                created_at=r[9],
                updated_at=r[10],
            )

    def create_knowledge_item(self, item: KnowledgeItemRecord) -> KnowledgeItemRecord:
        """Create a new knowledge item."""
        sql = """
        INSERT INTO knowledge_items (item_id, mode_id, question_en, answer_en, question_bn, answer_bn, category, tenant_id, robot_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """
        with self._db.transaction() as cur:
            cur.execute(
                sql,
                (
                    item.item_id,
                    item.mode_id,
                    item.question_en,
                    item.answer_en,
                    item.question_bn,
                    item.answer_bn,
                    item.category,
                    item.tenant_id,
                    item.robot_id,
                    item.created_at,
                    item.updated_at,
                ),
            )
        return item

    def update_knowledge_item(self, item: KnowledgeItemRecord) -> KnowledgeItemRecord:
        """Update an existing knowledge item."""
        sql = """
        UPDATE knowledge_items
        SET question_en = ?, answer_en = ?, question_bn = ?, answer_bn = ?, category = ?, tenant_id = ?, robot_id = ?, updated_at = ?
        WHERE item_id = ?;
        """
        with self._db.transaction() as cur:
            cur.execute(
                sql,
                (
                    item.question_en,
                    item.answer_en,
                    item.question_bn,
                    item.answer_bn,
                    item.category,
                    item.tenant_id,
                    item.robot_id,
                    item.updated_at,
                    item.item_id,
                ),
            )
        return item

    def delete_knowledge_item(self, item_id: str) -> bool:
        """Delete a knowledge item by ID."""
        sql = "DELETE FROM knowledge_items WHERE item_id = ?;"
        with self._db.transaction() as cur:
            cur.execute(sql, (item_id,))
            return cur.rowcount > 0

    def count_knowledge_items(self, mode_id: str | None = None) -> int:
        """Count knowledge items in a mode or overall."""
        params: tuple[str, ...]
        if mode_id:
            sql = "SELECT COUNT(*) FROM knowledge_items WHERE mode_id = ?;"
            params = (mode_id,)
        else:
            sql = "SELECT COUNT(*) FROM knowledge_items;"
            params = ()
        with self._db.readonly_cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return int(row[0]) if row and row[0] is not None else 0

    def count_items_by_mode(self) -> dict[str, int]:
        """Return a mapping of mode_id to count of knowledge items."""
        sql = "SELECT mode_id, COUNT(*) FROM knowledge_items GROUP BY mode_id;"
        with self._db.readonly_cursor() as cur:
            cur.execute(sql)
            return {str(row[0]): int(row[1]) for row in cur.fetchall() if row and row[0]}

    def ensure_builtin_knowledge_seeded(self) -> None:
        """Ensure the 6 foundational institutions and their Q&A items are seeded."""
        from dh360_hi.backend.institution_profiles import (
            BUILTIN_KNOWLEDGE_ITEMS,
            BUILTIN_KNOWLEDGE_MODES,
        )

        modes = self.list_knowledge_modes()
        existing_mode_ids = {m.mode_id for m in modes}
        for mode in BUILTIN_KNOWLEDGE_MODES:
            if mode.mode_id not in existing_mode_ids:
                try:
                    self.create_knowledge_mode(mode)
                except Exception:
                    pass

        existing_items = {item.item_id: item for item in self.list_knowledge_items()}
        for item in BUILTIN_KNOWLEDGE_ITEMS:
            existing = existing_items.get(item.item_id)
            if existing is None:
                try:
                    self.create_knowledge_item(item)
                except Exception:
                    pass
            elif existing.updated_at < item.updated_at:
                try:
                    self.update_knowledge_item(item)
                except Exception:
                    pass
