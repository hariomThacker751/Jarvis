"""
core/bridge.py
===============================================================================
The unified AI interface — the single entry point for ALL user input.

Now powered by the ExecutiveOrchestrator:
  1. Deterministic intent classification (zero cost)
  2. Model router picks cheapest viable path
  3. Specialist agents handle domain work
  4. Reflection agent validates quality
  5. Memory extraction (Phase 2) runs after every response
  6. Conversation management preserved

The bridge is now a thin wrapper: manage conversations, delegate to orchestrator,
and extract rememberable information from every exchange.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


MEMORY_EXTRACTION_PROMPT = """You are a memory extraction engine. Analyze the user's message and extract any rememberable information.

Return a JSON object (ONLY valid JSON, no markdown, no explanation) with this structure:

```json
{
  "items": [
    {
      "content": "The fact to remember (complete sentence)",
      "short_summary": "TL;DR (5-10 words)",
      "category": "personal|goal|project|contact|preference|habit|deadline|meeting|document|knowledge|custom",
      "subcategory": "",
      "tags": ["tag1", "tag2"],
      "importance": 2,
      "confidence": 0.0-1.0,
      "entities": [
        {"name": "Entity Name", "kind": "person|project|org|tool|event"}
      ]
    }
  ]
}
```

Category guidelines:
- personal: identity, bio, contact info
- goal: ambitions, targets, milestones
- project: active work items, startups
- contact: people in user's network (not professional team)
- preference: communication style, likes/dislikes, habits
- habit: daily routines, productivity patterns
- deadline: dates, timelines
- meeting: recurring or one-off events
- document: important files, links, resources
- knowledge: facts, learnings, reference material
- custom: anything that doesn't fit above

Confidence guidelines:
- 0.9-1.0: Explicit statement of identity, clear preference, specific deadline
- 0.7-0.9: Strong implication, repeated topic, clear relationship
- 0.4-0.7: Mentioned but unclear importance, vague statement
- < 0.4: General chat, greetings, pleasantries — skip these

Only extract items with confidence >= 0.4.

Important: Return ONLY a JSON object. No preface, no commentary, no markdown formatting around the JSON."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Message:
    id: str
    role: str
    content: str
    created_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Conversation:
    id: str
    title: str
    messages: list[Message] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "message_count": len(self.messages),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "meta": self.meta,
        }


class Bridge:
    """Thin wrapper: manages conversations, delegates ALL processing to the
    ExecutiveOrchestrator. After response generation, runs memory extraction
    to capture rememberable information, and planning integration to auto-create
    linked projects/tasks/events."""

    def __init__(self, orchestrator: Any, memory_v3: Optional[Any] = None,
                 llm_call: Optional[Callable] = None,
                 memory_planner: Optional[Any] = None) -> None:
        self._orchestrator = orchestrator
        self._memory_v3 = memory_v3
        self._llm_call = llm_call
        self._memory_planner = memory_planner
        self._convos: dict[str, Conversation] = {}

    def process(self, text: str, conversation_id: Optional[str] = None) -> dict[str, Any]:
        conv = self._get_or_create_conversation(conversation_id, text)
        msg_index = len(conv.messages)
        conv.messages.append(Message(
            id=uuid.uuid4().hex[:12],
            role="user",
            content=text,
        ))

        result = self._orchestrator.process(
            message=text,
            conversation_id=conv.id,
            user_profile={},
        )

        conv.messages.append(Message(
            id=uuid.uuid4().hex[:12],
            role="assistant",
            content=result.response,
        ))
        conv.updated_at = _now_iso()

        # Memory extraction (Phase 2)
        memory_ops = self._extract_and_apply(text, conv.id, msg_index)

        return {
            "message": result.response,
            "conversation_id": conv.id,
            "intent": result.intent,
            "path": result.path,
            "tier": result.tier,
            "agent_count": len(result.agents_used),
            "latency_ms": result.latency_ms,
            "cost": result.total_cost,
            "memory_ops": memory_ops,
        }

    def _extract_and_apply(self, user_text: str, conv_id: str,
                           msg_index: int) -> dict[str, Any]:
        """Run memory extraction on user message, save items/suggestions."""
        ops: dict[str, Any] = {
            "saved": [],
            "suggested": [],
            "linked": [],
            "conflicts": [],
        }
        if not self._memory_v3 or not self._llm_call:
            return ops

        try:
            extracted = self._extract_memory(user_text)
        except Exception as e:
            logger.warning("Memory extraction failed: %s", e)
            return ops

        for item_data in extracted.get("items", []):
            confidence = item_data.get("confidence", 0.0)
            content = item_data.get("content", "").strip()
            if not content or confidence < 0.4:
                continue

            entities = item_data.pop("entities", [])

            if confidence >= 0.7:
                item = self._memory_v3.add_item(
                    content=content,
                    category=item_data.get("category", "general"),
                    short_summary=item_data.get("short_summary", ""),
                    subcategory=item_data.get("subcategory", ""),
                    tags=item_data.get("tags", []),
                    importance=item_data.get("importance", 2),
                    confidence=confidence,
                    source="chat",
                    conversation_id=conv_id,
                    message_index=msg_index,
                )
                ops["saved"].append({
                    "id": item.id,
                    "summary": item.short_summary or content[:80],
                    "category": item.category,
                    "action": "created",
                })
                # Link entities
                for ent in entities:
                    name = ent.get("name", "").strip()
                    kind = ent.get("kind", "person")
                    if name:
                        node = self._memory_v3.upsert_entity_node(name, kind)
                        self._memory_v3.link_item_to_entity(item.id, node.id)
                        ops["linked"].append({
                            "type": "entity",
                            "id": node.id,
                            "name": node.name,
                        })
                # Phase 3: Memory → Planning integration
                if self._memory_planner:
                    try:
                        plan_report = self._memory_planner.process(item)
                        for k, v in plan_report.items():
                            if v:
                                ops.setdefault("planned", {})[k] = v
                                ops["linked"].extend(
                                    {"type": k.rstrip("s"), "name": x.get("name", x.get("title", "")), "id": x.get("id", "")}
                                    for x in v
                                )
                    except Exception as e:
                        logger.warning("Memory planning failed: %s", e)
            else:
                suggestion = self._memory_v3.add_suggestion(
                    content=content,
                    short_summary=item_data.get("short_summary", ""),
                    category=item_data.get("category", "general"),
                    reason=f"AI detected from conversation (confidence: {confidence:.0%})",
                    source_type="observation",
                    confidence=confidence,
                    conversation_id=conv_id,
                    message_index=msg_index,
                )
                ops["suggested"].append({
                    "id": suggestion.id,
                    "summary": content[:80],
                    "category": item_data.get("category", "general"),
                })

        return ops

    def _extract_memory(self, text: str) -> dict[str, Any]:
        """Call LLM with extraction prompt and parse structured response."""
        messages = [
            {"role": "system", "content": MEMORY_EXTRACTION_PROMPT},
            {"role": "user", "content": f"Extract rememberable information from this message:\n\n{text}"},
        ]
        raw, _ = self._llm_call(messages, max_tokens=1024, temperature=0.1)
        # Strip markdown fences
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1]
            raw = raw.rsplit("```", 1)[0]
        raw = raw.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("Failed to parse extraction result: %s", raw[:200])
            return {"items": []}

    def _get_or_create_conversation(self, conv_id: Optional[str], text: str) -> Conversation:
        if conv_id and conv_id in self._convos:
            return self._convos[conv_id]
        title = text[:60] + ("..." if len(text) > 60 else "")
        conv = Conversation(
            id=conv_id or uuid.uuid4().hex[:12],
            title=title,
        )
        self._convos[conv.id] = conv
        return conv

    def list_conversations(self) -> list[dict[str, Any]]:
        sorted_convos = sorted(
            self._convos.values(),
            key=lambda c: c.updated_at,
            reverse=True,
        )
        return [c.to_dict() for c in sorted_convos]

    def get_conversation(self, conv_id: str) -> Optional[dict[str, Any]]:
        conv = self._convos.get(conv_id)
        if not conv:
            return None
        return {
            **conv.to_dict(),
            "messages": [m.to_dict() for m in conv.messages],
        }
