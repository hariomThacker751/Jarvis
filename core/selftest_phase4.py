"""
core/selftest_phase4.py
===============================================================================
Offline self-test for Phase 4: research protocol, automation engine, calendar
ICS ingest, relationship graph + goals, and encrypted backup/restore.

Run:  python -m core.selftest_phase4
===============================================================================
"""
from __future__ import annotations

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import models, research, ics, backup
from .db import DB
from .store import Store
from .automation import AutomationEngine


def _check(label: str, cond: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    return cond


_SAMPLE_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:evt-1@autonerve
SUMMARY:Team standup
DTSTART:20260627T093000Z
DTEND:20260627T094500Z
LOCATION:Meet
DESCRIPTION:Daily sync
END:VEVENT
BEGIN:VEVENT
UID:evt-2@autonerve
SUMMARY:All-day workshop
DTSTART;VALUE=DATE:20260628
END:VEVENT
END:VCALENDAR
"""


def run() -> int:
    print("=== AUTONERVE PHASE 4 SELF-TEST (offline) ===")
    tmp = Path(tempfile.mkdtemp(prefix="autonerve_p4_"))
    db = DB(tmp / "p4.db")
    store = Store(db)
    ok = True

    # ---- research protocol ----
    extra = research.build_research_extra("on-device RAG vector DBs")
    ok &= _check("research extra has full pipeline",
                 all(w in extra.lower() for w in ("search", "read", "cross-check", "cite")))
    brief = research.assemble_brief("q", [{"source": "http://a", "summary": "s1"},
                                          {"source": "http://b", "summary": "s2"}])
    ok &= _check("brief is source-grounded", brief["grounded"] and brief["source_count"] == 2)
    ok &= _check("brief lists sources", "http://a" in brief["brief"] and "Sources:" in brief["brief"])

    # ---- ICS ingest ----
    rep = ics.import_ics(store, _SAMPLE_ICS)
    ok &= _check("ICS parsed 2 events", rep["parsed"] == 2, str(rep))
    ok &= _check("ICS added events", rep["added"] == 2)
    evs = store.calendar.list()
    ok &= _check("datetime event has ISO start",
                 any(e.start == "2026-06-27T09:30:00Z" for e in evs), str([e.start for e in evs]))
    ok &= _check("all-day event has date start", any(e.start == "2026-06-28" for e in evs))
    rep2 = ics.import_ics(store, _SAMPLE_ICS)
    ok &= _check("ICS re-import dedupes (0 added)", rep2["added"] == 0 and rep2["updated"] == 2)

    # ---- automation engine ----
    fired_log = []
    eng = AutomationEngine(store, on_create_delegation=lambda d: fired_log.append(d.id),
                           emit=lambda c, p: None, is_paused=lambda: False)
    # daily add_task
    a1 = store.automations.add("Daily journal", "daily", "add_task",
                               params={"title": "Write journal", "priority": "low"})
    # overdue trigger -> create delegation (seed an overdue task first)
    store.tasks.add("late thing", due_date=(date.today() - timedelta(days=1)).isoformat())
    a2 = store.automations.add("Chase overdue", "overdue_tasks", "create_delegation",
                               params={"goal": "Review overdue work"})
    now = datetime.now()
    fired = eng.run_due(now)
    ok &= _check("two automations fired", len(fired) == 2, str([f['action'] for f in fired]))
    ok &= _check("daily created a task", any(t.title == "Write journal" for t in store.tasks.list()))
    ok &= _check("overdue created a delegation", len(fired_log) == 1 and len(store.delegations.list()) >= 1)
    # dedup same day
    fired_again = eng.run_due(now)
    ok &= _check("automations don't re-fire same day", len(fired_again) == 0)
    # paused
    eng_paused = AutomationEngine(store, is_paused=lambda: True)
    ok &= _check("paused automation engine is silent", eng_paused.run_due(now) == [])

    # ---- relationship graph + goals ----
    store.memory.upsert_entity("Hetvi", kind="person")
    store.memory.link("Divya", "Hetvi", relation="friend")
    store.memory.link("Divya", "NTIRE", relation="works_on", note="rank 1 LPIPS")
    g = store.memory.graph()
    ok &= _check("graph has nodes", len(g["nodes"]) >= 3, f"{len(g['nodes'])} nodes")
    ok &= _check("graph has the friend edge",
                 any(e["from"] == "Divya" and e["to"] == "Hetvi" and e["relation"] == "friend"
                     for e in g["edges"]))
    proj = store.projects.add("HAFT paper", goal="Submit to NTIRE 2026",
                              milestones=["draft", "experiments", "submit"])
    store.projects.update(proj.id, status="active", milestones=["draft", "experiments", "submit", "camera-ready"])
    got = store.projects.get(proj.id)
    ok &= _check("project/goal persisted with milestones",
                 got is not None and len(got.meta.get("milestones", [])) == 4)

    # ---- encrypted backup / restore ----
    store.tasks.add("BACKUP probe task", priority="high")
    token = backup.export_encrypted(store, "correct horse battery")
    ok &= _check("backup token is non-trivial", isinstance(token, str) and len(token) > 50)
    # wrong passphrase must fail
    bad = False
    try:
        backup.import_encrypted(store, token, "wrong passphrase")
    except Exception:
        bad = True
    ok &= _check("wrong passphrase rejected", bad)
    # restore into a FRESH store
    db2 = DB(tmp / "restore.db"); store2 = Store(db2)
    rrep = backup.import_encrypted(store2, token, "correct horse battery")
    ok &= _check("restore imported tasks", rrep["tasks"] >= 1, str(rrep))
    ok &= _check("restored the probe task",
                 any(t.title == "BACKUP probe task" for t in store2.tasks.list()))
    ok &= _check("restore imported calendar", rrep["calendar"] >= 2)
    ok &= _check("restore imported entities + projects",
                 rrep["entities"] >= 1 and rrep["projects"] >= 1)
    db2.close()

    db.close()
    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
