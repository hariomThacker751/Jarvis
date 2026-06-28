"""
core/automation.py
===============================================================================
Automation patterns library (Phase 4) — saved trigger -> action recipes.

Replaces hand-rolled n8n flows for simple loops. The proactive scheduler ticks
this engine; due automations fire their action against the typed store. Pure +
deterministic so it unit-tests offline.

Triggers:   daily | overdue_tasks | pending_approvals | manual
Actions:    add_task | create_delegation | notify
===============================================================================
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Callable, Optional

from . import models
from .store import Store


class AutomationEngine:
    def __init__(self, store: Store, *,
                 on_create_delegation: Optional[Callable[[Any], None]] = None,
                 emit: Optional[Callable[[str, dict], None]] = None,
                 is_paused: Optional[Callable[[], bool]] = None) -> None:
        self.store = store
        self._on_create_delegation = on_create_delegation
        self._emit = emit or (lambda ch, payload: None)
        self._is_paused = is_paused or (lambda: False)

    def _ran_today(self, a: models.Automation, today_iso: str) -> bool:
        return bool(a.last_run and a.last_run.startswith(today_iso))

    def should_fire(self, a: models.Automation, now: datetime) -> bool:
        if not a.enabled or a.trigger == "manual":
            return False
        today_iso = now.date().isoformat()
        if self._ran_today(a, today_iso):
            return False
        if a.trigger == "daily":
            return True
        if a.trigger == "overdue_tasks":
            today = now.date()
            for t in self.store.tasks.active():
                try:
                    if t.due_date and date.fromisoformat(t.due_date[:10]) < today:
                        return True
                except Exception:
                    continue
            return False
        if a.trigger == "pending_approvals":
            return len(self.store.approvals.pending()) > 0
        return False

    def fire(self, a: models.Automation, now: Optional[datetime] = None) -> dict[str, Any]:
        now = now or datetime.now()
        try:
            params = json.loads(a.params) if a.params else {}
        except Exception:
            params = {}
        result: dict[str, Any] = {"automation": a.id, "name": a.name, "action": a.action}
        if a.action == "add_task":
            t = self.store.tasks.add(params.get("title") or a.name,
                                     priority=params.get("priority", "medium"),
                                     due_date=params.get("due_date"))
            result["created"] = {"task": t.id}
        elif a.action == "create_delegation":
            d = self.store.delegations.create(
                goal=params.get("goal") or a.name,
                type=params.get("type", models.DelegationType.GENERAL))
            result["created"] = {"delegation": d.id}
            if self._on_create_delegation:
                try: self._on_create_delegation(d)
                except Exception: pass
        else:  # notify
            n = self.store.notifications.add(
                title=params.get("title") or f"Automation: {a.name}",
                body=params.get("body", ""), kind="nudge",
                dedup_key=f"autom:{a.id}:{now.date().isoformat()}")
            result["created"] = {"notification": n.id}
        self.store.automations.mark_run(a.id, when=now.isoformat())
        self._emit("automation", result)
        return result

    def run_due(self, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        if self._is_paused():
            return []
        now = now or datetime.now()
        fired = []
        for a in self.store.automations.list(enabled_only=True):
            if self.should_fire(a, now):
                fired.append(self.fire(a, now))
        return fired
