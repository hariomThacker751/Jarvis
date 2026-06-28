"""
core/research.py
===============================================================================
Source-grounded research (Phase 4).

A research delegation should not just "answer" — it should search, read multiple
sources, cross-check, and return a brief WITH citations. The agent already has
`web_search` and `http_get` tools; this module supplies the structured operating
instructions that turn a generic ReAct run into a disciplined research pipeline,
plus a deterministic brief assembler for the offline/no-LLM path.

`build_research_extra(goal)` is injected as the agent's `extra` prompt for
delegations of type 'research', so the behavior is grounded and auditable.
===============================================================================
"""
from __future__ import annotations

from typing import Any

RESEARCH_PIPELINE = ("search", "read", "cross-check", "cite")


def build_research_extra(goal: str) -> str:
    """Operating instructions appended to the agent prompt for a research run."""
    return (
        "RESEARCH PROTOCOL — follow these steps in order and do not skip:\n"
        f"1. SEARCH: use web_search to find 3+ independent sources about: {goal}\n"
        "2. READ: use http_get to read the most relevant results (do not rely on snippets).\n"
        "3. CROSS-CHECK: compare sources; note where they agree and disagree.\n"
        "4. CITE: in your final answer, write a short brief (5-8 sentences) and end with a\n"
        "   'Sources:' list of the URLs you actually read. Never state a claim you could not\n"
        "   ground in a source you read. If sources conflict, say so explicitly.\n"
        "Call finish only after you have read and cited real sources."
    )


def assemble_brief(goal: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic brief assembler (used when no LLM is available, or for tests).
    `findings` = [{"source": url, "summary": text}, ...]."""
    sources = [f.get("source", "") for f in findings if f.get("source")]
    points = [f.get("summary", "").strip() for f in findings if f.get("summary")]
    brief = (f"Research brief for: {goal}\n\n"
             + "\n".join(f"- {p}" for p in points if p)
             + ("\n\nSources:\n" + "\n".join(f"- {s}" for s in sources) if sources else ""))
    return {
        "goal": goal,
        "brief": brief.strip(),
        "sources": sources,
        "source_count": len(sources),
        "grounded": len(sources) > 0,
    }
