"""
core/db.py
===============================================================================
Single, thread-safe database manager for Autonerve v2.

Why this exists (v1 problem it fixes)
-------------------------------------
v1 scattered state across:
  - a module-global mutable `TASKS` list (read/written across async requests
    and a daemon thread with NO lock -> real race conditions)
  - in-memory `RUNS` / `DRAFTS` dicts (LOST on every restart)
  - several single-column SQLite tables holding JSON blobs (no indexes, no
    relational integrity)

This module replaces all of that with ONE manager:
  - one connection guarded by a re-entrant lock (serialized writes, safe for
    the FastAPI event loop + the agent daemon thread)
  - WAL mode + busy_timeout for durability and concurrent readers
  - explicit, typed schema with real indexes and foreign keys
  - idempotent migrations (safe to run on every boot)

It is additive: v1's tables are left intact during the transition. `store.py`
reads/writes the NEW tables; `migration.py` copies v1 rows into them once.
===============================================================================
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional


# ===========================================================================
# Schema — the full v2 type graph.
# Defined as a list of (version_range, statements) so migrations are explicit.
# ===========================================================================
_SCHEMA = """
-- Tasks: explicit hot columns + flexible meta.
CREATE TABLE IF NOT EXISTS tasks (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'todo',
    priority    TEXT NOT NULL DEFAULT 'medium',
    due_date    TEXT,
    project_id  TEXT,
    notes       TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    completed_at TEXT,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_tasks_status     ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_due        ON tasks(due_date);
CREATE INDEX IF NOT EXISTS idx_tasks_project    ON tasks(project_id);

-- Projects: goals / milestones / long-horizon tracking.
CREATE TABLE IF NOT EXISTS projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    goal        TEXT DEFAULT '',
    status      TEXT DEFAULT 'active',
    created_at  TEXT NOT NULL,
    updated_at  TEXT,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status);

-- Notes: absorbs v1 'ideas' + freeform capture the assistant can act on.
CREATE TABLE IF NOT EXISTS notes (
    id          TEXT PRIMARY KEY,
    body        TEXT NOT NULL,
    kind        TEXT DEFAULT 'idea',
    tags        TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_notes_kind ON notes(kind);

-- Drafts: generated content pending review/publish (Phase 2 folds into
-- delegations; kept typed now so nothing is lost).
CREATE TABLE IF NOT EXISTS drafts (
    id          TEXT PRIMARY KEY,
    topic       TEXT DEFAULT '',
    draft_text  TEXT DEFAULT '',
    status      TEXT DEFAULT 'drafting',
    channel     TEXT DEFAULT 'linkedin',
    created_at  TEXT NOT NULL,
    updated_at  TEXT,
    error       TEXT,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status);

-- Delegations: the unified tracker for work handed to the assistant.
-- Replaces v1 in-memory RUNS + per-run JSON files.
CREATE TABLE IF NOT EXISTS delegations (
    id            TEXT PRIMARY KEY,
    goal          TEXT NOT NULL,
    type          TEXT DEFAULT 'general',
    status        TEXT DEFAULT 'pending',
    final_answer  TEXT DEFAULT '',
    error         TEXT DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT,
    meta          TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_delegations_status ON delegations(status);
CREATE INDEX IF NOT EXISTS idx_delegations_type   ON delegations(type);

-- Per-step transcript of a delegation (the ReAct loop's history).
CREATE TABLE IF NOT EXISTS delegation_steps (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    delegation_id TEXT NOT NULL,
    n             INTEGER NOT NULL,
    thought       TEXT DEFAULT '',
    tool          TEXT DEFAULT '',
    args          TEXT DEFAULT '{}',
    observation   TEXT DEFAULT '',
    ok            INTEGER DEFAULT 1,
    ts            TEXT NOT NULL,
    FOREIGN KEY (delegation_id) REFERENCES delegations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_steps_delegation ON delegation_steps(delegation_id);

-- Approvals: the typed trust gate. Replaces v1's free-form HITL questions.
CREATE TABLE IF NOT EXISTS approvals (
    id              TEXT PRIMARY KEY,
    delegation_id   TEXT,
    action          TEXT DEFAULT '',
    category        TEXT DEFAULT 'general',
    decision_policy TEXT DEFAULT 'ask',
    status          TEXT DEFAULT 'pending',
    question        TEXT DEFAULT '',
    context         TEXT DEFAULT '',
    answer          TEXT,
    created_at      TEXT NOT NULL,
    decided_at      TEXT,
    meta            TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals(status);

-- Browser command history (migrated from v1 browser_recents).
CREATE TABLE IF NOT EXISTS browser_recents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    command     TEXT NOT NULL,
    action      TEXT DEFAULT 'open',
    url         TEXT DEFAULT '',
    ok          INTEGER DEFAULT 1,
    ts          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_recents_ts ON browser_recents(id);

-- Audit log: append-only record of every autonomous action.
CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    actor   TEXT DEFAULT 'agent',
    action  TEXT DEFAULT '',
    target  TEXT DEFAULT '',
    outcome TEXT DEFAULT 'ok',
    detail  TEXT DEFAULT '',
    meta    TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);

-- Memory: discrete facts about the user (seed of the Phase-1 rewrite).
CREATE TABLE IF NOT EXISTS memory_facts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fact        TEXT NOT NULL,
    category    TEXT DEFAULT 'general',
    source      TEXT DEFAULT 'manual',
    confidence  REAL DEFAULT 1.0,
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_facts_category ON memory_facts(category);

-- Memory entities: people/projects/orgs with relationships.
CREATE TABLE IF NOT EXISTS memory_entities (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT DEFAULT 'person',
    relations   TEXT DEFAULT '[]',
    attributes  TEXT DEFAULT '{}',
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_entities_kind ON memory_entities(kind);

-- Episodic memory: timestamped things that happened (what the assistant did or
-- observed). The learning loop writes here; the engine ranks by recency+match.
CREATE TABLE IF NOT EXISTS memory_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    kind        TEXT DEFAULT 'observation',   -- observation | action | message | task | insight
    summary     TEXT NOT NULL,
    entities    TEXT DEFAULT '[]',            -- JSON list of related entity ids/names
    source      TEXT DEFAULT 'agent',         -- agent | user | system
    importance  REAL DEFAULT 0.5,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_mevents_ts   ON memory_events(ts);
CREATE INDEX IF NOT EXISTS idx_mevents_kind ON memory_events(kind);

-- Calendar events: the unified schedule (local entries now; ICS/Google ingest
-- later). Powers the Plan surface alongside tasks.
CREATE TABLE IF NOT EXISTS calendar_events (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    start       TEXT NOT NULL,                -- ISO datetime or date
    end         TEXT,
    source      TEXT DEFAULT 'local',
    location    TEXT DEFAULT '',
    attendees   TEXT DEFAULT '[]',            -- JSON list
    notes       TEXT DEFAULT '',
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_cal_start ON calendar_events(start);

-- Notifications: things the Proactive Engine surfaces without being asked
-- (deadline reminders, follow-ups, briefings, nudges, risk flags).
CREATE TABLE IF NOT EXISTS notifications (
    id          TEXT PRIMARY KEY,
    ts          TEXT NOT NULL,
    kind        TEXT DEFAULT 'reminder',      -- reminder | briefing | followup | nudge | risk
    title       TEXT NOT NULL,
    body        TEXT DEFAULT '',
    ref_type    TEXT DEFAULT '',              -- task | approval | delegation | event | ''
    ref_id      TEXT DEFAULT '',
    dedup_key   TEXT DEFAULT '',              -- prevents re-surfacing the same thing
    status      TEXT DEFAULT 'new',           -- new | seen | dismissed
    priority    TEXT DEFAULT 'medium',
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_notif_status ON notifications(status);
CREATE INDEX IF NOT EXISTS idx_notif_dedup  ON notifications(dedup_key);

-- Automations: saved trigger -> action recipes (the patterns library).
CREATE TABLE IF NOT EXISTS automations (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    trigger     TEXT NOT NULL,                -- daily | overdue_tasks | pending_approvals | manual
    action      TEXT NOT NULL,                -- create_delegation | add_task | notify
    params      TEXT DEFAULT '{}',            -- JSON action params (e.g. {"goal": "..."} )
    enabled     INTEGER DEFAULT 1,
    last_run    TEXT,
    created_at  TEXT NOT NULL,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_autom_enabled ON automations(enabled);

-- Integrations: connected third-party services.
CREATE TABLE IF NOT EXISTS integrations (
    id              TEXT PRIMARY KEY,
    provider        TEXT NOT NULL,
    connection_name TEXT DEFAULT '',
    status          TEXT DEFAULT 'disconnected',
    auth_type       TEXT DEFAULT 'oauth2',
    encrypted_token TEXT DEFAULT '',
    refresh_token   TEXT DEFAULT '',
    expires_at      TEXT,
    scopes          TEXT DEFAULT '',
    error           TEXT DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT,
    meta            TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_integrations_provider ON integrations(provider);
CREATE INDEX IF NOT EXISTS idx_integrations_status   ON integrations(status);

-- Settings: typed key/value store for anything config-ish that should persist.
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Migration bookkeeping.
CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- ===========================================================================
-- v3 Memory System: replaces memory_facts, memory_entities, memory_events
-- with a unified knowledge graph
-- ===========================================================================

-- Core memory items (every fact/knowledge the AI stores)
CREATE TABLE IF NOT EXISTS memory_items_v3 (
    id          TEXT PRIMARY KEY,
    content     TEXT NOT NULL,
    short_summary TEXT DEFAULT '',
    category    TEXT DEFAULT 'general',       -- personal | goal | project | contact | preference | habit | deadline | meeting | document | knowledge | custom
    subcategory TEXT DEFAULT '',
    tags        TEXT DEFAULT '[]',            -- JSON array of strings
    importance  INTEGER DEFAULT 2,            -- 0-5, user-set
    confidence  REAL DEFAULT 1.0,             -- 0.0-1.0, AI-estimated
    is_pinned   INTEGER DEFAULT 0,
    is_archived INTEGER DEFAULT 0,
    source      TEXT DEFAULT 'manual',        -- chat | explicit | import | suggestion | system | api
    origin_conversation_id TEXT DEFAULT '',
    origin_message_index  INTEGER DEFAULT -1,
    confirmed_by_user     INTEGER DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT DEFAULT '',
    last_accessed_at TEXT DEFAULT '',
    access_count INTEGER DEFAULT 0,
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_mi3_category ON memory_items_v3(category);
CREATE INDEX IF NOT EXISTS idx_mi3_pinned   ON memory_items_v3(is_pinned);
CREATE INDEX IF NOT EXISTS idx_mi3_created  ON memory_items_v3(created_at);
CREATE INDEX IF NOT EXISTS idx_mi3_accessed ON memory_items_v3(last_accessed_at);

-- Entity nodes (people, projects, organizations)
CREATE TABLE IF NOT EXISTS memory_entity_nodes (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT DEFAULT 'person',        -- person | project | org | tool | event
    attributes  TEXT DEFAULT '{}',            -- typed fields per kind (JSON)
    created_at  TEXT NOT NULL,
    updated_at  TEXT DEFAULT '',
    meta        TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_men_kind ON memory_entity_nodes(kind);

-- Entity edges (relationships between nodes)
CREATE TABLE IF NOT EXISTS memory_entity_edges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id    TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    target_id    TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    relation_type TEXT NOT NULL,              -- works_on | manages | reports_to | belongs_to | has_deadline | ...
    weight       REAL DEFAULT 1.0,
    note         TEXT DEFAULT '',
    valid_from   TEXT DEFAULT '',
    valid_until  TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}',
    UNIQUE(source_id, target_id, relation_type)
);
CREATE INDEX IF NOT EXISTS idx_mee_source ON memory_entity_edges(source_id);
CREATE INDEX IF NOT EXISTS idx_mee_target ON memory_entity_edges(target_id);

-- Links between memory items and entity nodes
CREATE TABLE IF NOT EXISTS memory_item_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id     TEXT NOT NULL REFERENCES memory_items_v3(id),
    entity_id   TEXT NOT NULL REFERENCES memory_entity_nodes(id),
    relation    TEXT DEFAULT 'related',       -- describes | belongs_to | references | ...
    meta        TEXT DEFAULT '{}',
    UNIQUE(item_id, entity_id, relation)
);
CREATE INDEX IF NOT EXISTS idx_mil_item   ON memory_item_links(item_id);
CREATE INDEX IF NOT EXISTS idx_mil_entity ON memory_item_links(entity_id);

-- AI-generated suggestions pending user review
CREATE TABLE IF NOT EXISTS memory_suggestions (
    id           TEXT PRIMARY KEY,
    content      TEXT NOT NULL,
    short_summary TEXT DEFAULT '',
    category     TEXT DEFAULT 'general',
    reason       TEXT DEFAULT '',
    source_type  TEXT DEFAULT 'observation',  -- observation | pattern | conflict | dedup | reorg
    source_detail TEXT DEFAULT '{}',          -- JSON extraction context
    confidence   REAL DEFAULT 0.0,
    status       TEXT DEFAULT 'pending',       -- pending | accepted | rejected | merged
    origin_conversation_id TEXT DEFAULT '',
    origin_message_index  INTEGER DEFAULT -1,
    related_item_ids TEXT DEFAULT '[]',       -- JSON array
    created_at   TEXT NOT NULL,
    reviewed_at  TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_ms_status  ON memory_suggestions(status);
CREATE INDEX IF NOT EXISTS idx_ms_created ON memory_suggestions(created_at);

-- Conflicting memories detected by AI
CREATE TABLE IF NOT EXISTS memory_conflicts (
    id           TEXT PRIMARY KEY,
    item_a_id    TEXT NOT NULL REFERENCES memory_items_v3(id),
    item_b_id    TEXT NOT NULL REFERENCES memory_items_v3(id),
    description  TEXT DEFAULT '',
    resolution   TEXT DEFAULT 'unresolved',   -- unresolved | resolved_a | resolved_b | merged | neither
    created_at   TEXT NOT NULL,
    resolved_at  TEXT DEFAULT '',
    meta         TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_mc_resolution ON memory_conflicts(resolution);

-- Cross-references from memory items to tasks/projects/calendar events
CREATE TABLE IF NOT EXISTS memory_linked_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id   TEXT NOT NULL REFERENCES memory_items_v3(id),
    ref_type    TEXT NOT NULL,                 -- task | project | calendar_event | note
    ref_id      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE(memory_id, ref_type, ref_id)
);
CREATE INDEX IF NOT EXISTS idx_mli_memory ON memory_linked_items(memory_id);
CREATE INDEX IF NOT EXISTS idx_mli_ref    ON memory_linked_items(ref_type, ref_id);

-- Jarvis: Voice preferences (per-user voice settings)
CREATE TABLE IF NOT EXISTS voice_preferences (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT NOT NULL DEFAULT 'default',
    model         TEXT NOT NULL DEFAULT 'bulbul:v1',
    speed         REAL NOT NULL DEFAULT 1.0,
    style         TEXT NOT NULL DEFAULT 'conversational',
    tone          TEXT NOT NULL DEFAULT 'professional',
    pitch         INTEGER NOT NULL DEFAULT 0,
    response_length TEXT NOT NULL DEFAULT 'balanced',
    auto_confirm  INTEGER NOT NULL DEFAULT 0,
    interrupt_enabled INTEGER NOT NULL DEFAULT 0,
    wake_phrase_enabled INTEGER NOT NULL DEFAULT 0,
    wake_phrase   TEXT DEFAULT '',
    voice_input_mode TEXT NOT NULL DEFAULT 'push_to_talk',
    voice_output_enabled INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_vp_user ON voice_preferences(user_id);

-- Jarvis: Tool permissions (fine-grained access control)
CREATE TABLE IF NOT EXISTS tool_permissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tool_name       TEXT NOT NULL UNIQUE,
    allowed         INTEGER NOT NULL DEFAULT 1,
    require_approval INTEGER NOT NULL DEFAULT 1,
    category        TEXT DEFAULT 'custom',
    created_at      TEXT NOT NULL,
    updated_at      TEXT DEFAULT ''
);

-- Jarvis: Conversation history
CREATE TABLE IF NOT EXISTS jarvis_conversations (
    id            TEXT PRIMARY KEY,
    title         TEXT DEFAULT 'New conversation',
    messages_json TEXT DEFAULT '[]',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jc_updated ON jarvis_conversations(updated_at);
"""


class DB:
    """Thread-safe SQLite manager.

    Holds a single connection protected by a re-entrant lock. All public
    methods acquire the lock, so the FastAPI event loop and the agent daemon
    thread can share it without `database is locked` errors or lost updates.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # check_same_thread=False because we share across loop + daemon thread;
        # the RLock serializes access so this is safe.
        self._conn = sqlite3.connect(
            str(self.path),
            timeout=15.0,
            check_same_thread=False,
            isolation_level="IMMEDIATE",
        )
        self._conn.row_factory = sqlite3.Row
        self._configure()
        self.migrate()

    # -- setup -----------------------------------------------------------
    def _configure(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA foreign_keys=ON")

    # -- legacy table retirement ----------------------------------------
    # v1 and v2 share table NAMES (tasks, drafts, ideas, browser_recents) but
    # have DIFFERENT columns: v1 stored a single `data` JSON blob, v2 uses
    # typed hot columns. `CREATE TABLE IF NOT EXISTS` will NOT alter an existing
    # table, and `CREATE INDEX ... ON tasks(status)` would fail because the v1
    # tasks table has no `status` column. So before the v2 schema applies, we
    # rename any v1-shaped table to `_legacy_<name>` (preserving every row).
    # migration.py then copies rows out of `_legacy_*` into the typed tables.
    #
    # Signature = a column that exists in v2 but never in v1. If the table
    # exists but lacks it, the table is the old blob shape -> retire it.
    _LEGACY_SIGNATURES = {
        "tasks": "title",
        "drafts": "draft_text",
        "ideas": "body",
        "browser_recents": "command",
    }

    def _retire_legacy_tables(self) -> None:
        """Rename v1 blob tables that collide with v2 typed tables.

        Idempotent: on a fresh install there is nothing to rename; after the
        first run the typed tables exist with their signature columns, so the
        check no longer matches and we skip.
        """
        for name, sig_col in self._LEGACY_SIGNATURES.items():
            row = self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                (name,),
            ).fetchone()
            if not row:
                continue
            cols = {r[1] for r in self._conn.execute(f"PRAGMA table_info('{name}')")}
            if sig_col in cols:
                continue  # already the v2 typed shape
            legacy = f"_legacy_{name}"
            self._conn.execute(f"DROP TABLE IF EXISTS '{legacy}'")
            self._conn.execute(f"ALTER TABLE '{name}' RENAME TO '{legacy}'")
        self._conn.commit()

    # -- migrations ------------------------------------------------------
    def migrate(self) -> None:
        """Idempotent schema bootstrap. Safe to call on every boot."""
        with self._lock:
            self._retire_legacy_tables()
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM schema_meta WHERE key=?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO schema_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._conn.commit()

    # -- execution helpers ----------------------------------------------
    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        """Run a statement and commit. Caller-provided SQL keeps the store
        layer flexible while the lock keeps it safe."""
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def executemany(self, sql: str, params_seq: Any) -> None:
        with self._lock:
            self._conn.executemany(sql, params_seq)
            self._conn.commit()

    def query(self, sql: str, params: Any = ()) -> list[sqlite3.Row]:
        """Read-only convenience that returns all matching rows."""
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: Any = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


# ===========================================================================
# Module-level singleton accessor.
# main.py constructs the DB once at import time and shares the instance with
# every store/repository. Keeping construction in the app keeps `core/` free
# of any hardcoded path assumptions.
# ===========================================================================
_db_instance: Optional[DB] = None


def init_db(path: str | Path) -> DB:
    """Create (or return) the process-wide DB manager."""
    global _db_instance
    if _db_instance is None:
        _db_instance = DB(path)
    return _db_instance


def get_db() -> DB:
    """Return the manager previously created by init_db()."""
    if _db_instance is None:
        raise RuntimeError("DB not initialized. Call init_db(path) first.")
    return _db_instance
