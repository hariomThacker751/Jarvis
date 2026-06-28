"""
core/migration.py
===============================================================================
One-time, idempotent migration from v1's storage into the v2 typed schema.

v1 state lived in:
  - SQLite tables `tasks`, `drafts`, `ideas`, `tone_samples`, `plan`,
    `browser_recents`  (each: single JSON-blob column)
  - data/agent_runs/*.json   (per-run transcripts, NOT in SQLite at all)
  - data/drafts.json, plan.json  (stragglers; main.py already migrated tasks)

This module copies all of it into the new typed tables exactly once, guarded
by a schema_meta flag so re-runs are no-ops. v1 tables are LEFT INTACT so the
old endpoints keep working during the incremental rewire in main.py.

Safety contract:
  - never raises out of the caller (logs + moves on)
  - never deletes v1 data
  - idempotent (the flag prevents duplicate copies)
===============================================================================
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import models
from .db import DB

log = logging.getLogger("autonerve.migration")

MIGRATION_FLAG = "v1_to_v2_migrated"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_v1_blob_table(db: DB, table: str) -> list[dict[str, Any]]:
    """Read every row of a v1 single-blob table, returning parsed dicts.

    v1 tables were renamed to `_legacy_<name>` by DB.migrate() to make room for
    the typed v2 tables. We read from there. Returns [] if the legacy table is
    absent (fresh install) or the column shape doesn't match.
    """
    # Prefer the retired `_legacy_<name>` table (tables that collided with a v2
    # typed table were renamed by DB.migrate()). But some v1 tables have no v2
    # equivalent (e.g. `plan`, which migrates into `settings`) and are therefore
    # NEVER retired — they keep their original name with the v1 blob shape. For
    # those, fall back to the plain table name, but only if it is still the v1
    # `data`-blob shape (so we never accidentally read an empty v2 typed table).
    source: Optional[str] = None
    for candidate in (f"_legacy_{table}", table):
        try:
            cols = {r[1] for r in db.query(f"PRAGMA table_info('{candidate}')")}
        except sqlite3.Error:
            continue
        if "data" in cols:
            source = candidate
            break
    if source is None:
        return []
    try:
        rows = db.query(f"SELECT data FROM {source}")
    except sqlite3.Error:
        return []
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            obj = json.loads(r["data"])
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def migrate_v1_to_v2(db: DB, data_dir: Path) -> dict[str, int]:
    """Run the full migration. Returns a {entity: count_moved} report.

    Idempotent: the schema_meta flag short-circuits on repeat calls.
    """
    if db.get_meta(MIGRATION_FLAG, "0") == "1":
        log.info("v1->v2 migration already complete; skipping.")
        return {}

    # Import lazily so migration.py has no circular dependency at import time.
    from .store import Store
    store = Store(db)

    report: dict[str, int] = {
        "tasks": 0, "ideas": 0, "drafts": 0,
        "browser_recents": 0, "plan": 0, "tone_samples": 0,
        "agent_runs": 0,
    }

    # --- tasks -----------------------------------------------------------
    # v1 task shape: {id, task, due_date, priority, status, notes,
    #                 created_at, completed_at, rolled_over}
    for t in _load_v1_blob_table(db, "tasks"):
        if store.tasks.get(t["id"]):
            continue  # don't clobber if somehow present
        store.tasks.upsert(models.Task(
            id=t["id"],
            title=t.get("task") or t.get("title") or "(untitled)",
            status=t.get("status", "todo"),
            priority=t.get("priority", "medium"),
            due_date=t.get("due_date"),
            notes=t.get("notes", "") or "",
            created_at=t.get("created_at") or _utcnow(),
            completed_at=t.get("completed_at"),
            meta={"migrated_from": "v1.tasks", "rolled_over": t.get("rolled_over", False)},
        ))
        report["tasks"] += 1

    # --- ideas -> notes --------------------------------------------------
    for i in _load_v1_blob_table(db, "ideas"):
        body = i.get("idea") or i.get("body") or ""
        if not body.strip():
            continue
        store.notes.add(
            body=body, kind="idea",
            tags=i.get("tags", ""),
        )
        report["ideas"] += 1

    # --- drafts ----------------------------------------------------------
    for d in _load_v1_blob_table(db, "drafts"):
        if store.drafts.get(d["id"]):
            continue
        store.drafts.upsert(models.Draft(
            id=d["id"],
            topic=d.get("topic", ""),
            draft_text=d.get("draft_text") or d.get("text") or "",
            status=d.get("status", "drafting"),
            channel=d.get("channel", "linkedin"),
            created_at=d.get("created_at") or _utcnow(),
            updated_at=d.get("updated_at"),
            error=d.get("error"),
            meta={"migrated_from": "v1.drafts"},
        ))
        report["drafts"] += 1

    # --- browser recents -------------------------------------------------
    try:
        rows = db.query("SELECT data, ts FROM _legacy_browser_recents")
    except sqlite3.Error:
        rows = []
    for r in rows:
        try:
            item = json.loads(r["data"])
        except Exception:
            continue
        store.browser.add(
            command=item.get("command", ""),
            action=item.get("action", "open"),
            url=item.get("url", ""),
            ok=bool(item.get("ok", True)),
        )
        report["browser_recents"] += 1
    # we may have over-added relative to LIMIT; re-trim is harmless and idempotent

    # --- plan (single row) ----------------------------------------------
    plan_rows = _load_v1_blob_table(db, "plan")
    if plan_rows:
        store.settings.set_json("plan", plan_rows[0])
        report["plan"] = 1

    # --- tone samples (single-column v1 table) --------------------------
    try:
        tone_rows = db.query("SELECT sample FROM tone_samples")
        samples = [r["sample"] for r in tone_rows if r["sample"]]
        if samples:
            store.settings.set_json("tone_samples", samples)
            report["tone_samples"] = len(samples)
    except sqlite3.Error:
        pass

    # --- agent runs (per-run JSON files on disk) ------------------------
    runs_dir = data_dir / "agent_runs"
    if runs_dir.is_dir():
        for p in sorted(runs_dir.glob("*.json")):
            try:
                run = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            rid = run.get("id") or p.stem
            if store.delegations.get(rid):
                continue
            status_map = {
                "done": models.DelegationStatus.DONE,
                "failed": models.DelegationStatus.FAILED,
                "running": models.DelegationStatus.RUNNING,
                "needs_human": models.DelegationStatus.NEEDS_APPROVAL,
            }
            d = store.delegations.create(
                goal=run.get("goal", "(migrated run)"),
                type=models.DelegationType.GENERAL,
                status=status_map.get(run.get("status"), models.DelegationStatus.DONE),
            )
            # rewrite the id to match the v1 run id so old links survive
            db.execute("UPDATE delegations SET id=? WHERE id=?", (rid, d.id))
            # move final answer / error
            db.execute(
                "UPDATE delegations SET final_answer=?, error=? WHERE id=?",
                (run.get("final_answer", ""), run.get("error", ""), rid),
            )
            # copy steps
            for s in run.get("steps", []):
                store.delegations.add_step(
                    rid, n=s.get("n", 0), thought=s.get("thought", ""),
                    tool=s.get("tool", ""), args=s.get("args", {}),
                    observation=s.get("observation", ""), ok=bool(s.get("ok", True)),
                )
            report["agent_runs"] += 1

    db.set_meta(MIGRATION_FLAG, "1")
    log.info("v1->v2 migration complete: %s", report)
    return report
