"""
core/selftest_brain.py
===============================================================================
Offline self-test for the Phase 1/2 Brain (no network, no API key, no LLM).

Verifies:
  1. Schema for episodic + calendar tables, and their stores round-trip
  2. MemoryEngine: capture, facts, entities, relevance-ranked get_context, seed
  3. Orchestrator: deterministic routing + each route's store side effect
  4. build_plan: day / week / horizon derived from tasks + calendar
  5. build_briefing: top_3, deadlines, needs_you, handled, suggestions

Run:
    python -m core.selftest_brain
===============================================================================
"""
from __future__ import annotations

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from . import models, brain
from .db import DB
from .store import Store


def _check(label: str, cond: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    return cond


def run() -> int:
    print("=== AUTONERVE BRAIN SELF-TEST (Phase 1+2, offline) ===")
    tmp = Path(tempfile.mkdtemp(prefix="autonerve_brain_"))
    db = DB(tmp / "b.db")
    store = Store(db)
    ok = True
    today = date.today()

    # ---- 1. episodic + calendar stores ----
    store.episodic.add("agent read a page about GANs", kind="observation", importance=0.6)
    store.episodic.add("sent whatsapp to Mom", kind="action", importance=0.8)
    ok &= _check("episodic add + recent", len(store.episodic.recent()) == 2)
    ok &= _check("episodic search matches", len(store.episodic.search("GANs")) == 1)
    ev = store.calendar.add("Dentist", start=(today + timedelta(days=1)).isoformat(),
                            location="Clinic")
    ok &= _check("calendar add + get", store.calendar.get(ev.id) is not None)
    ok &= _check("calendar list window",
                 len(store.calendar.list(start_from=today.isoformat())) == 1)

    # ---- 2. MemoryEngine ----
    mem = brain.MemoryEngine(store, profile_provider=lambda: "# Profile\nName: Test User")
    mem.remember_fact("prefers technical, no-emoji writing", category="preference")
    mem.remember_fact("works on computer vision and GANs", category="skill")
    mem.remember_entity("Hetvi", kind="person", relation="friend")
    ctx = mem.get_context("tell me about GANs work")
    ok &= _check("get_context includes profile", "Test User" in ctx)
    ok &= _check("get_context ranks GANs fact in", "GANs" in ctx)
    ok &= _check("get_context includes entity", "Hetvi" in ctx)
    snap = mem.snapshot()
    ok &= _check("snapshot counts", snap["facts"] >= 2 and snap["entities"] >= 1, str(snap))

    # seed_from_v1 idempotent
    rep = mem.seed_from_v1({"profile": {"name": "Divya", "location": "India"},
                            "contacts": {"Mom": {"relation": "family"}},
                            "facts": [{"fact": "likes lofi", "source": "chat"}]})
    ok &= _check("seed_from_v1 imported", rep.get("facts", 0) >= 2 and rep.get("entities", 0) >= 1, str(rep))
    ok &= _check("seed_from_v1 idempotent", mem.seed_from_v1({"profile": {"name": "x"}}) == {})

    # ---- 3. Orchestrator routing + side effects ----
    orch = brain.Orchestrator(store, mem)
    cases = {
        "remind me to submit the ISRO proposal tomorrow": brain.ROUTE_TASK_ADD,
        "research the NTIRE 2026 leaderboard": brain.ROUTE_RESEARCH,
        "schedule a meeting with Hash on friday": brain.ROUTE_SCHEDULE,
        "what's on my week": brain.ROUTE_PLAN,
        "who is Hetvi?": brain.ROUTE_QUESTION,
        "idea: a relationship graph for contacts": brain.ROUTE_NOTE,
    }
    for text, expected in cases.items():
        got = orch.classify(text)
        ok &= _check(f"classify '{text[:32]}...' -> {expected}", got == expected, got)

    tasks_before = len(store.tasks.list())
    r1 = orch.handle("remind me to submit the ISRO proposal tomorrow")
    ok &= _check("task_add created task + due tomorrow",
                 r1["ok"] and len(store.tasks.list()) == tasks_before + 1
                 and r1["data"]["due_date"] == (today + timedelta(days=1)).isoformat(),
                 r1.get("message", ""))

    r2 = orch.handle("research the NTIRE 2026 leaderboard")
    ok &= _check("research created a delegation",
                 r2["ok"] and any(d.type == models.DelegationType.RESEARCH
                                  for d in store.delegations.list()))

    r3 = orch.handle("schedule a sync with Hash on friday")
    ok &= _check("schedule created a calendar event", bool(r3["ok"] and r3["data"]["title"]))

    r4 = orch.handle("idea: build a kill-switch dashboard widget")
    ok &= _check("note captured", r4["ok"] and any(n.body for n in store.notes.list()))

    r5 = orch.handle("what do I know about GANs?")
    ok &= _check("question returns memory context",
                 r5["ok"] and "context" in r5.get("data", {}))

    # mark the ISRO task done by fuzzy match
    r6 = orch.handle("mark done the ISRO proposal")
    ok &= _check("task_complete matched + completed", r6["ok"], r6.get("message", ""))

    # episodic learning loop recorded handled intents
    ok &= _check("orchestrator recorded episodic actions",
                 len(store.episodic.recent(kind="action")) >= 5)

    # ---- 4. build_plan ----
    # add a few dated tasks across the horizon
    store.tasks.add("overdue thing", due_date=(today - timedelta(days=2)).isoformat(), priority="high")
    store.tasks.add("due in 3 days", due_date=(today + timedelta(days=3)).isoformat())
    store.tasks.add("far horizon", due_date=(today + timedelta(days=12)).isoformat())
    store.tasks.add("no date backlog")
    plan = brain.build_plan(store)
    ok &= _check("plan has day/week/horizon/backlog",
                 all(k in plan for k in ("day", "week", "horizon", "backlog")))
    ok &= _check("plan week has 7 days", len(plan["week"]) == 7)
    ok &= _check("plan day includes overdue", any(
        t["title"] == "overdue thing" for t in plan["day"]["tasks"]))
    ok &= _check("plan horizon includes far task", any(
        t["title"] == "far horizon" for t in plan["horizon"]))
    ok &= _check("plan backlog includes undated", any(
        t["title"] == "no date backlog" for t in plan["backlog"]))

    # ---- 5. build_briefing ----
    store.approvals.create(action="Publish post", question="ok?", category="publish")
    brief = brain.build_briefing(store, mem, name="Divya")
    ok &= _check("briefing greeting personalized", "Divya" in brief["greeting"])
    ok &= _check("briefing top_3 <= 3", len(brief["top_3"]) <= 3 and len(brief["top_3"]) > 0)
    ok &= _check("briefing surfaces overdue", brief["counts"]["overdue"] >= 1)
    ok &= _check("briefing needs_you has approval", brief["counts"]["needs_you"] >= 1)
    ok &= _check("briefing handled completed-today",
                 brief["counts"]["completed_today"] >= 1)
    ok &= _check("briefing has suggestions", len(brief["suggested_next_actions"]) >= 1,
                 str(brief["suggested_next_actions"][:2]))
    ok &= _check("briefing includes memory snapshot", "memory" in brief)

    db.close()
    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
