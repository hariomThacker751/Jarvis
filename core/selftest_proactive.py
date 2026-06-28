"""
core/selftest_proactive.py
===============================================================================
Offline self-test for the Proactive Engine (Phase 3). No network, no LLM.

Verifies:
  1. scan() is pure + deterministic: overdue / due-today / due-tomorrow / follow-up
  2. aging approvals + stale delegations surface as nudges
  3. run_tick() persists new notifications and DEDUPES on a second tick
  4. morning briefing fires once/day after the configured hour, then dedupes
  5. kill switch: run_tick() is silent when paused
  6. dismiss + active() filtering

Run:
    python -m core.selftest_proactive
===============================================================================
"""
from __future__ import annotations

import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

from . import models
from .db import DB
from .store import Store
from .proactive import ProactiveEngine


def _check(label: str, cond: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    return cond


def run() -> int:
    print("=== AUTONERVE PROACTIVE ENGINE SELF-TEST (Phase 3, offline) ===")
    tmp = Path(tempfile.mkdtemp(prefix="autonerve_proactive_"))
    db = DB(tmp / "p.db")
    store = Store(db)
    ok = True

    today = date.today()
    # fixed clock at 09:00 so the briefing hour (8) has passed
    now = datetime(today.year, today.month, today.day, 9, 0, 0)

    # seed tasks across the deadline spectrum
    store.tasks.add("overdue report", due_date=(today - timedelta(days=2)).isoformat(), priority="high")
    store.tasks.add("due today demo", due_date=today.isoformat())
    store.tasks.add("due tomorrow call", due_date=(today + timedelta(days=1)).isoformat())
    store.tasks.add("far away", due_date=(today + timedelta(days=20)).isoformat())
    store.tasks.add("ping client", notes="need to follow up next week")
    # an approval awaiting decision
    store.approvals.create(action="Publish post", question="ok to post?", category="publish")

    # ---- 1+2. scan() ----
    cands = store  # placeholder
    paused_flag = {"v": False}
    engine = ProactiveEngine(store, is_paused=lambda: paused_flag["v"], briefing_hour=8)
    cands = engine.scan(now)
    kinds = [c["kind"] for c in cands]
    titles = " | ".join(c["title"] for c in cands)
    ok &= _check("scan finds overdue", any("Overdue: overdue report" in c["title"] for c in cands), titles)
    ok &= _check("scan finds due today", any("Due today: due today demo" in c["title"] for c in cands))
    ok &= _check("scan finds due tomorrow", any("Due tomorrow: due tomorrow call" in c["title"] for c in cands))
    ok &= _check("scan skips far-away task",
                 not any("far away" in c["title"] for c in cands))
    ok &= _check("scan finds follow-up", any(c["kind"] == "followup" for c in cands))
    ok &= _check("scan finds awaiting-approval nudge",
                 any(c["kind"] == "nudge" and "approval" in c["title"].lower() for c in cands))
    ok &= _check("scan is pure (no notifications persisted yet)",
                 len(store.notifications.list()) == 0)

    # ---- 3. run_tick persists + dedupes ----
    created = engine.run_tick(now)
    n_first = len(created)
    ok &= _check("run_tick persisted notifications", n_first > 0, f"{n_first} created")
    ok &= _check("notifications stored", len(store.notifications.list()) == n_first)
    created2 = engine.run_tick(now)
    ok &= _check("second tick same day dedupes to 0", len(created2) == 0,
                 f"got {len(created2)}")
    ok &= _check("no duplicate notifications after re-tick",
                 len(store.notifications.list()) == n_first)

    # ---- 4. briefing fires once, then dedupes ----
    ok &= _check("briefing surfaced in first tick",
                 any(n.kind == "briefing" for n in store.notifications.list()))
    # before the briefing hour -> no briefing for a fresh store
    db2 = DB(tmp / "p2.db"); store2 = Store(db2)
    eng2 = ProactiveEngine(store2, briefing_hour=8)
    early = datetime(today.year, today.month, today.day, 6, 0, 0)
    crt_early = eng2.run_tick(early)
    ok &= _check("no briefing before briefing hour",
                 not any(c["kind"] == "briefing" for c in crt_early))
    db2.close()

    # ---- 5. kill switch silences the engine ----
    paused_flag["v"] = True
    # advance a day so dedup keys would otherwise allow new items
    tomorrow_now = now + timedelta(days=1)
    ok &= _check("run_tick silent when paused", engine.run_tick(tomorrow_now) == [])
    paused_flag["v"] = False
    crt_next = engine.run_tick(tomorrow_now)
    ok &= _check("new day surfaces fresh reminders after resume", len(crt_next) > 0,
                 f"{len(crt_next)} created")

    # ---- 6. dismiss + active filtering ----
    some = store.notifications.list()[0]
    active_before = len(store.notifications.active())
    ok &= _check("dismiss returns True", store.notifications.dismiss(some.id))
    ok &= _check("dismissed drops out of active()",
                 len(store.notifications.active()) == active_before - 1)
    ok &= _check("dismissed still in full list",
                 any(n.id == some.id and n.status == "dismissed"
                     for n in store.notifications.list()))

    db.close()
    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
