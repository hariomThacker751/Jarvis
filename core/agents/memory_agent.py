"""
core/agents/memory_agent.py
===============================================================================
Memory Agent — stores, retrieves, validates, updates, and expires long-term
structured memory.

Responsibilities:
  - Store facts, entities, relationships, episodic events
  - Semantic search over memory
  - Knowledge retrieval from internal databases
  - Memory consolidation (dedup, update confidence scores)
  - Memory expiration based on recency and importance

Communication: via structured queries from the orchestrator.
Failure handling: return partial results with error annotation.
"""

from __future__ import annotations

import json
import re
import logging
from typing import Any, Optional

from core.agents.base import BaseAgent, AgentContext, AgentResult
from core.db import get_db

logger = logging.getLogger(__name__)


class MemoryAgent(BaseAgent):
    """Manages all persistent memory — facts, entities, events, knowledge."""

    name = "memory"

    def run(self, context: AgentContext) -> AgentResult:
        message = context.user_message.lower()

        if self._is_store_request(message):
            return self._handle_store(context)
        elif self._is_search_request(message):
            return self._handle_search(context)
        elif self._is_delete_request(message):
            return self._handle_delete(context)
        else:
            return self._handle_recall(context)

    # -- Intent detection (deterministic, no LLM) ------------------------

    def _is_store_request(self, message: str) -> bool:
        patterns = [
            r"\b(remember|save|store|note that|keep in mind|add fact)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    def _is_search_request(self, message: str) -> bool:
        patterns = [
            r"\b(search|find|look up|query|recall.*about)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    def _is_delete_request(self, message: str) -> bool:
        patterns = [
            r"\b(forget|delete|remove|erase|discard)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    # -- Handlers --------------------------------------------------------

    def _handle_store(self, context: AgentContext) -> AgentResult:
        # Extract the fact from the message
        message = context.user_message
        fact = self._extract_fact(message)

        if not fact:
            return AgentResult(
                success=True,
                data="What would you like me to remember?",
            )

        try:
            db = get_db()
            db.execute(
                "INSERT INTO memory_facts (fact, category, source, confidence, created_at) "
                "VALUES (?, ?, ?, ?, datetime('now'))",
                (fact, "general", "conversation", 1.0),
            )
            return AgentResult(
                success=True,
                data=f"Got it. I've stored: {fact}",
                tokens_used=0,
                model_used="deterministic",
            )
        except Exception as e:
            logger.error(f"Memory store failed: {e}")
            return AgentResult(success=False, error=str(e))

    def _handle_recall(self, context: AgentContext) -> AgentResult:
        message = context.user_message
        query = self._extract_query(message)

        try:
            db = get_db()
            if query:
                rows = db.query(
                    "SELECT fact, category, created_at FROM memory_facts "
                    "WHERE fact LIKE ? ORDER BY created_at DESC LIMIT 20",
                    (f"%{query}%",),
                )
            else:
                rows = db.query(
                    "SELECT fact, category, created_at FROM memory_facts "
                    "ORDER BY created_at DESC LIMIT 10"
                )

            if not rows:
                return AgentResult(
                    success=True,
                    data="I don't have any stored information about that yet.",
                    tokens_used=0,
                    model_used="deterministic",
                )

            facts = [f"  • {r['fact']} ({r['category']})" for r in rows]
            response = "Here's what I remember:\n" + "\n".join(facts)
            return AgentResult(success=True, data=response, model_used="deterministic")
        except Exception as e:
            logger.error(f"Memory recall failed: {e}")
            return AgentResult(success=False, error=str(e))

    def _handle_search(self, context: AgentContext) -> AgentResult:
        return self._handle_recall(context)

    def _handle_delete(self, context: AgentContext) -> AgentResult:
        message = context.user_message
        query = self._extract_query(message)

        if not query:
            return AgentResult(success=True, data="What would you like me to forget?")

        try:
            db = get_db()
            db.execute(
                "DELETE FROM memory_facts WHERE fact LIKE ?",
                (f"%{query}%",),
            )
            return AgentResult(
                success=True,
                data=f"I've forgotten anything related to '{query}'.",
                model_used="deterministic",
            )
        except Exception as e:
            logger.error(f"Memory delete failed: {e}")
            return AgentResult(success=False, error=str(e))

    # -- Helpers ---------------------------------------------------------

    def _extract_fact(self, message: str) -> str:
        patterns = [
            r"(?:remember|save|store|note that)\s+(.+?)$",
            r"(?:keep in mind)\s+(.+?)$",
            r"(?:fact:?)\s+(.+?)$",
        ]
        for pat in patterns:
            m = re.search(pat, message, re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip(".!")
        return message

    def _extract_query(self, message: str) -> str:
        patterns = [
            r"(?:about|regarding|related to)\s+(.+?)$",
            r"(?:search|find|look up|recall|forget|delete|remove|erase)\s+(.+?)$",
            r"(?:what do (?:you )?know about)\s+(.+?)$",
        ]
        for pat in patterns:
            m = re.search(pat, message, re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip("?.")
        # If no pattern match, use words after known triggers
        message_lower = message.lower()
        for trigger in ["about ", "regarding ", "know about ", "search ", "find "]:
            if trigger in message_lower:
                idx = message_lower.index(trigger) + len(trigger)
                return message[idx:].strip().rstrip("?.")
        return ""
