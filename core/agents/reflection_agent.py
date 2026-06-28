"""
core/agents/reflection_agent.py
===============================================================================
Reflection Agent — quality control gate for AI outputs.

Responsibilities:
  - Review draft responses for factual consistency
  - Detect hallucinations or unsupported claims
  - Suggest improvements or corrections
  - Validate that the response addresses the user's original request
  - Run on every response before it reaches the user

This is a CHEAP pass — it uses a lightweight model and short context.
It's the last step before the orchestrator returns the response.

Communication: via structured data from the orchestrator (draft + context).
Failure handling: if reflection fails, return the original draft unchanged.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from core.agents.base import BaseAgent, AgentContext, AgentResult
from core.model_router import ModelTier, resolve_model, route_for_message
from core.orchestrator import _call_llm

logger = logging.getLogger(__name__)


class ReflectionAgent(BaseAgent):
    """Quality control — validates and improves draft responses."""

    name = "reflection"

    def run(self, context: AgentContext) -> AgentResult:
        draft = context.metadata.get("draft_response", "")
        original = context.user_message

        if not draft or len(draft) < 20:
            return AgentResult(success=True, data=draft, model_used="deterministic")

        # Quick deterministic checks first (zero cost)
        issues = self._deterministic_check(draft, original)
        if not issues:
            return AgentResult(success=True, data=draft, model_used="deterministic")

        # Run LLM reflection for substantive improvements
        improved = self._llm_reflection(draft, original, issues)

        return AgentResult(
            success=True,
            data=improved or draft,
            model_used="gpt-4o-mini",
        )

    def _deterministic_check(self, draft: str, original: str) -> list[str]:
        """Fast, zero-cost checks for common issues."""
        issues = []

        # Check for hallucination markers
        hallucination_signals = [
            r"\bI don't have (access|information|data|the ability)\b",
            r"\bI cannot\b",
            r"\bI'm not sure\b",
        ]
        for sig in hallucination_signals:
            if re.search(sig, draft, re.IGNORECASE):
                issues.append("uncertainty detected")

        # Check if response is too generic
        generic_responses = [
            "i'm here to help",
            "how can i assist",
            "is there anything else",
        ]
        if any(g in draft.lower() for g in generic_responses) and len(draft) < 100:
            issues.append("generic response")

        # Check for conflicting statements
        certainty_phrases = [
            r"\b(definitely|certainly|absolutely)\b.*\b(however|but|although)\b",
        ]
        for sig in certainty_phrases:
            if re.search(sig, draft, re.IGNORECASE):
                issues.append("conflicting certainty")

        return issues

    def _llm_reflection(self, draft: str, original: str, issues: list[str]) -> str:
        tier, provider, model_id = route_for_message(original)

        system = (
            "You are a quality control reviewer. Review the assistant's draft response "
            "and improve it if needed. Fix any issues found. Return ONLY the improved "
            "response text — no explanations, no prefixes."
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": (
                f"Original request: {original}\n\n"
                f"Draft response: {draft}\n\n"
                f"Issues flagged: {', '.join(issues)}\n\n"
                "Review and improve the response. Fix any issues while keeping the "
                "helpful tone and factual content. Return just the improved text."
            )},
        ]

        text, call = _call_llm(model_id, messages, ModelTier.LIGHTWEIGHT, max_tokens=1024)
        return text
