"""
core/audit.py
===============================================================================
Append-only audit log for every autonomous action.

Trust is the product. When the assistant can publish, apply, message, and run
shell on your behalf, you must be able to answer "what did it do, and when?".
This thin recorder sits behind the permissions layer and writes one row per
evaluated action, plus an entry for every decision you make on a pending
approval.

Append-only by convention: the store never issues UPDATE/DELETE on audit_log.
===============================================================================
"""
from __future__ import annotations

import json
from typing import Any, Optional

from . import models
from .db import DB


def record(
    db: DB,
    *,
    actor: str = "agent",
    action: str = "",
    target: str = "",
    outcome: str = "ok",
    detail: str = "",
    meta: Optional[dict[str, Any]] = None,
) -> models.AuditEntry:
    """Write one audit entry. Never raises (logging must not break flows)."""
    entry = models.AuditEntry(
        actor=actor, action=action, target=target,
        outcome=outcome, detail=detail, meta=meta or {},
    )
    try:
        db.execute(
            "INSERT INTO audit_log (ts, actor, action, target, outcome, detail, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (entry.ts, entry.actor, entry.action, entry.target,
             entry.outcome, entry.detail, json.dumps(entry.meta, default=str)),
        )
    except Exception:
        pass
    return entry


def recent(db: DB, limit: int = 100) -> list[models.AuditEntry]:
    rows = db.query(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
    )
    return [models.AuditEntry.from_row(r) for r in rows]


def for_delegation(db: DB, delegation_id: str, limit: int = 200) -> list[models.AuditEntry]:
    """All audit entries related to a given delegation (by target match)."""
    rows = db.query(
        "SELECT * FROM audit_log WHERE target LIKE ? ORDER BY id DESC LIMIT ?",
        (f"%{delegation_id}%", limit),
    )
    return [models.AuditEntry.from_row(r) for r in rows]
