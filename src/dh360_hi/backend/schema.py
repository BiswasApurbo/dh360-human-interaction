"""SQLite schema definitions, indices, and version migrations."""

from __future__ import annotations

CURRENT_SCHEMA_VERSION = 7

SCHEMA_V1_SQL = """
-- Schema Version Tracking
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);

-- Persons Table
CREATE TABLE IF NOT EXISTS persons (
    person_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    preferred_name TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    consent_status TEXT NOT NULL DEFAULT 'granted',
    consent_timestamp TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Face Embeddings Table
CREATE TABLE IF NOT EXISTS face_embeddings (
    embedding_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL,
    embedding BLOB NOT NULL,
    dimension INTEGER NOT NULL,
    model_name TEXT NOT NULL,
    model_version TEXT NOT NULL,
    quality_score REAL,
    enrollment_batch_id TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (person_id) REFERENCES persons(person_id) ON DELETE CASCADE
);

-- Performance Indices
CREATE INDEX IF NOT EXISTS idx_face_embeddings_person_id ON face_embeddings(person_id);
CREATE INDEX IF NOT EXISTS idx_face_embeddings_model ON face_embeddings(model_name, model_version);
CREATE INDEX IF NOT EXISTS idx_persons_status ON persons(status);
CREATE INDEX IF NOT EXISTS idx_persons_consent ON persons(consent_status);
"""

SCHEMA_V2_SQL = """
-- Interaction Sessions Table
CREATE TABLE IF NOT EXISTS interaction_sessions (
    session_id TEXT PRIMARY KEY,
    person_id TEXT,
    display_name TEXT,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    duration_seconds REAL NOT NULL,
    final_state TEXT NOT NULL,
    identity_was_known INTEGER NOT NULL,
    identity_transitions_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (person_id) REFERENCES persons(person_id) ON DELETE SET NULL
);

-- Performance Indices for Sessions
CREATE INDEX IF NOT EXISTS idx_interaction_sessions_person_id ON interaction_sessions(person_id);
CREATE INDEX IF NOT EXISTS idx_interaction_sessions_ended_at ON interaction_sessions(ended_at);
CREATE INDEX IF NOT EXISTS idx_interaction_sessions_started_at ON interaction_sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_interaction_sessions_created_at ON interaction_sessions(created_at);
"""

SCHEMA_V3_SQL = """
-- Migration v3: Hospital Profile & AI Context Columns on Persons Table
ALTER TABLE persons ADD COLUMN role TEXT;
ALTER TABLE persons ADD COLUMN department TEXT;
ALTER TABLE persons ADD COLUMN office_room TEXT;
ALTER TABLE persons ADD COLUMN working_hours TEXT;
ALTER TABLE persons ADD COLUMN profile_description TEXT;
ALTER TABLE persons ADD COLUMN ai_qa_pairs TEXT NOT NULL DEFAULT '[]';
"""

SCHEMA_V4_SQL = """
-- Migration v4: System Settings Table for Persistent Configuration
CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

SCHEMA_V5_SQL = """
-- Migration v5: Multi-Tenant Architecture: tenant_id and robot_id columns on persons table
ALTER TABLE persons ADD COLUMN tenant_id TEXT;
ALTER TABLE persons ADD COLUMN robot_id TEXT;
CREATE INDEX IF NOT EXISTS idx_persons_tenant_id ON persons(tenant_id);
CREATE INDEX IF NOT EXISTS idx_persons_robot_id ON persons(robot_id);
"""

SCHEMA_V6_SQL = """
-- Migration v6: Consent Audit History Table for Privacy Compliance
CREATE TABLE IF NOT EXISTS consent_audit_log (
    audit_id TEXT PRIMARY KEY,
    person_id TEXT NOT NULL,
    tenant_id TEXT,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    changed_by_uid TEXT NOT NULL,
    changed_by_name TEXT,
    notes TEXT,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (person_id) REFERENCES persons(person_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_consent_audit_person ON consent_audit_log(person_id);
CREATE INDEX IF NOT EXISTS idx_consent_audit_tenant ON consent_audit_log(tenant_id);
"""

SCHEMA_V7_SQL = """
-- Migration v7: Institution-Based Knowledge Modes & Knowledge Items
CREATE TABLE IF NOT EXISTS knowledge_modes (
    mode_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    short_name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    logo_url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_items (
    item_id TEXT PRIMARY KEY,
    mode_id TEXT,
    question_en TEXT NOT NULL DEFAULT '',
    answer_en TEXT NOT NULL DEFAULT '',
    question_bn TEXT NOT NULL DEFAULT '',
    answer_bn TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'general',
    tenant_id TEXT,
    robot_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (mode_id) REFERENCES knowledge_modes(mode_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_knowledge_items_mode_id ON knowledge_items(mode_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_modes_category ON knowledge_modes(category);
CREATE INDEX IF NOT EXISTS idx_knowledge_modes_status ON knowledge_modes(status);
"""

SCHEMA_MIGRATIONS: dict[int, tuple[str, str]] = {
    1: (SCHEMA_V1_SQL, "Initial schema: persons, face_embeddings, and indices with cascade delete"),
    2: (SCHEMA_V2_SQL, "Schema v2: interaction_sessions table and performance indices"),
    3: (
        SCHEMA_V3_SQL,
        "Schema v3: hospital profile and AI context fields for authorized person registration",
    ),
    4: (
        SCHEMA_V4_SQL,
        "Schema v4: system_settings table for persistent institution and system configuration",
    ),
    5: (
        SCHEMA_V5_SQL,
        "Schema v5: multi-tenant architecture with tenant_id and robot_id scoping on persons",
    ),
    6: (
        SCHEMA_V6_SQL,
        "Schema v6: consent audit log table for granular privacy and audit trail tracking",
    ),
    7: (
        SCHEMA_V7_SQL,
        "Schema v7: institution-based knowledge modes and persistent knowledge items",
    ),
}
