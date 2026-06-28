"""
core/brain.py
===============================================================================
The unified intelligence layer (Phase 1 + 2 backend spine).

This is the "brain of the brain" the blueprint calls for: instead of intelligence
smeared across ~15 hand-built prompts, everything routes through here.

Components
----------
MemoryEngine   One get_context() over a relevance-ranked slice of semantic facts
               + episodic events + entities + the v1 profile. Plus a capture()
               learning loop so observations flow back into memory.
Orchestrator   One reasoning entry point. classify() decides what a message wants
               (task / note / research / schedule / plan / question); handle()
               executes it against the typed store and returns a structured
               result. Records an episodic event for every handled intent.
build_plan     The continuous, derived Plan surface: day / week / horizon from
               tasks + calendar events (replaces the manual "re-plan" button).
build_briefing The Home morning briefing: top 3, deadlines, what needs you, what
               was handled, and suggested next actions.

Design rule: the LLM is OPTIONAL everywhere. Every path has a deterministic
fallback, so this module runs offline with no API key — and is unit-testable.
Pass an `llm_call(prompt:str)->str` to upgrade routing/answers when available.
===============================================================================
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from . import models
from .store import Store


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall((text or "").lower()) if len(t) > 2}


def _recency_weight(ts: str, half_life_days: float = 14.0) -> float:
    """1.0 for now, decaying with age. Robust to bad/missing timestamps."""
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - when).total_seconds() / 86400.0
        return 0.5 ** (max(age_days, 0.0) / half_life_days)
    except Exception:
        return 0.3


def _parse_due(text: str, today: Optional[date] = None) -> Optional[str]:
    """Deterministic, dependency-free date extraction. Handles ISO dates,
    today/tomorrow, weekday names, and 'in N days'. Returns ISO date or None."""
    today = today or date.today()
    low = (text or "").lower()

    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", low)
    if m:
        return m.group(1)
    if "tomorrow" in low:
        return (today + timedelta(days=1)).isoformat()
    if "today" in low or "tonight" in low:
        return today.isoformat()
    m = re.search(r"\bin (\d{1,3}) days?\b", low)
    if m:
        return (today + timedelta(days=int(m.group(1)))).isoformat()
    weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday",
                "saturday", "sunday"]
    for i, wd in enumerate(weekdays):
        if wd in low:
            delta = (i - today.weekday()) % 7
            delta = delta or 7  # "monday" => next monday, not today
            return (today + timedelta(days=delta)).isoformat()
    return None


def task_urgency(t: models.Task, today: Optional[date] = None) -> float:
    """Higher = more urgent. Combines priority weight and due-date proximity."""
    today = today or date.today()
    score = float(models.Priority.WEIGHT.get(t.priority, 2))
    if t.due_date:
        try:
            due = date.fromisoformat(t.due_date[:10])
            days = (due - today).days
            if days < 0:
                score += 5.0            # overdue dominates
            elif days == 0:
                score += 4.0
            elif days <= 2:
                score += 3.0
            elif days <= 7:
                score += 1.5
            else:
                score += max(0.0, 1.0 - days / 60.0)
        except Exception:
            pass
    return score


# ===========================================================================
# MemoryEngine
# ===========================================================================
class MemoryEngine:
    """Unified, persistent memory: semantic facts + episodic events + entities
    (+ the v1 profile block, if a provider is supplied). Replaces the static
    brain.yaml as the living understanding of the user."""

    def __init__(self, store: Store,
                 profile_provider: Optional[Callable[[], str]] = None) -> None:
        self.store = store
        self._profile_provider = profile_provider

    # -- write (the learning loop) --------------------------------------
    def capture(self, summary: str, *, kind: str = "observation",
                source: str = "agent", importance: float = 0.5,
                entities: Optional[list] = None, **meta) -> models.EpisodicEvent:
        return self.store.episodic.add(
            summary=summary, kind=kind, source=source,
            importance=importance, entities=entities or [], **meta)

    def remember_fact(self, fact: str, category: str = "general",
                      source: str = "observation", confidence: float = 0.8):
        return self.store.memory.add_fact(fact, category=category,
                                          source=source, confidence=confidence)

    def remember_entity(self, name: str, kind: str = "person", **attrs):
        return self.store.memory.upsert_entity(name, kind=kind, attributes=attrs or {})

    # -- read (relevance-ranked retrieval) ------------------------------
    def get_context(self, query: str = "", *, max_facts: int = 8,
                    max_events: int = 8, max_entities: int = 6) -> str:
        """Return a compact, relevance-ranked memory slice for prompt injection."""
        q = _tokens(query)

        def fact_score(f: models.MemoryFact) -> float:
            overlap = len(q & _tokens(f.fact)) if q else 0
            return overlap * 2.0 + float(f.confidence) + _recency_weight(f.created_at) * 0.5

        def event_score(e: models.EpisodicEvent) -> float:
            overlap = len(q & _tokens(e.summary)) if q else 0
            return overlap * 2.0 + float(e.importance) + _recency_weight(e.ts)

        facts = sorted(self.store.memory.facts(limit=200), key=fact_score, reverse=True)[:max_facts]
        events = sorted(self.store.episodic.recent(limit=200), key=event_score, reverse=True)[:max_events]
        entities = self.store.memory.entities()
        if q:
            entities = sorted(
                entities, key=lambda e: len(q & _tokens(e.name)), reverse=True)
        entities = entities[:max_entities]

        out: list[str] = []
        if self._profile_provider:
            try:
                block = self._profile_provider()
                if block and block.strip():
                    out.append(block.strip())
            except Exception:
                pass
        if facts:
            out.append("# Relevant facts I know")
            out.extend(f"- {f.fact}" for f in facts)
        if entities:
            out.append("\n# People / projects")
            out.extend(f"- {e.name} ({e.kind})" for e in entities)
        if events:
            out.append("\n# Recent relevant activity")
            out.extend(f"- [{e.kind}] {e.summary}" for e in events)
        return "\n".join(out).strip() or "(no memory captured yet)"

    def snapshot(self) -> dict[str, Any]:
        return {
            "facts": len(self.store.memory.facts(limit=10000)),
            "events": len(self.store.episodic.recent(limit=10000)),
            "entities": len(self.store.memory.entities()),
        }

    # -- seed from v1 ----------------------------------------------------
    def seed_from_v1(self, v1_memory: dict) -> dict[str, int]:
        """Import the v1 memory.py JSON (profile/contacts/facts) into the typed
        store once. Idempotent via a settings flag."""
        if self.store.settings.get_json("memory_seeded_v1", False):
            return {}
        report = {"facts": 0, "entities": 0}
        prof = v1_memory.get("profile", {})
        for k, v in prof.items():
            if v and not isinstance(v, (list, dict)):
                self.remember_fact(f"{k.replace('_',' ')}: {v}",
                                   category="profile", source="onboarding", confidence=1.0)
                report["facts"] += 1
        for name, info in (v1_memory.get("contacts") or {}).items():
            self.remember_entity(name, kind="person",
                                 relation=(info or {}).get("relation", ""))
            report["entities"] += 1
        for f in (v1_memory.get("facts") or [])[-100:]:
            fact = f.get("fact") if isinstance(f, dict) else str(f)
            if fact:
                self.remember_fact(fact, category="general",
                                   source=(f.get("source", "conversation") if isinstance(f, dict) else "conversation"),
                                   confidence=0.7)
                report["facts"] += 1
        self.store.settings.set_json("memory_seeded_v1", True)
        return report


# ===========================================================================
# Orchestrator
# ===========================================================================
# Intent routes the assistant understands.
ROUTE_TASK_ADD = "task_add"
ROUTE_TASK_DONE = "task_complete"
ROUTE_NOTE = "note"
ROUTE_RESEARCH = "research"
ROUTE_SCHEDULE = "schedule"
ROUTE_PLAN = "plan"
ROUTE_QUESTION = "question"

_TRIGGERS = [
    (ROUTE_TASK_DONE, re.compile(r"\b(mark (?:as )?done|completed?|finished|i did|i've done|tick off)\b", re.I)),
    (ROUTE_RESEARCH, re.compile(r"\b(research|investigate|find out|look up|look into|deep dive|gather info)\b", re.I)),
    (ROUTE_SCHEDULE, re.compile(r"\b(schedule|meeting|appointment|calendar|book|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.I)),
    (ROUTE_PLAN, re.compile(r"\b(what'?s on|my (?:day|week|schedule|plan)|plan my|agenda|what do i have)\b", re.I)),
    (ROUTE_TASK_ADD, re.compile(r"\b(remind me|add (?:a )?task|todo|to-do|i need to|i have to|deadline|due)\b", re.I)),
    (ROUTE_NOTE, re.compile(r"\b(note|idea|jot|remember that|capture|fyi)\b", re.I)),
]


class Orchestrator:
    """One reasoning entry point. Reads memory, decides intent, routes to the
    right store action, and records the outcome to episodic memory."""

    def __init__(self, store: Store, memory: MemoryEngine,
                 llm_call: Optional[Callable[[str], str]] = None) -> None:
        self.store = store
        self.memory = memory
        self.llm_call = llm_call

    # -- routing ---------------------------------------------------------
    def classify(self, text: str) -> str:
        """Deterministic intent routing. (LLM is consulted only as a tie-breaker
        for genuinely ambiguous input, and only if available.)"""
        t = (text or "").strip()
        if not t:
            return ROUTE_QUESTION
        for route, pat in _TRIGGERS:
            if pat.search(t):
                return route
        if t.endswith("?") or re.match(r"^(who|what|when|where|why|how|do|does|is|are|can)\b", t, re.I):
            return ROUTE_QUESTION
        # No trigger and not a question: capture it as a note (safe default).
        return ROUTE_NOTE

    # -- execution -------------------------------------------------------
    def handle(self, text: str) -> dict[str, Any]:
        text = (text or "").strip()
        route = self.classify(text)
        try:
            result = self._dispatch(route, text)
        except Exception as exc:  # never crash the entry point
            result = {"route": route, "ok": False, "message": f"Could not handle that: {exc}"}
        # learning loop: record what the assistant did
        try:
            self.memory.capture(
                f"Handled '{route}' for: {text[:160]}",
                kind="action", source="user", importance=0.4,
                meta={"route": route})
        except Exception:
            pass
        return result

    def _dispatch(self, route: str, text: str) -> dict[str, Any]:
        if route == ROUTE_TASK_ADD:
            return self._do_task_add(text)
        if route == ROUTE_TASK_DONE:
            return self._do_task_done(text)
        if route == ROUTE_RESEARCH:
            return self._do_research(text)
        if route == ROUTE_SCHEDULE:
            return self._do_schedule(text)
        if route == ROUTE_NOTE:
            return self._do_note(text)
        if route == ROUTE_PLAN:
            return {"route": route, "ok": True, "message": "Here is your plan.",
                    "data": build_plan(self.store)}
        return self._do_question(text)

    # -- route implementations ------------------------------------------
    _CLEAN = re.compile(r"^(please\s+|remind me to\s+|remind me\s+|add (?:a )?task[:\s]+|todo[:\s]+|to-do[:\s]+|i need to\s+|i have to\s+|note[:\s]+|idea[:\s]+|research\s+|schedule\s+)", re.I)

    def _title_from(self, text: str) -> str:
        return self._CLEAN.sub("", text).strip().rstrip(".") or text

    def _do_task_add(self, text: str) -> dict[str, Any]:
        due = _parse_due(text)
        priority = "high" if re.search(r"\b(urgent|asap|important|critical)\b", text, re.I) else "medium"
        title = self._title_from(text)
        t = self.store.tasks.add(title, due_date=due, priority=priority)
        return {"route": ROUTE_TASK_ADD, "ok": True,
                "message": f"Added task: {title}" + (f" (due {due})" if due else ""),
                "data": t.to_dict()}

    def _do_task_done(self, text: str) -> dict[str, Any]:
        q = _tokens(text)
        best, best_score = None, 0
        for t in self.store.tasks.active():
            s = len(q & _tokens(t.title))
            if s > best_score:
                best, best_score = t, s
        if best is None:
            return {"route": ROUTE_TASK_DONE, "ok": False,
                    "message": "I couldn't match that to an active task."}
        self.store.tasks.set_status(best.id, models.TaskStatus.DONE)
        return {"route": ROUTE_TASK_DONE, "ok": True,
                "message": f"Marked done: {best.title}", "data": {"id": best.id}}

    def _do_research(self, text: str) -> dict[str, Any]:
        goal = self._title_from(text)
        d = self.store.delegations.create(
            goal=goal, type=models.DelegationType.RESEARCH,
            status=models.DelegationStatus.PENDING)
        return {"route": ROUTE_RESEARCH, "ok": True,
                "message": f"Queued research: {goal}",
                "data": d.to_dict()}

    def _do_schedule(self, text: str) -> dict[str, Any]:
        start = _parse_due(text) or date.today().isoformat()
        title = self._title_from(text)
        ev = self.store.calendar.add(title=title, start=start, source="local")
        return {"route": ROUTE_SCHEDULE, "ok": True,
                "message": f"Scheduled '{title}' on {start}",
                "data": ev.to_dict()}

    def _do_note(self, text: str) -> dict[str, Any]:
        body = self._title_from(text)
        n = self.store.notes.add(body, kind="idea")
        return {"route": ROUTE_NOTE, "ok": True,
                "message": "Captured to your notes.", "data": n.to_dict()}

    def _do_question(self, text: str) -> dict[str, Any]:
        context = self.memory.get_context(text)
        if self.llm_call:
            try:
                prompt = (f"Using only what you know about the user below, answer concisely.\n\n"
                          f"{context}\n\nQuestion: {text}\nAnswer:")
                answer = self.llm_call(prompt)
                return {"route": ROUTE_QUESTION, "ok": True, "message": answer,
                        "data": {"used_memory": True}}
            except Exception:
                pass
        # Deterministic fallback: surface the relevant memory slice.
        return {"route": ROUTE_QUESTION, "ok": True,
                "message": "Here is what I know that's relevant:",
                "data": {"context": context}}


# ===========================================================================
# Plan service (continuous, derived — replaces the manual re-plan button)
# ===========================================================================
def build_plan(store: Store, *, horizon_days: int = 15) -> dict[str, Any]:
    today = date.today()
    tasks = [t for t in store.tasks.list() if t.status != models.TaskStatus.DONE]
    events = store.calendar.list()

    def task_day(t: models.Task) -> Optional[date]:
        if not t.due_date:
            return None
        try:
            return date.fromisoformat(t.due_date[:10])
        except Exception:
            return None

    def ev_day(e: models.CalendarEvent) -> Optional[date]:
        try:
            return date.fromisoformat(e.start[:10])
        except Exception:
            return None

    # DAY: overdue + due today + in-progress, plus today's events
    day_tasks = sorted(
        [t for t in tasks if (task_day(t) and task_day(t) <= today) or t.status == models.TaskStatus.IN_PROGRESS],
        key=lambda t: task_urgency(t, today), reverse=True)
    day_events = [e.to_dict() for e in events if ev_day(e) == today]

    # WEEK: next 7 days, grouped
    week = []
    for i in range(7):
        d = today + timedelta(days=i)
        week.append({
            "date": d.isoformat(),
            "weekday": d.strftime("%a"),
            "tasks": [t.to_dict() for t in tasks if task_day(t) == d],
            "events": [e.to_dict() for e in events if ev_day(e) == d],
        })

    # HORIZON: beyond the week, up to horizon_days; plus undated backlog
    horizon_end = today + timedelta(days=horizon_days)
    horizon = sorted(
        [t for t in tasks if task_day(t) and today + timedelta(days=7) <= task_day(t) <= horizon_end],
        key=lambda t: task_day(t) or today)
    backlog = [t for t in tasks if task_day(t) is None]

    return {
        "generated_at": _now(),
        "today": today.isoformat(),
        "day": {
            "date": today.isoformat(),
            "tasks": [t.to_dict() for t in day_tasks],
            "events": day_events,
        },
        "week": week,
        "horizon": [t.to_dict() for t in horizon],
        "backlog": [t.to_dict() for t in backlog],
        "counts": {
            "active_tasks": len(tasks),
            "events": len(events),
            "overdue": sum(1 for t in tasks if task_day(t) and task_day(t) < today),
        },
    }


# ===========================================================================
# Home morning briefing (the heart of the product)
# ===========================================================================
def _greeting(now: Optional[datetime] = None) -> str:
    h = (now or datetime.now()).hour
    if h < 12:
        return "Good morning"
    if h < 17:
        return "Good afternoon"
    return "Good evening"


def build_briefing(store: Store, memory: Optional[MemoryEngine] = None,
                   *, hitl: Optional[list] = None,
                   name: str = "") -> dict[str, Any]:
    today = date.today()
    today_iso = today.isoformat()
    tasks = store.tasks.list()
    active = [t for t in tasks if t.status != models.TaskStatus.DONE]

    def task_day(t: models.Task) -> Optional[date]:
        try:
            return date.fromisoformat(t.due_date[:10]) if t.due_date else None
        except Exception:
            return None

    ranked = sorted(active, key=lambda t: task_urgency(t, today), reverse=True)
    top_3 = [t.to_dict() for t in ranked[:3]]

    deadlines = sorted(
        [t for t in active if task_day(t) and today <= task_day(t) <= today + timedelta(days=7)],
        key=lambda t: task_day(t) or today)
    overdue = [t for t in active if task_day(t) and task_day(t) < today]

    # what needs you: pending approvals (+ HITL requests passed in by the API)
    pending_approvals = [a.to_dict() for a in store.approvals.pending()]
    needs_you = pending_approvals + list(hitl or [])

    # what was handled: tasks completed today + delegations finished recently.
    # completed_at is a UTC timestamp, so compare against the UTC date (not local).
    today_utc_iso = datetime.now(timezone.utc).date().isoformat()
    handled_tasks = [t.to_dict() for t in tasks
                     if t.completed_at and t.completed_at[:10] in (today_iso, today_utc_iso)]
    done_delegs = [d.to_dict() for d in store.delegations.list(limit=20)
                   if d.status == models.DelegationStatus.DONE]

    # suggested next actions (deterministic heuristics)
    suggestions: list[str] = []
    if overdue:
        suggestions.append(f"Clear {len(overdue)} overdue task(s) — start with '{overdue[0].title}'.")
    if pending_approvals:
        suggestions.append(f"{len(pending_approvals)} action(s) await your approval in the Inbox.")
    running = [d for d in store.delegations.list(limit=20)
               if d.status in (models.DelegationStatus.RUNNING, models.DelegationStatus.PENDING)]
    if running:
        suggestions.append(f"{len(running)} delegation(s) in progress — check Delegations.")
    if not active:
        suggestions.append("No active tasks. A good moment to plan the week.")
    if not suggestions:
        suggestions.append(f"Focus on your top task: '{ranked[0].title}'." if ranked else "Inbox zero. Nice.")

    hour_name = (name or "").strip()
    greeting = f"{_greeting()}" + (f", {hour_name}" if hour_name else "") + "."

    out = {
        "greeting": greeting,
        "date": today_iso,
        "top_3": top_3,
        "deadlines": [t.to_dict() for t in deadlines],
        "overdue": [t.to_dict() for t in overdue],
        "needs_you": needs_you,
        "handled": {"tasks_completed_today": handled_tasks,
                    "delegations_done": done_delegs},
        "suggested_next_actions": suggestions,
        "counts": {
            "active_tasks": len(active),
            "due_this_week": len(deadlines),
            "overdue": len(overdue),
            "needs_you": len(needs_you),
            "completed_today": len(handled_tasks),
        },
    }
    if memory is not None:
        try:
            out["memory"] = memory.snapshot()
        except Exception:
            pass
    return out
