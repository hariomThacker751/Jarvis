"""
core/executor.py
===============================================================================
Delegation executor — turns a *tracked* delegation into *done work*.

v1's autonomous agent existed but nothing connected it to the delegation
tracker: the Orchestrator and UI only ever created `pending` delegations. This
module runs a delegation through the ReAct agent runtime and streams the result
(steps, final answer, status) back into the typed store.

Dependency-injected on purpose:
  - `agent_factory()` returns a configured agent (duck-typed: it must expose
    `.run(goal, run_id=, extra=) -> run` where `run` has `.steps`, `.status`,
    `.final_answer`, `.error`). main.py injects its real `_make_agent(...)`;
    the self-test injects a scripted, offline agent. So `core/` never imports
    agent_core/langchain and stays unit-testable with no API key.
  - `is_paused()` lets the kill switch halt execution.
  - `emit()` / `memory` are optional hooks for live events + the learning loop.
===============================================================================
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from . import models
from .store import Store

_STATUS_MAP = {
    "done": models.DelegationStatus.DONE,
    "failed": models.DelegationStatus.FAILED,
    "running": models.DelegationStatus.RUNNING,
    "needs_human": models.DelegationStatus.NEEDS_APPROVAL,
    "aborted": models.DelegationStatus.ABORTED,
}


class DelegationExecutor:
    def __init__(
        self,
        store: Store,
        agent_factory: Callable[[], Any],
        *,
        emit: Optional[Callable[[str, dict], None]] = None,
        is_paused: Optional[Callable[[], bool]] = None,
        memory: Optional[Any] = None,
    ) -> None:
        self.store = store
        self.agent_factory = agent_factory
        self._emit = emit or (lambda ch, payload: None)
        self._is_paused = is_paused or (lambda: False)
        self.memory = memory

    def run(self, delegation_id: str, *, extra: str = "", max_steps: int = 30) -> Optional[Any]:
        d = self.store.delegations.get(delegation_id)
        if d is None:
            return None
        if self._is_paused():
            # Leave it pending; the kill switch is on.
            self.store.delegations.update(
                delegation_id, status=models.DelegationStatus.PENDING)
            return None

        self.store.delegations.update(
            delegation_id, status=models.DelegationStatus.RUNNING)
        self._emit("delegation", {"action": "update", "id": delegation_id,
                                  "status": models.DelegationStatus.RUNNING})

        # Source-grounded research: prepend the research protocol to the prompt.
        if d.type == models.DelegationType.RESEARCH:
            try:
                from .research import build_research_extra
                extra = build_research_extra(d.goal) + "\n\n" + (extra or "")
            except Exception:
                pass

        try:
            agent = self.agent_factory()
            run = agent.run(d.goal, run_id=delegation_id, extra=extra, max_steps=max_steps)
        except TypeError:
            # Agent.run may have a slightly different signature; fall back.
            agent = self.agent_factory()
            run = agent.run(d.goal)
        except Exception as exc:
            self.store.delegations.update(
                delegation_id, status=models.DelegationStatus.FAILED, error=str(exc))
            self._emit("delegation", {"action": "update", "id": delegation_id,
                                      "status": models.DelegationStatus.FAILED,
                                      "error": str(exc)})
            return None

        self.persist(delegation_id, run)
        return run

    def resume(self, delegation_id: str, *, extra: str = "", max_steps: int = 30) -> Optional[Any]:
        d = self.store.delegations.get(delegation_id)
        if d is None:
            return None
        if self._is_paused():
            self.store.delegations.update(
                delegation_id, status=models.DelegationStatus.PENDING)
            return None

        self.store.delegations.update(
            delegation_id, status=models.DelegationStatus.RUNNING)
        self._emit("delegation", {"action": "update", "id": delegation_id,
                                  "status": models.DelegationStatus.RUNNING})

        if d.type == models.DelegationType.RESEARCH:
            try:
                from .research import build_research_extra
                extra = build_research_extra(d.goal) + "\n\n" + (extra or "")
            except Exception:
                pass

        try:
            agent = self.agent_factory()
            if hasattr(agent, "resume"):
                try:
                    run = agent.resume(run_id=delegation_id, extra=extra)
                except ValueError:
                    # Run doesn't exist on disk yet, start fresh
                    return self.run(delegation_id, extra=extra, max_steps=max_steps)
            else:
                return self.run(delegation_id, extra=extra, max_steps=max_steps)
        except Exception as exc:
            self.store.delegations.update(
                delegation_id, status=models.DelegationStatus.FAILED, error=str(exc))
            self._emit("delegation", {"action": "update", "id": delegation_id,
                                      "status": models.DelegationStatus.FAILED,
                                      "error": str(exc)})
            return None

        self.persist(delegation_id, run)
        return run

    def persist(self, delegation_id: str, run: Any) -> None:
        """Map a finished agent run (duck-typed) into the delegation record."""
        steps = getattr(run, "steps", []) or []
        for s in steps:
            try:
                self.store.delegations.add_step(
                    delegation_id,
                    n=getattr(s, "n", 0),
                    thought=getattr(s, "thought", "") or "",
                    tool=getattr(s, "tool", "") or "",
                    args=getattr(s, "args", {}) or {},
                    observation=getattr(s, "observation", "") or "",
                    ok=bool(getattr(s, "ok", True)),
                )
            except Exception:
                continue

        raw_status = getattr(run, "status", "done")
        status = _STATUS_MAP.get(raw_status, models.DelegationStatus.DONE)
        final = getattr(run, "final_answer", "") or ""
        error = getattr(run, "error", "") or ""
        self.store.delegations.update(
            delegation_id, status=status, final_answer=final, error=error)

        self._emit("delegation", {"action": "update", "id": delegation_id,
                                  "status": status})
        if self.memory is not None:
            try:
                self.memory.capture(
                    f"Completed delegation ({status}): {final[:160] or error[:160]}",
                    kind="task", source="agent", importance=0.6)
            except Exception:
                pass
