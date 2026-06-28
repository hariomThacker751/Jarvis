"""
core/selftest.py
===============================================================================
Offline self-test for the v2 foundation. No network, no API key, no LLM.

Verifies, end to end:
  1. DB boots, schema applies, idempotent re-migrate
  2. Every store round-trips its model (create -> read -> update -> delete)
  3. Thread-safety: concurrent writers don't lose updates
  4. Permissions classify read/write/shell/publish correctly and fail-safe
  5. Audit log records and queries
  6. Migration copies a synthetic v1 dataset losslessly and is idempotent

Run:
    python -m core.selftest        # or:  python core/selftest.py
===============================================================================
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

from . import models, permissions, audit
from .db import DB
from .store import Store
from .migration import migrate_v1_to_v2


def _check(label: str, cond: bool, detail: str = "") -> bool:
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {label}" + (f"  ({detail})" if detail else ""))
    return cond


def _seed_v1(db_path: Path) -> None:
    """Build a synthetic v1 database in the v1 schema, mirroring the real one."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE tasks (id TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE drafts (id TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE ideas (id TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE plan (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
        CREATE TABLE tone_samples (id INTEGER PRIMARY KEY AUTOINCREMENT, sample TEXT UNIQUE NOT NULL);
        CREATE TABLE browser_recents (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL, ts TEXT NOT NULL);
    """)
    conn.execute("INSERT INTO tasks (id, data) VALUES (?, ?)",
                 ("t1", json.dumps({"id": "t1", "task": "Ship v2", "status": "todo",
                                    "priority": "high", "due_date": None,
                                    "created_at": "2026-06-26T00:00:00+00:00"})))
    conn.execute("INSERT INTO ideas (id, data) VALUES (?, ?)",
                 ("i1", json.dumps({"id": "i1", "idea": "Build relationship graph"})))
    conn.execute("INSERT INTO drafts (id, data) VALUES (?, ?)",
                 ("d1", json.dumps({"id": "d1", "topic": "HAFT", "draft_text": "post",
                                    "status": "pending_approval"})))
    conn.execute("INSERT INTO plan (id, data) VALUES (1, ?)",
                 (json.dumps({"days": [{"date": "2026-06-26", "tasks": [{"task": "x"}]}]}),))
    conn.execute("INSERT INTO tone_samples (sample) VALUES (?)", ("technical voice",))
    conn.execute("INSERT INTO browser_recents (data, ts) VALUES (?, ?)",
                 (json.dumps({"command": "open youtube", "action": "open",
                              "url": "https://youtube.com", "ok": True}), "2026-06-26T00:00:00+00:00"))
    conn.commit()
    conn.close()


def run() -> int:
    print("=== AUTONERVE v2 FOUNDATION SELF-TEST (offline) ===")
    tmp = Path(tempfile.mkdtemp(prefix="autonerve_v2_"))
    db_path = tmp / "test.db"
    ok = True

    # ---- 1. DB boot + idempotent migrate ----
    db = DB(db_path)
    ok &= _check("DB boots and applies schema", db_path.exists())
    db.migrate()
    ok &= _check("migrate() is idempotent (no error on re-run)", True)
    store = Store(db)

    # ---- 2. Task store round-trip ----
    t = store.tasks.add("Write blueprint", priority="high", due_date="2026-06-30")
    ok &= _check("task add returns id", bool(t.id))
    ok &= _check("task persisted", store.tasks.get(t.id) is not None)
    store.tasks.set_status(t.id, models.TaskStatus.DONE)
    got = store.tasks.get(t.id)
    ok &= _check("task status flip + completed_at set",
                 got.status == "done" and got.completed_at is not None, str(got.status))
    store.tasks.add("second task")
    ok &= _check("task list grows", len(store.tasks.list()) == 2)
    ok &= _check("active() excludes done", len(store.tasks.active()) == 1)
    store.tasks.delete(t.id)
    ok &= _check("task delete works", store.tasks.get(t.id) is None)

    # summary sanity
    s = store.tasks.summary()
    ok &= _check("task summary has keys",
                 set(s) == {"total_active", "due_today", "in_progress",
                            "completed_today", "streak"}, str(s))

    # ---- 3. Note / Draft stores ----
    n = store.notes.add("park this idea", kind="idea")
    ok &= _check("note add", len(store.notes.list()) == 1 and store.notes.list()[0].body == "park this idea")
    d = store.drafts.upsert(models.Draft(id="d2", topic="x", draft_text="hi", status="drafting"))
    ok &= _check("draft upsert", store.drafts.get("d2") is not None)
    store.drafts.set_status("d2", "pending_approval")
    ok &= _check("draft status update", store.drafts.get("d2").status == "pending_approval")

    # ---- 4. Delegation store + steps ----
    dlg = store.delegations.create("research GANs", type=models.DelegationType.RESEARCH)
    store.delegations.add_step(dlg.id, n=1, thought="search", tool="web_search",
                               args={"query": "GANs"}, observation="results", ok=True)
    store.delegations.update(dlg.id, status=models.DelegationStatus.DONE,
                             final_answer="GANs are...")
    full = store.delegations.get(dlg.id, with_steps=True)
    ok &= _check("delegation created + status updated", full.status == "done")
    ok &= _check("delegation step persisted", len(full.steps) == 1 and full.steps[0].tool == "web_search")
    ok &= _check("delegation list works", len(store.delegations.list()) >= 1)

    # ---- 5. Approval store ----
    ap = store.approvals.create(action="Publish to LinkedIn", question="OK to post?",
                                category="publish", delegation_id=dlg.id)
    ok &= _check("approval created pending", ap.status == "pending")
    pend = store.approvals.pending()
    ok &= _check("approval shows in pending()", len(pend) == 1)
    store.approvals.resolve(ap.id, "yes", decision=models.ApprovalStatus.APPROVED)
    ok &= _check("approval resolves", store.approvals.get(ap.id).status == "approved")

    # ---- 6. Permissions ----
    ok &= _check("read browser AUTO",
                 permissions.decide("browser", "extract").policy == models.ApprovalDecision.AUTO)
    ok &= _check("publish ASKS",
                 permissions.decide("browser", "publish").policy == models.ApprovalDecision.ASK)
    ok &= _check("shell ASKS (never AUTO)",
                 permissions.decide("exec", "shell").policy == models.ApprovalDecision.ASK)
    ok &= _check("unknown action fails safe to ASK",
                 permissions.decide("wallet", "transfer").policy == models.ApprovalDecision.ASK)
    ok &= _check("forbidden is forbidden",
                 permissions.is_forbidden("exec", "destructive"))

    # ---- 7. Audit log ----
    audit.record(db, actor="agent", action="browser.publish", target=dlg.id,
                 outcome="ok", detail="posted")
    audit.record(db, actor="user", action="approval.decide", target=ap.id, outcome="ok")
    ok &= _check("audit entries recorded", len(audit.recent(db, 10)) >= 2)
    ok &= _check("audit filters by delegation",
                 len(audit.for_delegation(db, dlg.id)) >= 1)

    # ---- 8. Thread safety: concurrent writers ----
    def _writer(start: int) -> None:
        for i in range(start, start + 20):
            store.tasks.add(f"concurrent {i}")
    threads = [threading.Thread(target=_writer, args=(k * 20,)) for k in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    concurrent = [t for t in store.tasks.list() if t.title.startswith("concurrent ")]
    ok &= _check("concurrent writers: no lost inserts",
                 len(concurrent) == 80, f"got {len(concurrent)}/80")
    ids = [t.id for t in concurrent]
    ok &= _check("concurrent writers: no duplicate ids", len(set(ids)) == len(ids))

    db.close()

    # ---- 9. Migration from synthetic v1 data ----
    mig_dir = tmp / "data"
    mig_dir.mkdir()
    v1_path = mig_dir / "v1.db"
    _seed_v1(v1_path)
    db2 = DB(v1_path)          # opens the SAME file that has v1 tables; migrate adds v2 tables
    report = migrate_v1_to_v2(db2, mig_dir)
    ok &= _check("migration copied tasks", report.get("tasks", 0) == 1, str(report))
    ok &= _check("migration copied ideas->notes", report.get("ideas", 0) == 1)
    ok &= _check("migration copied drafts", report.get("drafts", 0) == 1)
    ok &= _check("migration copied plan + tone + recents",
                 report.get("plan") == 1 and report.get("tone_samples") == 1
                 and report.get("browser_recents") == 1, str(report))

    store2 = Store(db2)
    ok &= _check("migrated task readable via typed store",
                 any(t.title == "Ship v2" for t in store2.tasks.list()))
    ok &= _check("migrated idea readable as note",
                 any(n.body == "Build relationship graph" for n in store2.notes.list()))
    ok &= _check("migrated draft readable",
                 store2.drafts.get("d1") is not None)
    ok &= _check("migrated plan in settings",
                 store2.settings.get_json("plan") is not None)
    ok &= _check("migrated tone samples in settings",
                 "technical voice" in store2.settings.get_tone_samples())
    ok &= _check("migrated browser recents readable",
                 any(r.command == "open youtube" for r in store2.browser.list()))

    # idempotent re-run
    report2 = migrate_v1_to_v2(db2, mig_dir)
    ok &= _check("migration is idempotent (flag guards re-run)", report2 == {})
    tasks_after = len(store2.tasks.list())
    ok &= _check("no duplicate tasks on re-run", tasks_after == 1, f"got {tasks_after}")

    db2.close()

    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
