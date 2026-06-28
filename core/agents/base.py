"""
core/agents/base.py
===============================================================================
Base agent class for the hybrid orchestrator + specialist agent architecture.
Every agent:
  - Has a clear responsibility, inputs, outputs
  - Reports structured results (not raw text) to the orchestrator
  - Can fail gracefully without crashing the system
  - Tracks its own usage (calls, tokens, latency)
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class AgentResult:
    """Structured result every agent returns to the orchestrator."""
    success: bool
    data: Any = None
    error: str = ""
    agent_name: str = ""
    latency_ms: float = 0.0
    model_used: str = ""
    tokens_used: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentContext:
    """Context passed from orchestrator to each agent. Contains only what
    that agent needs — never the full conversation history."""
    user_message: str = ""
    conversation_id: str = ""
    relevant_memory: str = ""
    user_profile: dict[str, Any] = field(default_factory=dict)
    current_tasks: list[dict[str, Any]] = field(default_factory=list)
    current_plan: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseAgent:
    """Abstract base for all specialist agents.

    Subclasses implement `run(context) -> AgentResult`.
    The orchestrator calls `execute(context)` which wraps `run()` with
    timing, error handling, and usage tracking.
    """

    name: str = "base"

    def __init__(self) -> None:
        self.total_calls = 0
        self.total_tokens = 0
        self.total_latency_ms = 0.0
        self.failures = 0

    def execute(self, context: AgentContext) -> AgentResult:
        self.total_calls += 1
        start = time.perf_counter()
        try:
            result = self.run(context)
            elapsed = (time.perf_counter() - start) * 1000
            result.latency_ms = elapsed
            result.agent_name = self.name
            self.total_latency_ms += elapsed
            self.total_tokens += result.tokens_used
            if not result.success:
                self.failures += 1
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000
            self.failures += 1
            self.total_latency_ms += elapsed
            logger.exception(f"[{self.name}] agent failed: {e}")
            return AgentResult(
                success=False,
                error=str(e),
                agent_name=self.name,
                latency_ms=elapsed,
            )

    def run(self, context: AgentContext) -> AgentResult:
        raise NotImplementedError

    def stats(self) -> dict[str, Any]:
        return {
            "agent": self.name,
            "total_calls": self.total_calls,
            "total_tokens": self.total_tokens,
            "total_latency_ms": round(self.total_latency_ms, 1),
            "failures": self.failures,
        }
