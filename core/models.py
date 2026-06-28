"""
core/models.py
===============================================================================
Typed domain models for Autonerve v2.

These replace the ad-hoc JSON blobs that v1 stored in single-column SQLite
tables. Every entity has:
  - explicit, indexed hot columns (status, dates, foreign keys)
  - a flexible `meta` JSON column for fields that don't deserve a column yet
  - a `to_dict()` / `from_row()` round-trip so the repository layer stays typed
    end to end.

Models are plain dataclasses (no pydantic here) so `core/` has zero hard
dependencies beyond the stdlib. Pydantic stays at the FastAPI boundary.

Python 3.10+ (uses `from __future__ import annotations` for modern hint syntax).
===============================================================================
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Optional


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_meta(raw: Any) -> dict[str, Any]:
    """Coerce a SQLite JSON/text column into a dict, never raising."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    try:
        out = json.loads(raw)
        return out if isinstance(out, dict) else {}
    except Exception:
        return {}


def _dump_meta(meta: Optional[dict[str, Any]]) -> str:
    if not meta:
        return "{}"
    return json.dumps(meta, ensure_ascii=False, default=str)


# ===========================================================================
# Enums (as plain str constants — keep them trivially JSON-serializable)
# ===========================================================================
class TaskStatus:
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"

    ALL = (TODO, IN_PROGRESS, DONE)


class Priority:
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    ALL = (HIGH, MEDIUM, LOW)
    # Numeric weight for urgency scoring (higher = more urgent).
    WEIGHT = {HIGH: 3, MEDIUM: 2, LOW: 1}


class DelegationStatus:
    PENDING = "pending"
    RUNNING = "running"
    NEEDS_APPROVAL = "needs_approval"
    DONE = "done"
    FAILED = "failed"
    ABORTED = "aborted"

    ALL = (PENDING, RUNNING, NEEDS_APPROVAL, DONE, FAILED, ABORTED)
    ACTIVE = (PENDING, RUNNING, NEEDS_APPROVAL)


class DelegationType:
    """The kind of delegated work. Absorbs v1's job_apply / social / general."""
    RESEARCH = "research"
    DRAFT = "draft"
    PUBLISH = "publish"
    APPLY = "apply"          # job applications
    MESSAGE = "message"      # send a message on your behalf
    AUTOMATE = "automate"    # general automation / multi-step task
    GENERAL = "general"


class ApprovalStatus:
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"

    ALL = (PENDING, APPROVED, REJECTED, EXPIRED)


class ApprovalDecision:
    """How strict the trust gate is for an action."""
    AUTO = "auto"            # allowed without asking (read-only / safe)
    NOTIFY = "notify"        # do it, but tell me after
    ASK = "ask"              # pause and wait for my decision
    FORBID = "forbid"        # never, regardless of anything


# ===========================================================================
# Entities
# ===========================================================================
@dataclass
class Task:
    id: str
    title: str
    status: str = TaskStatus.TODO
    priority: str = Priority.MEDIUM
    due_date: Optional[str] = None
    project_id: Optional[str] = None
    notes: str = ""
    created_at: str = field(default_factory=_now_iso)
    completed_at: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Task":
        return cls(
            id=row["id"],
            title=row["title"],
            status=row["status"],
            priority=row["priority"],
            due_date=row["due_date"],
            project_id=row["project_id"],
            notes=row["notes"] or "",
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Note:
    """Freeform capture. Absorbs v1 'ideas' — a parking lot the assistant
    can later surface, act on, or promote into a task/project."""
    id: str
    body: str
    kind: str = "idea"        # idea | note | reminder | snippet
    tags: str = ""            # comma-separated for cheap LIKE queries
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Note":
        return cls(
            id=row["id"],
            body=row["body"],
            kind=row["kind"],
            tags=row["tags"] or "",
            created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Draft:
    """A piece of generated content pending review/publish.
    (Merges into Delegation in Phase 2; kept typed now so no data is lost.)"""
    id: str
    topic: str = ""
    draft_text: str = ""
    status: str = "drafting"
    channel: str = "linkedin"
    created_at: str = field(default_factory=_now_iso)
    updated_at: Optional[str] = None
    error: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Draft":
        return cls(
            id=row["id"],
            topic=row["topic"] or "",
            draft_text=row["draft_text"] or "",
            status=row["status"],
            channel=row["channel"] or "linkedin",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            error=row["error"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DelegationStep:
    """One ReAct step inside a delegation's transcript."""
    id: Optional[int] = None
    delegation_id: str = ""
    n: int = 0
    thought: str = ""
    tool: str = ""
    args: str = "{}"          # JSON
    observation: str = ""
    ok: bool = True
    ts: str = field(default_factory=_now_iso)

    @classmethod
    def from_row(cls, row: Any) -> "DelegationStep":
        return cls(
            id=row["id"],
            delegation_id=row["delegation_id"],
            n=row["n"],
            thought=row["thought"] or "",
            tool=row["tool"] or "",
            args=row["args"] or "{}",
            observation=row["observation"] or "",
            ok=bool(row["ok"]),
            ts=row["ts"],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Delegation:
    """A unit of work handed to the assistant. The unified tracker that
    replaces v1's in-memory RUNS + per-run JSON files + the drafts split."""
    id: str
    goal: str
    type: str = DelegationType.GENERAL
    status: str = DelegationStatus.PENDING
    final_answer: str = ""
    error: str = ""
    created_at: str = field(default_factory=_now_iso)
    updated_at: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)
    steps: list[DelegationStep] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: Any) -> "Delegation":
        return cls(
            id=row["id"],
            goal=row["goal"],
            type=row["type"],
            status=row["status"],
            final_answer=row["final_answer"] or "",
            error=row["error"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self, *, with_steps: bool = False) -> dict[str, Any]:
        d = asdict(self) if with_steps else {
            "id": self.id, "goal": self.goal, "type": self.type,
            "status": self.status, "final_answer": self.final_answer,
            "error": self.error, "created_at": self.created_at,
            "updated_at": self.updated_at, "meta": self.meta,
        }
        if with_steps:
            d["steps"] = [s.to_dict() for s in self.steps]
        return d


@dataclass
class Approval:
    """A trust gate the assistant must clear before acting.
    Replaces v1's free-form HITL 'questions' with a typed, auditable record."""
    id: str
    delegation_id: Optional[str] = None
    action: str = ""          # human description, e.g. "Publish post to LinkedIn"
    category: str = "general" # publish | message | spend | shell | captcha | ...
    decision_policy: str = ApprovalDecision.ASK
    status: str = ApprovalStatus.PENDING
    question: str = ""        # what the assistant needs to know
    context: str = ""
    answer: Optional[str] = None
    created_at: str = field(default_factory=_now_iso)
    decided_at: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Approval":
        return cls(
            id=row["id"],
            delegation_id=row["delegation_id"],
            action=row["action"] or "",
            category=row["category"] or "general",
            decision_policy=row["decision_policy"] or ApprovalDecision.ASK,
            status=row["status"],
            question=row["question"] or "",
            context=row["context"] or "",
            answer=row["answer"],
            created_at=row["created_at"],
            decided_at=row["decided_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BrowserRecent:
    command: str
    action: str = "open"
    url: str = ""
    ok: bool = True
    ts: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditEntry:
    """Immutable record of every autonomous action, for trust + review."""
    id: Optional[int] = None
    ts: str = field(default_factory=_now_iso)
    actor: str = "agent"      # agent | user | system
    action: str = ""          # e.g. "tool.shell", "browser.publish", "task.add"
    target: str = ""          # entity id / url / command
    outcome: str = "ok"       # ok | denied | error
    detail: str = ""          # short human note
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "AuditEntry":
        return cls(
            id=row["id"],
            ts=row["ts"],
            actor=row["actor"],
            action=row["action"],
            target=row["target"] or "",
            outcome=row["outcome"],
            detail=row["detail"] or "",
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryFact:
    """A discrete thing the assistant knows about you. Seed of the rewritten
    memory (full semantic/episodic layer lands in Phase 1)."""
    id: Optional[int] = None
    fact: str = ""
    category: str = "general" # profile | preference | skill | relationship | goal | ...
    source: str = "manual"    # manual | onboarding | conversation | observation
    confidence: float = 1.0
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "MemoryFact":
        return cls(
            id=row["id"],
            fact=row["fact"],
            category=row["category"] or "general",
            source=row["source"] or "manual",
            confidence=float(row["confidence"]) if row["confidence"] is not None else 1.0,
            created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryEntity:
    """A person, project, or org the assistant tracks, with relationships.
    Lets the assistant reason: 'this message is from the person behind your
    NTIRE project and a deadline is near'."""
    id: str
    name: str
    kind: str = "person"      # person | project | org | tool
    relations: str = ""       # JSON: [{kind, target_id|name, note}]
    attributes: str = "{}"    # JSON: freeform structured facts
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "MemoryEntity":
        return cls(
            id=row["id"],
            name=row["name"],
            kind=row["kind"] or "person",
            relations=row["relations"] or "[]",
            attributes=row["attributes"] or "{}",
            created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)



@dataclass
class EpisodicEvent:
    """A timestamped thing that happened — the episodic layer of memory.
    The learning loop writes these (pages read, messages sent, tasks done) so
    the assistant can recall 'what happened' and not just 'what is true'."""
    id: Optional[int] = None
    ts: str = field(default_factory=_now_iso)
    kind: str = "observation"     # observation | action | message | task | insight
    summary: str = ""
    entities: str = "[]"          # JSON list of related entity ids/names
    source: str = "agent"         # agent | user | system
    importance: float = 0.5
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "EpisodicEvent":
        return cls(
            id=row["id"],
            ts=row["ts"],
            kind=row["kind"] or "observation",
            summary=row["summary"] or "",
            entities=row["entities"] or "[]",
            source=row["source"] or "agent",
            importance=float(row["importance"]) if row["importance"] is not None else 0.5,
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["entities"] = json.loads(self.entities) if self.entities else []
        except Exception:
            d["entities"] = []
        return d


@dataclass
class CalendarEvent:
    """A scheduled event on the unified Plan surface."""
    id: str
    title: str
    start: str                    # ISO datetime or date
    end: Optional[str] = None
    source: str = "local"
    location: str = ""
    attendees: str = "[]"         # JSON list
    notes: str = ""
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "CalendarEvent":
        return cls(
            id=row["id"],
            title=row["title"],
            start=row["start"],
            end=row["end"],
            source=row["source"] or "local",
            location=row["location"] or "",
            attendees=row["attendees"] or "[]",
            notes=row["notes"] or "",
            created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["attendees"] = json.loads(self.attendees) if self.attendees else []
        except Exception:
            d["attendees"] = []
        return d



@dataclass
class Notification:
    """Something the Proactive Engine surfaces to you without being asked."""
    id: str
    title: str
    kind: str = "reminder"        # reminder | briefing | followup | nudge | risk
    body: str = ""
    ref_type: str = ""            # task | approval | delegation | event | ''
    ref_id: str = ""
    dedup_key: str = ""
    status: str = "new"           # new | seen | dismissed
    priority: str = "medium"
    ts: str = field(default_factory=_now_iso)
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Notification":
        return cls(
            id=row["id"],
            title=row["title"],
            kind=row["kind"] or "reminder",
            body=row["body"] or "",
            ref_type=row["ref_type"] or "",
            ref_id=row["ref_id"] or "",
            dedup_key=row["dedup_key"] or "",
            status=row["status"] or "new",
            priority=row["priority"] or "medium",
            ts=row["ts"],
            created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)



@dataclass
class Automation:
    """A saved trigger -> action recipe (the automation patterns library)."""
    id: str
    name: str
    trigger: str = "manual"       # daily | overdue_tasks | pending_approvals | manual
    action: str = "notify"        # create_delegation | add_task | notify
    params: str = "{}"            # JSON
    enabled: bool = True
    last_run: Optional[str] = None
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Automation":
        return cls(
            id=row["id"], name=row["name"],
            trigger=row["trigger"] or "manual", action=row["action"] or "notify",
            params=row["params"] or "{}", enabled=bool(row["enabled"]),
            last_run=row["last_run"], created_at=row["created_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["params"] = json.loads(self.params) if self.params else {}
        except Exception:
            d["params"] = {}
        return d


# ===========================================================================
# v3 Memory System models (unified knowledge graph)
# ===========================================================================

@dataclass
class MemoryItem:
    """A single piece of knowledge the AI remembers about the user.
    Replaces and unifies MemoryFact, MemoryEntity, and EpisodicEvent."""
    id: str = ""
    content: str = ""
    short_summary: str = ""
    category: str = "general"     # personal | goal | project | contact | preference | habit | deadline | meeting | document | knowledge | custom
    subcategory: str = ""
    tags: str = "[]"              # JSON array of strings
    importance: int = 2           # 0-5, user-set
    confidence: float = 1.0       # 0.0-1.0, AI-estimated
    is_pinned: int = 0
    is_archived: int = 0
    source: str = "manual"        # chat | explicit | import | suggestion | system | api
    origin_conversation_id: str = ""
    origin_message_index: int = -1
    confirmed_by_user: int = 0
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = ""
    last_accessed_at: str = ""
    access_count: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "MemoryItem":
        return cls(
            id=row["id"],
            content=row["content"],
            short_summary=row["short_summary"] or "",
            category=row["category"] or "general",
            subcategory=row["subcategory"] or "",
            tags=row["tags"] or "[]",
            importance=int(row["importance"]) if row["importance"] is not None else 2,
            confidence=float(row["confidence"]) if row["confidence"] is not None else 1.0,
            is_pinned=int(row["is_pinned"]) if row["is_pinned"] is not None else 0,
            is_archived=int(row["is_archived"]) if row["is_archived"] is not None else 0,
            source=row["source"] or "manual",
            origin_conversation_id=row["origin_conversation_id"] or "",
            origin_message_index=int(row["origin_message_index"]) if row["origin_message_index"] is not None else -1,
            confirmed_by_user=int(row["confirmed_by_user"]) if row["confirmed_by_user"] is not None else 0,
            created_at=row["created_at"],
            updated_at=row["updated_at"] or "",
            last_accessed_at=row["last_accessed_at"] or "",
            access_count=int(row["access_count"]) if row["access_count"] is not None else 0,
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["tags"] = json.loads(self.tags) if self.tags else []
        except Exception:
            d["tags"] = []
        return d


@dataclass
class EntityNode:
    """A person, project, organization, tool, or event in the knowledge graph."""
    id: str = ""
    name: str = ""
    kind: str = "person"          # person | project | org | tool | event
    attributes: str = "{}"        # JSON: typed fields per kind
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "EntityNode":
        return cls(
            id=row["id"],
            name=row["name"],
            kind=row["kind"] or "person",
            attributes=row["attributes"] or "{}",
            created_at=row["created_at"],
            updated_at=row["updated_at"] or "",
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["attributes"] = json.loads(self.attributes) if self.attributes else {}
        except Exception:
            d["attributes"] = {}
        return d


@dataclass
class EntityEdge:
    """A directed relationship between two entity nodes."""
    id: Optional[int] = None
    source_id: str = ""
    target_id: str = ""
    relation_type: str = "related"   # works_on | manages | belongs_to | has_deadline | ...
    weight: float = 1.0
    note: str = ""
    valid_from: str = ""
    valid_until: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "EntityEdge":
        return cls(
            id=row["id"],
            source_id=row["source_id"],
            target_id=row["target_id"],
            relation_type=row["relation_type"] or "related",
            weight=float(row["weight"]) if row["weight"] is not None else 1.0,
            note=row["note"] or "",
            valid_from=row["valid_from"] or "",
            valid_until=row["valid_until"] or "",
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MemorySuggestion:
    """An AI-generated suggestion for a memory item, pending user review."""
    id: str = ""
    content: str = ""
    short_summary: str = ""
    category: str = "general"
    reason: str = ""
    source_type: str = "observation"   # observation | pattern | conflict | dedup | reorg
    source_detail: str = "{}"          # JSON
    confidence: float = 0.0
    status: str = "pending"            # pending | accepted | rejected | merged
    origin_conversation_id: str = ""
    origin_message_index: int = -1
    related_item_ids: str = "[]"       # JSON array
    created_at: str = field(default_factory=_now_iso)
    reviewed_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "MemorySuggestion":
        return cls(
            id=row["id"],
            content=row["content"],
            short_summary=row["short_summary"] or "",
            category=row["category"] or "general",
            reason=row["reason"] or "",
            source_type=row["source_type"] or "observation",
            source_detail=row["source_detail"] or "{}",
            confidence=float(row["confidence"]) if row["confidence"] is not None else 0.0,
            status=row["status"] or "pending",
            origin_conversation_id=row["origin_conversation_id"] or "",
            origin_message_index=int(row["origin_message_index"]) if row["origin_message_index"] is not None else -1,
            related_item_ids=row["related_item_ids"] or "[]",
            created_at=row["created_at"],
            reviewed_at=row["reviewed_at"] or "",
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        try:
            d["related_item_ids"] = json.loads(self.related_item_ids) if self.related_item_ids else []
        except Exception:
            d["related_item_ids"] = []
        return d


@dataclass
class MemoryConflict:
    """A detected contradiction between two memory items."""
    id: str = ""
    item_a_id: str = ""
    item_b_id: str = ""
    description: str = ""
    resolution: str = "unresolved"     # unresolved | resolved_a | resolved_b | merged | neither
    created_at: str = field(default_factory=_now_iso)
    resolved_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "MemoryConflict":
        return cls(
            id=row["id"],
            item_a_id=row["item_a_id"],
            item_b_id=row["item_b_id"],
            description=row["description"] or "",
            resolution=row["resolution"] or "unresolved",
            created_at=row["created_at"],
            resolved_at=row["resolved_at"] or "",
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MemoryLinkedItem:
    """Cross-reference from a memory item to a task/project/calendar event."""
    id: Optional[int] = None
    memory_id: str = ""
    ref_type: str = ""             # task | project | calendar_event | note
    ref_id: str = ""
    created_at: str = field(default_factory=_now_iso)

    @classmethod
    def from_row(cls, row: Any) -> "MemoryLinkedItem":
        return cls(
            id=row["id"],
            memory_id=row["memory_id"],
            ref_type=row["ref_type"],
            ref_id=row["ref_id"],
            created_at=row["created_at"],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ===========================================================================
# Existing models below (keep as-is)
# ===========================================================================

@dataclass
class Integration:
    """A connected third-party service (OAuth2 or API-key based)."""
    id: str
    provider: str                    # google_calendar | gmail | slack | github | ...
    connection_name: str = ""        # user-chosen label, e.g. "Work Gmail"
    status: str = "disconnected"     # disconnected | connecting | connected | error
    auth_type: str = "oauth2"        # oauth2 | api_key | none
    encrypted_token: str = ""        # Fernet-encrypted token blob (JSON)
    refresh_token: str = ""          # stored encrypted if refreshable
    expires_at: Optional[str] = None # ISO datetime when token expires
    scopes: str = ""                 # space-separated scopes
    error: str = ""                  # last error message
    created_at: str = field(default_factory=_now_iso)
    updated_at: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Any) -> "Integration":
        return cls(
            id=row["id"],
            provider=row["provider"],
            connection_name=row["connection_name"] or "",
            status=row["status"] or "disconnected",
            auth_type=row["auth_type"] or "oauth2",
            encrypted_token=row["encrypted_token"] or "",
            refresh_token=row["refresh_token"] or "",
            expires_at=row["expires_at"],
            scopes=row["scopes"] or "",
            error=row["error"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self, *, include_token: bool = False) -> dict[str, Any]:
        d = asdict(self)
        if not include_token:
            d.pop("encrypted_token", None)
            d.pop("refresh_token", None)
        return d


@dataclass
class Project:
    """A long-horizon goal with milestones (lives in the `projects` table)."""
    id: str
    name: str
    goal: str = ""
    status: str = "active"        # active | done | paused
    created_at: str = field(default_factory=_now_iso)
    updated_at: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)   # holds milestones[]

    @classmethod
    def from_row(cls, row: Any) -> "Project":
        return cls(
            id=row["id"], name=row["name"], goal=row["goal"] or "",
            status=row["status"] or "active",
            created_at=row["created_at"], updated_at=row["updated_at"],
            meta=_load_meta(row["meta"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
