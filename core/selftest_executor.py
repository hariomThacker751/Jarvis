"""
core/selftest_executor.py
===============================================================================
Offline self-test for the delegation executor. No network, no API key, no LLM
(uses agent_core's scripted, deterministic agent).

Verifies:
  1. A pending delegation runs through the agent and lands as 'done'
  2. The agent's steps + final answer are persisted into the delegation
  3. The kill switch leaves a delegation 'pending' (executor stays silent)
  4. A failing agent marks the delegation 'failed'

Run:  python -m core.selftest_executor
===============================================================================
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import agent_core
from agent_core import Agent, _ScriptedLLM

from . import models
from .db import DB
from .store import Store
from .executor import DelegationExecutor


def _check(label: str, cond: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if cond else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    return cond


def run() -> int:
    print("=== AUTONERVE DELEGATION EXECUTOR SELF-TEST (offline) ===")
    tmp = Path(tempfile.mkdtemp(prefix="autonerve_exec_"))
    db = DB(tmp / "e.db")
    store = Store(db)
    events: list = []
    ok = True

    script = [
        {"thought": "compute", "tool": "run_python",
         "args": {"code": "print('SUM', 2 + 2)"}},
        {"thought": "wrap up", "tool": "finish",
         "args": {"answer": "Did the work: SUM 4"}},
    ]

    def factory():
        return Agent(
            llm_call=_ScriptedLLM(list(script)),
            runs_dir=tmp / "runs",
            emit=lambda ch, p: events.append((ch, p)),
            allow_shell=False,
        )

    paused = {"v": False}
    ex = DelegationExecutor(
        store, agent_factory=factory,
        emit=lambda ch, p: events.append((ch, p)),
        is_paused=lambda: paused["v"],
    )

    # ---- 1+2. happy path ----
    d = store.delegations.create("compute a sum", type=models.DelegationType.RESEARCH)
    ex.run(d.id)
    got = store.delegations.get(d.id, with_steps=True)
    ok &= _check("delegation marked done", got.status == "done", got.status)
    ok &= _check("final answer persisted", "Did the work" in got.final_answer, got.final_answer)
    ok &= _check("steps persisted", len(got.steps) == 2, f"{len(got.steps)} steps")
    ok &= _check("first step ran code (SUM 4)",
                 got.steps[0].tool == "run_python" and "SUM 4" in got.steps[0].observation)
    ok &= _check("executor emitted delegation events",
                 any(ch == "delegation" for ch, _ in events))

    # ---- 3. kill switch -> stays pending ----
    paused["v"] = True
    d2 = store.delegations.create("blocked goal")
    res = ex.run(d2.id)
    got2 = store.delegations.get(d2.id, with_steps=True)
    ok &= _check("paused executor returns None", res is None)
    ok &= _check("paused delegation stays pending", got2.status == "pending", got2.status)
    ok &= _check("paused delegation has no steps", len(got2.steps) == 0)
    paused["v"] = False

    # ---- 4. failing agent -> failed ----
    class _BoomAgent:
        def run(self, *a, **k):
            raise RuntimeError("LLM exploded")
    ex_fail = DelegationExecutor(store, agent_factory=lambda: _BoomAgent(),
                                 is_paused=lambda: False)
    d3 = store.delegations.create("will fail")
    ex_fail.run(d3.id)
    got3 = store.delegations.get(d3.id)
    ok &= _check("failed agent marks delegation failed", got3.status == "failed", got3.status)
    ok &= _check("failure captured the error", "exploded" in (got3.error or ""))

    db.close()
    print(f"\nRESULT: {'ALL PASS' if ok else 'FAILURES PRESENT'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
