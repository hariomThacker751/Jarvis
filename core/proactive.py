"""
core/proactive.py
===============================================================================
The Proactive Engine (Phase 3) — the half that turns a tool into an assistant.

v1 was entirely user-initiated: nothing scanned, reminded, or surfaced risk. This
module runs on a cadence (driven by a background scheduler in main.py) and
*proactively* surfaces what matters:

  - deadline reminders   (overdue / due today / due tomorrow)
  - aging approvals      (decisions waiting on you)
  - stale delegations    (handed-off work that's been sitting)
  - follow-ups           (tasks explicitly flagged to follow up on)
  - the morning briefing  (once per day, after a configured hour)

Design rules (same as the rest of the Brain):
  - scan() is PURE + deterministic: given the store state and a clock, it returns
    the candidate notifications. No I/O side effects, trivially unit-testable.
  - run_tick() persists only NEW candidates (dedup_key guards re-surfacing the
    same thing), emits events, and writes an episodic memory entry.
  - the engine is SILENT when the kill switch is engaged (is_paused()).
===============================================================================
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from . import models
from .store import Store


class ProactiveEngine:
    def __init__(
        self,
        store: Store,
        memory: Optional[Any] = None,                 # brain.MemoryEngine (optional)
        emit: Optional[Callable[[str, dict], None]] = None,
        is_paused: Optional[Callable[[], bool]] = None,
        briefing_hour: int = 8,
        stale_delegation_hours: int = 24,
    ) -> None:
        self.store = store
        self.memory = memory
        self._emit = emit or (lambda ch, payload: None)
        self._is_paused = is_paused or (lambda: False)
        self.briefing_hour = briefing_hour
        self.stale_delegation_hours = stale_delegation_hours

    # -- pure analysis ---------------------------------------------------
    def scan(self, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Return candidate notifications for the current state. Pure: no writes."""
        now = now or datetime.now()
        today = now.date()
        today_iso = today.isoformat()
        out: list[dict[str, Any]] = []

        def task_day(t: models.Task) -> Optional[date]:
            try:
                return date.fromisoformat(t.due_date[:10]) if t.due_date else None
            except Exception:
                return None

        active = [t for t in self.store.tasks.list() if t.status != models.TaskStatus.DONE]

        # --- deadline reminders ---
        for t in active:
            d = task_day(t)
            if d is None:
                # follow-ups: tasks explicitly flagged
                blob = f"{t.title} {t.notes}".lower()
                if "follow up" in blob or "follow-up" in blob or "followup" in blob:
                    out.append({
                        "kind": "followup", "priority": "medium",
                        "title": f"Follow up: {t.title}",
                        "body": "This task is flagged for follow-up.",
                        "ref_type": "task", "ref_id": t.id,
                        "dedup_key": f"followup:{t.id}:{today_iso}",
                    })
                continue
            delta = (d - today).days
            if delta < 0:
                out.append({
                    "kind": "reminder", "priority": "high",
                    "title": f"Overdue: {t.title}",
                    "body": f"Was due {t.due_date} ({-delta} day(s) ago).",
                    "ref_type": "task", "ref_id": t.id,
                    "dedup_key": f"overdue:{t.id}:{today_iso}",
                })
            elif delta == 0:
                out.append({
                    "kind": "reminder", "priority": "high",
                    "title": f"Due today: {t.title}",
                    "body": "This is due today.",
                    "ref_type": "task", "ref_id": t.id,
                    "dedup_key": f"due_today:{t.id}:{today_iso}",
                })
            elif delta == 1:
                out.append({
                    "kind": "reminder", "priority": "medium",
                    "title": f"Due tomorrow: {t.title}",
                    "body": f"Due {t.due_date}.",
                    "ref_type": "task", "ref_id": t.id,
                    "dedup_key": f"due_tomorrow:{t.id}:{today_iso}",
                })

        # --- aging approvals (decisions waiting on you) ---
        for a in self.store.approvals.pending():
            out.append({
                "kind": "nudge", "priority": "high",
                "title": f"Awaiting your approval: {a.action}",
                "body": a.question or "A decision is waiting in your Inbox.",
                "ref_type": "approval", "ref_id": a.id,
                "dedup_key": f"approval:{a.id}:{today_iso}",
            })

        # --- stale delegations (handed-off work that's been sitting) ---
        cutoff = now - timedelta(hours=self.stale_delegation_hours)
        for d in self.store.delegations.list(limit=100):
            if d.status not in (models.DelegationStatus.RUNNING,
                                models.DelegationStatus.PENDING):
                continue
            try:
                updated = datetime.fromisoformat((d.updated_at or d.created_at).replace("Z", "+00:00"))
                if updated.tzinfo is not None:
                    updated = updated.replace(tzinfo=None)
            except Exception:
                updated = now
            if updated <= cutoff:
                out.append({
                    "kind": "nudge", "priority": "medium",
                    "title": f"Stalled delegation: {d.goal}",
                    "body": f"No progress in over {self.stale_delegation_hours}h (status: {d.status}).",
                    "ref_type": "delegation", "ref_id": d.id,
                    "dedup_key": f"deleg_stale:{d.id}:{today_iso}",
                })

        return out

    # -- morning briefing ------------------------------------------------
    def _maybe_briefing(self, now: datetime) -> Optional[dict[str, Any]]:
        if now.hour < self.briefing_hour:
            return None
        today_iso = now.date().isoformat()
        key = f"briefing:{today_iso}"
        if self.store.notifications.exists_key(key):
            return None
        # Lazy import avoids any import-order coupling.
        from .brain import build_briefing
        b = build_briefing(self.store)
        c = b.get("counts", {})
        body = (f"{c.get('active_tasks', 0)} active tasks, "
                f"{c.get('due_this_week', 0)} due this week, "
                f"{c.get('overdue', 0)} overdue, "
                f"{c.get('needs_you', 0)} awaiting you.")
        return {
            "kind": "briefing", "priority": "high",
            "title": "Your morning briefing is ready",
            "body": body, "ref_type": "", "ref_id": "",
            "dedup_key": key,
            "meta": {"top_3": b.get("top_3", []),
                     "suggested_next_actions": b.get("suggested_next_actions", [])},
        }

    # -- the cadence entry point ----------------------------------------
    def run_tick(self, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Persist any NEW notifications (deduped) and return them. Silent while
        the kill switch is engaged."""
        if self._is_paused():
            return []
        now = now or datetime.now()

        candidates = self.scan(now)
        briefing = self._maybe_briefing(now)
        if briefing:
            candidates.insert(0, briefing)

        created: list[dict[str, Any]] = []
        for cand in candidates:
            key = cand.get("dedup_key", "")
            if key and self.store.notifications.exists_key(key):
                continue
            meta = cand.get("meta", {})
            n = self.store.notifications.add(
                title=cand["title"], kind=cand.get("kind", "reminder"),
                body=cand.get("body", ""), ref_type=cand.get("ref_type", ""),
                ref_id=cand.get("ref_id", ""), dedup_key=key,
                priority=cand.get("priority", "medium"), **meta)
            created.append(n.to_dict())
            self._emit("notification", n.to_dict())

        if created:
            try:
                if self.memory is not None:
                    self.memory.capture(
                        f"Proactively surfaced {len(created)} item(s): "
                        + ", ".join(c["title"] for c in created[:5]),
                        kind="insight", source="system", importance=0.5)
            except Exception:
                pass
            self._emit("proactive", {"surfaced": len(created)})
        return created
