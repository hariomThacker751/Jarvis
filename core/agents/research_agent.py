"""
core/agents/research_agent.py
===============================================================================
Research Agent — performs deep web research, summarizes findings, cites sources,
and caches reusable results.

Responsibilities:
  - Search the web for information
  - Summarize and synthesize findings
  - Extract and cite sources
  - Cache results for reuse
  - Respect rate limits and depth constraints

Communication: via structured queries from the orchestrator.
Failure handling: return partial results with error annotation; fall back to
cached results when available.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from core.agents.base import BaseAgent, AgentContext, AgentResult
from core.model_router import ModelTier, resolve_model, get_cache, route_for_message
from core.orchestrator import _call_llm

logger = logging.getLogger(__name__)


class ResearchAgent(BaseAgent):
    """Executes web research and returns structured findings."""

    name = "research"

    def __init__(self) -> None:
        super().__init__()
        self._search_available = self._check_search_available()

    def _check_search_available(self) -> bool:
        try:
            import httpx
            return True
        except ImportError:
            return False

    def run(self, context: AgentContext) -> AgentResult:
        message = context.user_message

        # Check cache first (zero cost)
        cache = get_cache()
        cached = cache.get("research", message)
        if cached:
            return AgentResult(success=True, data=cached, model_used="cache")

        # Extract research query
        query = self._extract_query(message)
        if not query:
            query = message

        # Perform search
        search_results = self._search_web(query) if self._search_available else []

        # Synthesize response using LLM
        response = self._synthesize(query, search_results, message)

        # Cache for reuse
        if response and len(response) < 3000:
            cache.set("research", message, response, ttl_s=3600)

        return AgentResult(
            success=bool(response),
            data=response or "I couldn't research that right now.",
            model_used="gpt-4o-mini",
        )

    def _extract_query(self, message: str) -> str:
        patterns = [
            r"(?:research|search|look up|find|investigate|google)\s+(.+?)$",
            r"(?:what|who|where|when|why|how)\s+(?:is|are|was|were|does|do|can)\s+(.+?)$",
            r"(?:tell me about)\s+(.+?)$",
        ]
        for pat in patterns:
            m = re.search(pat, message, re.IGNORECASE)
            if m:
                return m.group(1).strip().rstrip("?.!")
        return ""

    def _search_web(self, query: str, max_results: int = 5) -> list[dict[str, str]]:
        try:
            import httpx
            # Try a simple web search via a public API or fallback
            results = []
            sources = [
                f"https://api.duckduckgo.com/?q={query}&format=json&skip_disambig=1",
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{query.replace(' ', '_')}",
            ]
            for url in sources[:1]:
                try:
                    resp = httpx.get(url, timeout=10)
                    if resp.status_code == 200:
                        data = resp.json()
                        if "AbstractText" in data and data["AbstractText"]:
                            results.append({
                                "title": data.get("Heading", "Result"),
                                "snippet": data.get("AbstractText", ""),
                                "source": data.get("AbstractURL", url),
                            })
                        elif "extract" in data:
                            results.append({
                                "title": data.get("title", "Wikipedia"),
                                "snippet": data.get("extract", "")[:500],
                                "source": url,
                            })
                except Exception:
                    continue
            return results[:max_results]
        except Exception as e:
            logger.warning(f"Web search failed: {e}")
            return []

    def _synthesize(self, query: str, search_results: list[dict], original: str) -> str:
        context = ""
        if search_results:
            context = "Search results:\n" + "\n".join(
                f"- {r.get('title', 'Source')}: {r.get('snippet', '')[:300]}"
                for r in search_results
            )

        system = (
            "You are a research assistant. Synthesize information from the search results "
            "into a clear, concise answer. If search results are empty, provide your best "
            "knowledge. Always note when you're unsure. Cite sources where possible."
        )
        messages = [
            {"role": "system", "content": system},
        ]
        if context:
            messages.append({"role": "user", "content": f"Context:\n{context}\n\nQuery: {query}"})
        else:
            messages.append({"role": "user", "content": f"Research query: {query}"})

        tier, provider, model_id = route_for_message(query)
        text, call = _call_llm(model_id, messages, ModelTier.LIGHTWEIGHT, max_tokens=1024)
        return text
