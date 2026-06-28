"""
core/store.py
===============================================================================
Typed repository layer.

This is the single place that knows SQL. Everything above it (the API, the
orchestrator, the agent runtime) talks in domain models from `core.models`,
never raw rows. v1 spread this responsibility across ~10 free functions in
main.py that each hand-rolled JSON (de)serialization and shared the racy
global `TASKS` list. Here it is one module, one DB, one lock.

Every method takes the DB instance, so stores are stateless and trivially
testable against a temp file.
===============================================================================
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from . import models
from .db import DB


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uid(n: int = 8) -> str:
    return uuid.uuid4().hex[:n]


def _j(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ===========================================================================
# Tasks
# ===========================================================================
class TaskStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, include_done: bool = True) -> list[models.Task]:
        sql = "SELECT * FROM tasks"
        if not include_done:
            sql += " WHERE status != 'done'"
        sql += " ORDER BY created_at ASC"
        return [models.Task.from_row(r) for r in self.db.query(sql)]

    def active(self) -> list[models.Task]:
        return self.list(include_done=False)

    def get(self, task_id: str) -> Optional[models.Task]:
        row = self.db.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))
        return models.Task.from_row(row) if row else None

    def upsert(self, task: models.Task) -> models.Task:
        if not task.id:
            task.id = _uid()
        if not task.created_at:
            task.created_at = _now()
        self.db.execute(
            "INSERT INTO tasks (id, title, status, priority, due_date, project_id, "
            "notes, created_at, completed_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET title=excluded.title, status=excluded.status, "
            "priority=excluded.priority, due_date=excluded.due_date, "
            "project_id=excluded.project_id, notes=excluded.notes, "
            "completed_at=excluded.completed_at, meta=excluded.meta",
            (task.id, task.title, task.status, task.priority, task.due_date,
             task.project_id, task.notes, task.created_at, task.completed_at,
             _j(task.meta)),
        )
        return task

    def add(self, title: str, **fields: Any) -> models.Task:
        task = models.Task(id=_uid(), title=title, **fields)
        return self.upsert(task)

    def set_status(self, task_id: str, status: str) -> Optional[models.Task]:
        completed_at = _now() if status == models.TaskStatus.DONE else None
        self.db.execute(
            "UPDATE tasks SET status=?, completed_at=? WHERE id=?",
            (status, completed_at, task_id),
        )
        return self.get(task_id)

    def delete(self, task_id: str) -> bool:
        before = self.db.query_one("SELECT COUNT(*) c FROM tasks WHERE id=?", (task_id,))["c"]
        self.db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        return before > 0

    def summary(self) -> dict[str, Any]:
        """Dashboard stats. Replaces v1's _rollover + inline counting."""
        today = datetime.now(timezone.utc).date().isoformat()
        rows = self.db.query(
            "SELECT status, priority, due_date, completed_at FROM tasks"
        )
        active = [r for r in rows if r["status"] != "done"]
        done_today = [r for r in rows if (r["completed_at"] or "").startswith(today)]
        due_today = [r for r in active if r["due_date"] == today]
        in_progress = [r for r in active if r["status"] == "in_progress"]

        # streak: consecutive days (back from today) with >=1 completion
        days_with_done = {
            (r["completed_at"] or "")[:10]
            for r in rows if r["completed_at"]
        }
        streak = 0
        d = datetime.now(timezone.utc).date()
        while d.isoformat() in days_with_done:
            streak += 1
            from datetime import timedelta
            d = d - timedelta(days=1)

        return {
            "total_active": len(active),
            "due_today": len(due_today),
            "in_progress": len(in_progress),
            "completed_today": len(done_today),
            "streak": streak,
        }


# ===========================================================================
# Notes (absorbs v1 'ideas')
# ===========================================================================
class NoteStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self) -> list[models.Note]:
        return [models.Note.from_row(r)
                for r in self.db.query("SELECT * FROM notes ORDER BY created_at DESC")]

    def add(self, body: str, kind: str = "idea", tags: str = "") -> models.Note:
        note = models.Note(id=_uid(), body=body, kind=kind, tags=tags)
        self.db.execute(
            "INSERT INTO notes (id, body, kind, tags, created_at, meta) "
            "VALUES (?, ?, ?, ?, ?, '{}')",
            (note.id, note.body, note.kind, note.tags, note.created_at),
        )
        return note

    def delete(self, note_id: str) -> bool:
        before = self.db.query_one("SELECT COUNT(*) c FROM notes WHERE id=?", (note_id,))["c"]
        self.db.execute("DELETE FROM notes WHERE id=?", (note_id,))
        return before > 0


# ===========================================================================
# Drafts (kept typed; folds into delegations in Phase 2)
# ===========================================================================
class DraftStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self) -> list[models.Draft]:
        return [models.Draft.from_row(r)
                for r in self.db.query("SELECT * FROM drafts ORDER BY created_at DESC")]

    def get(self, draft_id: str) -> Optional[models.Draft]:
        row = self.db.query_one("SELECT * FROM drafts WHERE id=?", (draft_id,))
        return models.Draft.from_row(row) if row else None

    def upsert(self, draft: models.Draft) -> models.Draft:
        if not draft.id:
            draft.id = _uid()
        draft.updated_at = _now()
        self.db.execute(
            "INSERT INTO drafts (id, topic, draft_text, status, channel, created_at, "
            "updated_at, error, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET topic=excluded.topic, draft_text=excluded.draft_text, "
            "status=excluded.status, channel=excluded.channel, updated_at=excluded.updated_at, "
            "error=excluded.error, meta=excluded.meta",
            (draft.id, draft.topic, draft.draft_text, draft.status, draft.channel,
             draft.created_at, draft.updated_at, draft.error, _j(draft.meta)),
        )
        return draft

    def set_status(self, draft_id: str, status: str, error: Optional[str] = None) -> Optional[models.Draft]:
        self.db.execute(
            "UPDATE drafts SET status=?, error=?, updated_at=? WHERE id=?",
            (status, error, _now(), draft_id),
        )
        return self.get(draft_id)


# ===========================================================================
# Delegations + steps (the unified tracker; replaces v1 RUNS + JSON files)
# ===========================================================================
class DelegationStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, limit: int = 100) -> list[models.Delegation]:
        return [models.Delegation.from_row(r) for r in self.db.query(
            "SELECT * FROM delegations ORDER BY created_at DESC LIMIT ?", (limit,))]

    def get(self, delegation_id: str, *, with_steps: bool = False) -> Optional[models.Delegation]:
        row = self.db.query_one(
            "SELECT * FROM delegations WHERE id=?", (delegation_id,))
        if not row:
            return None
        d = models.Delegation.from_row(row)
        if with_steps:
            d.steps = [models.DelegationStep.from_row(r) for r in self.db.query(
                "SELECT * FROM delegation_steps WHERE delegation_id=? ORDER BY n", (delegation_id,))]
        return d

    def create(self, goal: str, type: str = models.DelegationType.GENERAL,
               status: str = models.DelegationStatus.PENDING, **meta) -> models.Delegation:
        d = models.Delegation(id=_uid(12), goal=goal, type=type, status=status, meta=meta or {})
        self.db.execute(
            "INSERT INTO delegations (id, goal, type, status, final_answer, error, "
            "created_at, updated_at, meta) VALUES (?, ?, ?, ?, '', '', ?, ?, ?)",
            (d.id, d.goal, d.type, d.status, d.created_at, d.created_at, _j(d.meta)),
        )
        return d

    def update(self, delegation_id: str, *,
               status: Optional[str] = None, final_answer: Optional[str] = None,
               error: Optional[str] = None, **meta) -> Optional[models.Delegation]:
        sets, params = [], []
        if status is not None:
            sets.append("status=?"); params.append(status)
        if final_answer is not None:
            sets.append("final_answer=?"); params.append(final_answer)
        if error is not None:
            sets.append("error=?"); params.append(error)
        sets.append("updated_at=?"); params.append(_now())
        if meta:
            sets.append("meta=?"); params.append(_j(meta))
        params.append(delegation_id)
        if sets:
            self.db.execute(
                f"UPDATE delegations SET {', '.join(sets)} WHERE id=?", params)
        return self.get(delegation_id)

    def add_step(self, delegation_id: str, *, n: int, thought: str, tool: str,
                 args: Any, observation: str, ok: bool) -> models.DelegationStep:
        step = models.DelegationStep(
            delegation_id=delegation_id, n=n, thought=thought, tool=tool,
            args=_j(args) if not isinstance(args, str) else args,
            observation=observation, ok=ok,
        )
        self.db.execute(
            "INSERT INTO delegation_steps (delegation_id, n, thought, tool, args, "
            "observation, ok, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (step.delegation_id, step.n, step.thought, step.tool, step.args,
             step.observation, int(step.ok), step.ts),
        )
        self.db.execute(
            "UPDATE delegations SET updated_at=? WHERE id=?", (_now(), delegation_id))
        return step


# ===========================================================================
# Approvals (the typed trust gate; replaces v1 HITL questions)
# ===========================================================================
class ApprovalStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, status: Optional[str] = None) -> list[models.Approval]:
        if status:
            rows = self.db.query(
                "SELECT * FROM approvals WHERE status=? ORDER BY created_at DESC", (status,))
        else:
            rows = self.db.query("SELECT * FROM approvals ORDER BY created_at DESC")
        return [models.Approval.from_row(r) for r in rows]

    def pending(self) -> list[models.Approval]:
        return self.list(status=models.ApprovalStatus.PENDING)

    def get(self, approval_id: str) -> Optional[models.Approval]:
        row = self.db.query_one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        return models.Approval.from_row(row) if row else None

    def create(self, *, action: str, question: str, category: str = "general",
               context: str = "", decision_policy: str = models.ApprovalDecision.ASK,
               delegation_id: Optional[str] = None, **meta) -> models.Approval:
        a = models.Approval(
            id=_uid(), delegation_id=delegation_id, action=action, category=category,
            decision_policy=decision_policy, status=models.ApprovalStatus.PENDING,
            question=question, context=context, meta=meta or {},
        )
        self.db.execute(
            "INSERT INTO approvals (id, delegation_id, action, category, decision_policy, "
            "status, question, context, answer, created_at, decided_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?)",
            (a.id, a.delegation_id, a.action, a.category, a.decision_policy,
             a.status, a.question, a.context, a.created_at, _j(a.meta)),
        )
        return a

    def resolve(self, approval_id: str, answer: str,
                decision: str = models.ApprovalStatus.APPROVED) -> Optional[models.Approval]:
        self.db.execute(
            "UPDATE approvals SET status=?, answer=?, decided_at=? WHERE id=?",
            (decision, answer, _now(), approval_id),
        )
        return self.get(approval_id)


# ===========================================================================
# Browser recents
# ===========================================================================
class BrowserRecentStore:
    LIMIT = 20

    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self) -> list[models.BrowserRecent]:
        rows = self.db.query(
            "SELECT * FROM browser_recents ORDER BY id DESC LIMIT ?", (self.LIMIT * 3,))
        seen: set[str] = set()
        out: list[models.BrowserRecent] = []
        for r in rows:
            key = (r["command"] or "").strip().lower()
            if key and key in seen:
                continue
            seen.add(key)
            out.append(models.BrowserRecent(
                command=r["command"], action=r["action"], url=r["url"] or "",
                ok=bool(r["ok"]), ts=r["ts"],
            ))
            if len(out) >= self.LIMIT:
                break
        return out

    def add(self, command: str, action: str, url: str, ok: bool = True) -> None:
        self.db.execute(
            "INSERT INTO browser_recents (command, action, url, ok, ts) VALUES (?, ?, ?, ?, ?)",
            (command, action, url, int(ok), _now()),
        )
        # trim so it can't grow unbounded
        self.db.execute(
            "DELETE FROM browser_recents WHERE id NOT IN "
            "(SELECT id FROM browser_recents ORDER BY id DESC LIMIT ?)",
            (self.LIMIT * 3,),
        )

    def clear(self) -> None:
        self.db.execute("DELETE FROM browser_recents")


# ===========================================================================
# Settings (typed key/value; e.g. the 15-day plan, tone samples, onboarding)
# ===========================================================================
class SettingsStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def get_json(self, key: str, default: Any = None) -> Any:
        row = self.db.query_one("SELECT value FROM settings WHERE key=?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    def set_json(self, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False, default=str)),
        )

    # -- tone samples (migrated from v1) ---------------------------------
    def get_tone_samples(self) -> list[str]:
        return self.get_json("tone_samples", []) or []

    def add_tone_samples(self, samples: list[str]) -> tuple[int, int]:
        existing = self.get_tone_samples()
        added = 0
        for s in samples:
            s = (s or "").strip()
            if s and s not in existing:
                existing.append(s)
                added += 1
        self.set_json("tone_samples", existing)
        return added, len(existing)

    def clear_tone_samples(self) -> None:
        self.set_json("tone_samples", [])


# ===========================================================================
# Memory (seed of the Phase-1 rewrite; typed facts + entities now)
# ===========================================================================
class MemoryStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    # facts
    def add_fact(self, fact: str, category: str = "general",
                 source: str = "manual", confidence: float = 1.0, **meta) -> models.MemoryFact:
        f = models.MemoryFact(fact=fact, category=category, source=source,
                              confidence=confidence, meta=meta or {})
        self.db.execute(
            "INSERT INTO memory_facts (fact, category, source, confidence, created_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (f.fact, f.category, f.source, f.confidence, f.created_at, _j(f.meta)),
        )
        return f

    def facts(self, category: Optional[str] = None, limit: int = 200) -> list[models.MemoryFact]:
        if category:
            rows = self.db.query(
                "SELECT * FROM memory_facts WHERE category=? ORDER BY id DESC LIMIT ?",
                (category, limit))
        else:
            rows = self.db.query(
                "SELECT * FROM memory_facts ORDER BY id DESC LIMIT ?", (limit,))
        return [models.MemoryFact.from_row(r) for r in rows]

    # entities
    def upsert_entity(self, name: str, kind: str = "person",
                      relations: Any = None, attributes: Any = None) -> models.MemoryEntity:
        eid = name.strip().lower().replace(" ", "_")[:40] or _uid(8)
        existing = self.db.query_one("SELECT * FROM memory_entities WHERE id=?", (eid,))
        # relations/attributes stored as JSON strings; accept either raw JSON
        # or a Python object from the caller. When omitted on an UPDATE, KEEP the
        # existing values (do not clobber edges built up by link()).
        if relations is None and existing is not None:
            rel_str = existing["relations"] or "[]"
        else:
            rel_str = relations if isinstance(relations, str) else _j(relations or [])
        if attributes is None and existing is not None:
            attr_str = existing["attributes"] or "{}"
        else:
            attr_str = attributes if isinstance(attributes, str) else _j(attributes or {})
        if existing:
            self.db.execute(
                "UPDATE memory_entities SET name=?, kind=?, relations=?, attributes=? WHERE id=?",
                (name.strip().title(), kind, rel_str, attr_str, eid))
        else:
            self.db.execute(
                "INSERT INTO memory_entities (id, name, kind, relations, attributes, created_at, meta) "
                "VALUES (?, ?, ?, ?, ?, ?, '{}')",
                (eid, name.strip().title(), kind, rel_str, attr_str, _now()))
        row = self.db.query_one("SELECT * FROM memory_entities WHERE id=?", (eid,))
        return models.MemoryEntity.from_row(row)

    def entities(self, kind: Optional[str] = None) -> list[models.MemoryEntity]:
        if kind:
            rows = self.db.query(
                "SELECT * FROM memory_entities WHERE kind=? ORDER BY name", (kind,))
        else:
            rows = self.db.query("SELECT * FROM memory_entities ORDER BY name")
        return [models.MemoryEntity.from_row(r) for r in rows]

    def link(self, from_name: str, to_name: str, relation: str = "related",
             note: str = "") -> None:
        """Add a directed relation from one entity to another (relationship graph)."""
        src = self.upsert_entity(from_name)
        self.upsert_entity(to_name)  # ensure target exists as a node
        try:
            rels = json.loads(src.relations) if src.relations else []
        except Exception:
            rels = []
        edge = {"relation": relation, "target": to_name.strip().title(), "note": note}
        if edge not in rels:
            rels.append(edge)
        self.db.execute("UPDATE memory_entities SET relations=? WHERE id=?",
                        (_j(rels), src.id))

    def graph(self) -> dict[str, Any]:
        """Return {nodes, edges} for the relationship graph."""
        nodes, edges = [], []
        for e in self.entities():
            nodes.append({"id": e.id, "name": e.name, "kind": e.kind})
            try:
                rels = json.loads(e.relations) if e.relations else []
            except Exception:
                rels = []
            for r in rels:
                edges.append({"from": e.name, "to": r.get("target"),
                              "relation": r.get("relation", "related"),
                              "note": r.get("note", "")})
        return {"nodes": nodes, "edges": edges}


# ===========================================================================
# Episodic memory (the learning loop's timestamped event log)
# ===========================================================================
class EpisodicStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def add(self, summary: str, kind: str = "observation", source: str = "agent",
            importance: float = 0.5, entities: Any = None, **meta) -> models.EpisodicEvent:
        ev = models.EpisodicEvent(
            summary=summary, kind=kind, source=source, importance=importance,
            entities=entities if isinstance(entities, str) else _j(entities or []),
            meta=meta or {},
        )
        self.db.execute(
            "INSERT INTO memory_events (ts, kind, summary, entities, source, importance, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ev.ts, ev.kind, ev.summary, ev.entities, ev.source, ev.importance, _j(ev.meta)),
        )
        return ev

    def recent(self, limit: int = 50, kind: Optional[str] = None) -> list[models.EpisodicEvent]:
        if kind:
            rows = self.db.query(
                "SELECT * FROM memory_events WHERE kind=? ORDER BY id DESC LIMIT ?",
                (kind, limit))
        else:
            rows = self.db.query(
                "SELECT * FROM memory_events ORDER BY id DESC LIMIT ?", (limit,))
        return [models.EpisodicEvent.from_row(r) for r in rows]

    def search(self, query: str, limit: int = 20) -> list[models.EpisodicEvent]:
        rows = self.db.query(
            "SELECT * FROM memory_events WHERE summary LIKE ? ORDER BY id DESC LIMIT ?",
            (f"%{query}%", limit))
        return [models.EpisodicEvent.from_row(r) for r in rows]


# ===========================================================================
# Calendar events (the unified Plan surface's schedule)
# ===========================================================================
class CalendarStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, start_from: Optional[str] = None,
             start_to: Optional[str] = None) -> list[models.CalendarEvent]:
        sql = "SELECT * FROM calendar_events"
        clauses, params = [], []
        if start_from:
            clauses.append("start >= ?"); params.append(start_from)
        if start_to:
            clauses.append("start <= ?"); params.append(start_to)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY start ASC"
        return [models.CalendarEvent.from_row(r) for r in self.db.query(sql, params)]

    def get(self, event_id: str) -> Optional[models.CalendarEvent]:
        row = self.db.query_one("SELECT * FROM calendar_events WHERE id=?", (event_id,))
        return models.CalendarEvent.from_row(row) if row else None

    def upsert(self, ev: models.CalendarEvent) -> models.CalendarEvent:
        if not ev.id:
            ev.id = _uid()
        if not ev.created_at:
            ev.created_at = _now()
        self.db.execute(
            "INSERT INTO calendar_events (id, title, start, end, source, location, "
            "attendees, notes, created_at, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET title=excluded.title, start=excluded.start, "
            "end=excluded.end, source=excluded.source, location=excluded.location, "
            "attendees=excluded.attendees, notes=excluded.notes, meta=excluded.meta",
            (ev.id, ev.title, ev.start, ev.end, ev.source, ev.location,
             ev.attendees if isinstance(ev.attendees, str) else _j(ev.attendees),
             ev.notes, ev.created_at, _j(ev.meta)),
        )
        return ev

    def add(self, title: str, start: str, **fields: Any) -> models.CalendarEvent:
        ev = models.CalendarEvent(id=_uid(), title=title, start=start, **fields)
        return self.upsert(ev)

    def delete(self, event_id: str) -> bool:
        before = self.db.query_one(
            "SELECT COUNT(*) c FROM calendar_events WHERE id=?", (event_id,))["c"]
        self.db.execute("DELETE FROM calendar_events WHERE id=?", (event_id,))
        return before > 0


# ===========================================================================
# Notifications (what the Proactive Engine surfaces without being asked)
# ===========================================================================
class NotificationStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, status: Optional[str] = None, limit: int = 100) -> list[models.Notification]:
        if status:
            rows = self.db.query(
                "SELECT * FROM notifications WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (status, limit))
        else:
            rows = self.db.query(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?", (limit,))
        return [models.Notification.from_row(r) for r in rows]

    def active(self, limit: int = 100) -> list[models.Notification]:
        """Everything not dismissed."""
        rows = self.db.query(
            "SELECT * FROM notifications WHERE status != 'dismissed' "
            "ORDER BY created_at DESC LIMIT ?", (limit,))
        return [models.Notification.from_row(r) for r in rows]

    def get(self, notif_id: str) -> Optional[models.Notification]:
        row = self.db.query_one("SELECT * FROM notifications WHERE id=?", (notif_id,))
        return models.Notification.from_row(row) if row else None

    def exists_key(self, dedup_key: str) -> bool:
        if not dedup_key:
            return False
        row = self.db.query_one(
            "SELECT 1 FROM notifications WHERE dedup_key=? LIMIT 1", (dedup_key,))
        return row is not None

    def add(self, *, title: str, kind: str = "reminder", body: str = "",
            ref_type: str = "", ref_id: str = "", dedup_key: str = "",
            priority: str = "medium", **meta) -> models.Notification:
        n = models.Notification(
            id=_uid(12), title=title, kind=kind, body=body,
            ref_type=ref_type, ref_id=ref_id, dedup_key=dedup_key,
            priority=priority, meta=meta or {})
        self.db.execute(
            "INSERT INTO notifications (id, ts, kind, title, body, ref_type, ref_id, "
            "dedup_key, status, priority, created_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)",
            (n.id, n.ts, n.kind, n.title, n.body, n.ref_type, n.ref_id,
             n.dedup_key, n.priority, n.created_at, _j(n.meta)),
        )
        return n

    def set_status(self, notif_id: str, status: str) -> Optional[models.Notification]:
        self.db.execute(
            "UPDATE notifications SET status=? WHERE id=?", (status, notif_id))
        return self.get(notif_id)

    def dismiss(self, notif_id: str) -> bool:
        before = self.db.query_one(
            "SELECT COUNT(*) c FROM notifications WHERE id=?", (notif_id,))["c"]
        self.db.execute(
            "UPDATE notifications SET status='dismissed' WHERE id=?", (notif_id,))
        return before > 0


# ===========================================================================
# Automations (trigger -> action recipes) + Projects (long-horizon goals)
# ===========================================================================
class AutomationStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self, *, enabled_only: bool = False) -> list[models.Automation]:
        sql = "SELECT * FROM automations"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY created_at DESC"
        return [models.Automation.from_row(r) for r in self.db.query(sql)]

    def get(self, automation_id: str) -> Optional[models.Automation]:
        row = self.db.query_one("SELECT * FROM automations WHERE id=?", (automation_id,))
        return models.Automation.from_row(row) if row else None

    def add(self, name: str, trigger: str, action: str, params: Any = None) -> models.Automation:
        a = models.Automation(id=_uid(), name=name, trigger=trigger, action=action,
                              params=params if isinstance(params, str) else _j(params or {}))
        self.db.execute(
            "INSERT INTO automations (id, name, trigger, action, params, enabled, "
            "last_run, created_at, meta) VALUES (?, ?, ?, ?, ?, 1, NULL, ?, '{}')",
            (a.id, a.name, a.trigger, a.action, a.params, a.created_at))
        return a

    def set_enabled(self, automation_id: str, enabled: bool) -> None:
        self.db.execute("UPDATE automations SET enabled=? WHERE id=?",
                        (1 if enabled else 0, automation_id))

    def mark_run(self, automation_id: str, when: Optional[str] = None) -> None:
        self.db.execute("UPDATE automations SET last_run=? WHERE id=?",
                        (when or _now(), automation_id))

    def delete(self, automation_id: str) -> bool:
        before = self.db.query_one("SELECT COUNT(*) c FROM automations WHERE id=?", (automation_id,))["c"]
        self.db.execute("DELETE FROM automations WHERE id=?", (automation_id,))
        return before > 0


class ProjectStore:
    def __init__(self, db: DB) -> None:
        self.db = db

    def list(self) -> list[models.Project]:
        return [models.Project.from_row(r)
                for r in self.db.query("SELECT * FROM projects ORDER BY created_at DESC")]

    def get(self, project_id: str) -> Optional[models.Project]:
        row = self.db.query_one("SELECT * FROM projects WHERE id=?", (project_id,))
        return models.Project.from_row(row) if row else None

    def add(self, name: str, goal: str = "", milestones: Optional[list] = None) -> models.Project:
        p = models.Project(id=_uid(), name=name, goal=goal,
                           meta={"milestones": milestones or []})
        self.db.execute(
            "INSERT INTO projects (id, name, goal, status, created_at, updated_at, meta) "
            "VALUES (?, ?, ?, 'active', ?, ?, ?)",
            (p.id, p.name, p.goal, p.created_at, p.created_at, _j(p.meta)))
        return p

    def update(self, project_id: str, *, status: Optional[str] = None,
               goal: Optional[str] = None, milestones: Optional[list] = None) -> Optional[models.Project]:
        p = self.get(project_id)
        if not p:
            return None
        if status is not None:
            p.status = status
        if goal is not None:
            p.goal = goal
        if milestones is not None:
            p.meta["milestones"] = milestones
        self.db.execute(
            "UPDATE projects SET goal=?, status=?, updated_at=?, meta=? WHERE id=?",
            (p.goal, p.status, _now(), _j(p.meta), project_id))
        return self.get(project_id)

    def delete(self, project_id: str) -> bool:
        before = self.db.query_one("SELECT COUNT(*) c FROM projects WHERE id=?", (project_id,))["c"]
        self.db.execute("DELETE FROM projects WHERE id=?", (project_id,))
        return before > 0


# ===========================================================================
# v3 Memory System: unified knowledge graph store
# ===========================================================================

class MemoryStoreV3:
    """Unified store for the v3 memory system (memory_items, entities, edges,
    suggestions, conflicts, linked_items)."""

    def __init__(self, db: DB) -> None:
        self.db = db

    # -- Memory Items -------------------------------------------------------

    def add_item(self, content: str, *, category: str = "general",
                 short_summary: str = "", subcategory: str = "",
                 tags: Optional[list] = None, importance: int = 2,
                 confidence: float = 1.0, source: str = "manual",
                 conversation_id: str = "", message_index: int = -1,
                 **meta) -> models.MemoryItem:
        item = models.MemoryItem(
            id=_uid(12), content=content, category=category,
            short_summary=short_summary, subcategory=subcategory,
            tags=_j(tags or []), importance=importance,
            confidence=confidence, source=source,
            origin_conversation_id=conversation_id,
            origin_message_index=message_index, meta=meta or {},
        )
        self.db.execute(
            "INSERT INTO memory_items_v3 (id, content, short_summary, category, subcategory, "
            "tags, importance, confidence, is_pinned, is_archived, source, "
            "origin_conversation_id, origin_message_index, confirmed_by_user, "
            "created_at, updated_at, last_accessed_at, access_count, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?, 0, ?, '', '', 0, ?)",
            (item.id, item.content, item.short_summary, item.category, item.subcategory,
             item.tags, item.importance, item.confidence, item.source,
             item.origin_conversation_id, item.origin_message_index,
             item.created_at, _j(item.meta)),
        )
        return item

    def list_items(self, *, category: Optional[str] = None,
                   pinned_only: bool = False, archived: bool = False,
                   limit: int = 100, offset: int = 0) -> list[models.MemoryItem]:
        sql = "SELECT * FROM memory_items_v3 WHERE 1=1"
        params = []
        if category:
            sql += " AND category=?"
            params.append(category)
        if pinned_only:
            sql += " AND is_pinned=1"
        if not archived:
            sql += " AND is_archived=0"
        sql += " ORDER BY is_pinned DESC, created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return [models.MemoryItem.from_row(r) for r in self.db.query(sql, params)]

    def get_item(self, item_id: str) -> Optional[models.MemoryItem]:
        row = self.db.query_one("SELECT * FROM memory_items_v3 WHERE id=?", (item_id,))
        if not row:
            return None
        # bump access count
        self.db.execute(
            "UPDATE memory_items_v3 SET access_count=access_count+1, "
            "last_accessed_at=? WHERE id=?", (_now(), item_id))
        return models.MemoryItem.from_row(row)

    def update_item(self, item_id: str, **fields) -> Optional[models.MemoryItem]:
        allowed = {"content", "short_summary", "category", "subcategory", "tags",
                   "importance", "confidence", "is_pinned", "is_archived",
                   "confirmed_by_user"}
        sets, params = [], []
        for k, v in fields.items():
            if k in allowed:
                sets.append(f"{k}=?")
                params.append(_j(v) if isinstance(v, (list, dict)) else v)
        if not sets:
            return self.get_item(item_id)
        sets.append("updated_at=?")
        params.append(_now())
        params.append(item_id)
        self.db.execute(
            f"UPDATE memory_items_v3 SET {', '.join(sets)} WHERE id=?", params)
        return self.get_item(item_id)

    def delete_item(self, item_id: str) -> bool:
        before = self.db.query_one(
            "SELECT COUNT(*) c FROM memory_items_v3 WHERE id=?", (item_id,))["c"]
        self.db.execute("DELETE FROM memory_items_v3 WHERE id=?", (item_id,))
        self.db.execute("DELETE FROM memory_item_links WHERE item_id=?", (item_id,))
        return before > 0

    def search_items(self, query: str, limit: int = 50) -> list[models.MemoryItem]:
        rows = self.db.query(
            "SELECT * FROM memory_items_v3 WHERE content LIKE ? AND is_archived=0 "
            "ORDER BY is_pinned DESC, created_at DESC LIMIT ?",
            (f"%{query}%", limit))
        return [models.MemoryItem.from_row(r) for r in rows]

    def items_by_category(self) -> dict[str, int]:
        rows = self.db.query(
            "SELECT category, COUNT(*) cnt FROM memory_items_v3 WHERE is_archived=0 "
            "GROUP BY category ORDER BY cnt DESC")
        return {r["category"]: r["cnt"] for r in rows}

    def pin_item(self, item_id: str, pinned: bool = True) -> Optional[models.MemoryItem]:
        self.db.execute(
            "UPDATE memory_items_v3 SET is_pinned=?, updated_at=? WHERE id=?",
            (1 if pinned else 0, _now(), item_id))
        return self.get_item(item_id)

    def archive_item(self, item_id: str, archived: bool = True) -> Optional[models.MemoryItem]:
        self.db.execute(
            "UPDATE memory_items_v3 SET is_archived=?, updated_at=? WHERE id=?",
            (1 if archived else 0, _now(), item_id))
        return self.get_item(item_id)

    # -- Entity Nodes ------------------------------------------------------

    def upsert_entity_node(self, name: str, kind: str = "person",
                           attributes: Optional[dict] = None) -> models.EntityNode:
        eid = name.strip().lower().replace(" ", "_")[:40] or _uid(8)
        existing = self.db.query_one("SELECT * FROM memory_entity_nodes WHERE id=?", (eid,))
        attr_str = _j(attributes or {})
        if existing:
            self.db.execute(
                "UPDATE memory_entity_nodes SET name=?, kind=?, attributes=?, updated_at=? WHERE id=?",
                (name.strip().title(), kind, attr_str, _now(), eid))
        else:
            self.db.execute(
                "INSERT INTO memory_entity_nodes (id, name, kind, attributes, created_at, updated_at, meta) "
                "VALUES (?, ?, ?, ?, ?, '', '{}')",
                (eid, name.strip().title(), kind, attr_str, _now()))
        row = self.db.query_one("SELECT * FROM memory_entity_nodes WHERE id=?", (eid,))
        return models.EntityNode.from_row(row)

    def list_entity_nodes(self, kind: Optional[str] = None) -> list[models.EntityNode]:
        if kind:
            rows = self.db.query(
                "SELECT * FROM memory_entity_nodes WHERE kind=? ORDER BY name", (kind,))
        else:
            rows = self.db.query("SELECT * FROM memory_entity_nodes ORDER BY name")
        return [models.EntityNode.from_row(r) for r in rows]

    def get_entity_node(self, node_id: str) -> Optional[models.EntityNode]:
        row = self.db.query_one("SELECT * FROM memory_entity_nodes WHERE id=?", (node_id,))
        return models.EntityNode.from_row(row) if row else None

    def delete_entity_node(self, node_id: str) -> bool:
        before = self.db.query_one(
            "SELECT COUNT(*) c FROM memory_entity_nodes WHERE id=?", (node_id,))["c"]
        self.db.execute("DELETE FROM memory_entity_nodes WHERE id=?", (node_id,))
        self.db.execute("DELETE FROM memory_entity_edges WHERE source_id=? OR target_id=?",
                        (node_id, node_id))
        return before > 0

    # -- Entity Edges -------------------------------------------------------

    def add_edge(self, source_id: str, target_id: str, relation_type: str = "related",
                 weight: float = 1.0, note: str = "") -> models.EntityEdge:
        self.db.execute(
            "INSERT OR IGNORE INTO memory_entity_edges "
            "(source_id, target_id, relation_type, weight, note, valid_from, valid_until, meta) "
            "VALUES (?, ?, ?, ?, ?, '', '', '{}')",
            (source_id, target_id, relation_type, weight, note))
        row = self.db.query_one(
            "SELECT * FROM memory_entity_edges WHERE source_id=? AND target_id=? AND relation_type=?",
            (source_id, target_id, relation_type))
        return models.EntityEdge.from_row(row) if row else None

    def remove_edge(self, edge_id: int) -> bool:
        before = self.db.query_one(
            "SELECT COUNT(*) c FROM memory_entity_edges WHERE id=?", (edge_id,))["c"]
        self.db.execute("DELETE FROM memory_entity_edges WHERE id=?", (edge_id,))
        return before > 0

    def entity_graph(self) -> dict[str, Any]:
        """Full graph: nodes + edges with source/target names resolved."""
        nodes = [n.to_dict() for n in self.list_entity_nodes()]
        edge_rows = self.db.query(
            "SELECT e.*, s.name AS source_name, t.name AS target_name "
            "FROM memory_entity_edges e "
            "LEFT JOIN memory_entity_nodes s ON e.source_id=s.id "
            "LEFT JOIN memory_entity_nodes t ON e.target_id=t.id")
        edges = []
        for r in edge_rows:
            edges.append({
                "id": r["id"], "source": r["source_name"], "target": r["target_name"],
                "source_id": r["source_id"], "target_id": r["target_id"],
                "relation_type": r["relation_type"], "weight": r["weight"],
                "note": r["note"] or "",
            })
        return {"nodes": nodes, "edges": edges}

    # -- Item-Entity Links --------------------------------------------------

    def link_item_to_entity(self, item_id: str, entity_id: str,
                            relation: str = "related") -> bool:
        try:
            self.db.execute(
                "INSERT OR IGNORE INTO memory_item_links (item_id, entity_id, relation, meta) "
                "VALUES (?, ?, ?, '{}')",
                (item_id, entity_id, relation))
            return True
        except Exception:
            return False

    def get_item_entities(self, item_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT e.id, e.name, e.kind, l.relation "
            "FROM memory_item_links l "
            "JOIN memory_entity_nodes e ON l.entity_id=e.id "
            "WHERE l.item_id=?",
            (item_id,))
        return [dict(r) for r in rows]

    def get_entity_items(self, entity_id: str) -> list[models.MemoryItem]:
        rows = self.db.query(
            "SELECT i.* FROM memory_items_v3 i "
            "JOIN memory_item_links l ON i.id=l.item_id "
            "WHERE l.entity_id=? AND i.is_archived=0 "
            "ORDER BY i.created_at DESC",
            (entity_id,))
        return [models.MemoryItem.from_row(r) for r in rows]

    # -- Suggestions --------------------------------------------------------

    def add_suggestion(self, content: str, *, reason: str = "",
                       category: str = "general", short_summary: str = "",
                       source_type: str = "observation",
                       source_detail: Optional[dict] = None,
                       confidence: float = 0.0,
                       conversation_id: str = "", message_index: int = -1,
                       **meta) -> models.MemorySuggestion:
        s = models.MemorySuggestion(
            id=_uid(12), content=content, short_summary=short_summary,
            category=category, reason=reason, source_type=source_type,
            source_detail=_j(source_detail or {}), confidence=confidence,
            origin_conversation_id=conversation_id,
            origin_message_index=message_index, meta=meta or {},
        )
        self.db.execute(
            "INSERT INTO memory_suggestions (id, content, short_summary, category, reason, "
            "source_type, source_detail, confidence, status, "
            "origin_conversation_id, origin_message_index, related_item_ids, "
            "created_at, reviewed_at, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, '[]', ?, '', ?)",
            (s.id, s.content, s.short_summary, s.category, s.reason,
             s.source_type, s.source_detail, s.confidence,
             s.origin_conversation_id, s.origin_message_index,
             s.created_at, _j(s.meta)),
        )
        return s

    def list_suggestions(self, status: str = "pending",
                         limit: int = 50) -> list[models.MemorySuggestion]:
        rows = self.db.query(
            "SELECT * FROM memory_suggestions WHERE status=? ORDER BY confidence DESC, created_at DESC LIMIT ?",
            (status, limit))
        return [models.MemorySuggestion.from_row(r) for r in rows]

    def accept_suggestion(self, suggestion_id: str) -> Optional[models.MemoryItem]:
        """Accept a suggestion: promote it to a MemoryItem."""
        s = self.db.query_one(
            "SELECT * FROM memory_suggestions WHERE id=?", (suggestion_id,))
        if not s:
            return None
        s = models.MemorySuggestion.from_row(s)
        item = self.add_item(
            content=s.content, category=s.category,
            short_summary=s.short_summary, source="suggestion",
            confidence=s.confidence,
            conversation_id=s.origin_conversation_id,
            message_index=s.origin_message_index,
        )
        self.db.execute(
            "UPDATE memory_suggestions SET status='accepted', reviewed_at=? WHERE id=?",
            (_now(), suggestion_id))
        return item

    def reject_suggestion(self, suggestion_id: str) -> bool:
        self.db.execute(
            "UPDATE memory_suggestions SET status='rejected', reviewed_at=? WHERE id=?",
            (_now(), suggestion_id))
        return True

    def suggestion_count(self) -> int:
        row = self.db.query_one(
            "SELECT COUNT(*) cnt FROM memory_suggestions WHERE status='pending'")
        return row["cnt"] if row else 0

    def suggestion_exists_by_source(self, source_type: str,
                                      source_detail_key: str,
                                      source_detail_value: str) -> bool:
        """Check if a pending suggestion exists with matching source detail."""
        rows = self.db.query(
            "SELECT id FROM memory_suggestions WHERE source_type=? AND status='pending'",
            (source_type,))
        for r in rows:
            try:
                import json
                sd = json.loads(self.db.query_one(
                    "SELECT source_detail FROM memory_suggestions WHERE id=?", (r["id"],))["source_detail"])
                if sd.get(source_detail_key) == source_detail_value:
                    return True
            except Exception:
                continue
        return False

    # -- Conflicts ----------------------------------------------------------

    def add_conflict(self, item_a_id: str, item_b_id: str,
                     description: str = "") -> models.MemoryConflict:
        c = models.MemoryConflict(
            id=_uid(12), item_a_id=item_a_id, item_b_id=item_b_id,
            description=description,
        )
        self.db.execute(
            "INSERT INTO memory_conflicts (id, item_a_id, item_b_id, description, "
            "resolution, created_at, resolved_at, meta) "
            "VALUES (?, ?, ?, ?, 'unresolved', ?, '', '{}')",
            (c.id, c.item_a_id, c.item_b_id, c.description, c.created_at))
        return c

    def list_conflicts(self, unresolved_only: bool = True) -> list[models.MemoryConflict]:
        if unresolved_only:
            rows = self.db.query(
                "SELECT * FROM memory_conflicts WHERE resolution='unresolved' "
                "ORDER BY created_at DESC")
        else:
            rows = self.db.query(
                "SELECT * FROM memory_conflicts ORDER BY created_at DESC")
        return [models.MemoryConflict.from_row(r) for r in rows]

    def resolve_conflict(self, conflict_id: str, resolution: str) -> bool:
        allowed = {"resolved_a", "resolved_b", "merged", "neither"}
        if resolution not in allowed:
            return False
        self.db.execute(
            "UPDATE memory_conflicts SET resolution=?, resolved_at=? WHERE id=?",
            (resolution, _now(), conflict_id))
        return True

    def conflict_count(self) -> int:
        row = self.db.query_one(
            "SELECT COUNT(*) cnt FROM memory_conflicts WHERE resolution='unresolved'")
        return row["cnt"] if row else 0

    # -- Linked Items (memory ↔ task/project/calendar) ----------------------

    def link_to_ref(self, memory_id: str, ref_type: str, ref_id: str) -> bool:
        try:
            self.db.execute(
                "INSERT OR IGNORE INTO memory_linked_items (memory_id, ref_type, ref_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (memory_id, ref_type, ref_id, _now()))
            return True
        except Exception:
            return False

    def unlink_from_ref(self, memory_id: str, ref_type: str, ref_id: str) -> bool:
        self.db.execute(
            "DELETE FROM memory_linked_items WHERE memory_id=? AND ref_type=? AND ref_id=?",
            (memory_id, ref_type, ref_id))
        return True

    def get_linked_refs(self, memory_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT ref_type, ref_id, created_at FROM memory_linked_items WHERE memory_id=?",
            (memory_id,))
        return [dict(r) for r in rows]

    def get_memories_for_ref(self, ref_type: str, ref_id: str) -> list[models.MemoryItem]:
        rows = self.db.query(
            "SELECT i.* FROM memory_items_v3 i "
            "JOIN memory_linked_items l ON i.id=l.memory_id "
            "WHERE l.ref_type=? AND l.ref_id=? AND i.is_archived=0 "
            "ORDER BY i.created_at DESC",
            (ref_type, ref_id))
        return [models.MemoryItem.from_row(r) for r in rows]

    # -- Dashboard ----------------------------------------------------------

    def dashboard(self) -> dict[str, Any]:
        """Summary stats for the Memory Center dashboard."""
        total = self.db.query_one(
            "SELECT COUNT(*) cnt FROM memory_items_v3 WHERE is_archived=0")
        pinned = self.db.query_one(
            "SELECT COUNT(*) cnt FROM memory_items_v3 WHERE is_pinned=1 AND is_archived=0")
        by_cat = self.items_by_category()
        recent = self.db.query(
            "SELECT id, content, short_summary, category, created_at "
            "FROM memory_items_v3 WHERE is_archived=0 "
            "ORDER BY created_at DESC LIMIT 5")
        return {
            "total_items": total["cnt"] if total else 0,
            "pinned_items": pinned["cnt"] if pinned else 0,
            "categories": by_cat,
            "suggestions": self.suggestion_count(),
            "conflicts": self.conflict_count(),
            "recent": [dict(r) for r in recent],
        }


# ===========================================================================
# One-stop facade: construct this once, pass it everywhere.
# ===========================================================================
class Store:
    """Aggregate of all typed repositories, sharing one DB connection."""

    def __init__(self, db: DB) -> None:
        self.db = db
        self.tasks = TaskStore(db)
        self.notes = NoteStore(db)
        self.drafts = DraftStore(db)
        self.delegations = DelegationStore(db)
        self.approvals = ApprovalStore(db)
        self.browser = BrowserRecentStore(db)
        self.settings = SettingsStore(db)
        self.memory = MemoryStore(db)
        self.episodic = EpisodicStore(db)
        self.calendar = CalendarStore(db)
        self.notifications = NotificationStore(db)
        self.automations = AutomationStore(db)
        self.projects = ProjectStore(db)
