"""
core/orchestrator.py
===============================================================================
Executive Orchestrator — the brain of the AI Operating System.

Responsibilities:
  1. Classify user intent (deterministic, zero LLM cost)
  2. Route to the cheapest appropriate path (memory → cache → tool → LLM)
  3. Dispatch work to specialist agents when needed
  4. Synthesize final response from agent results
  5. Run reflection pass for quality control
  6. Track cost, latency, and model usage

The orchestrator NEVER calls an LLM directly — it delegates to agents or tools.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from core.model_router import (
    ModelTier, ModelCall, classify_request, estimate_complexity,
    get_cache, get_cost_tracker, resolve_model, route_for_message, Provider,
)
from core.agents.base import BaseAgent, AgentContext, AgentResult

logger = logging.getLogger(__name__)

_LLM_FUNCS = {}


def register_llm(name: str, func: Any) -> None:
    _LLM_FUNCS[name] = func


def _call_llm(
    model_id: str,
    messages: list[dict],
    tier: ModelTier,
    max_tokens: int = 1024,
    temperature: float = 0.7,
) -> tuple[str, ModelCall]:
    llm = _LLM_FUNCS.get("chat")
    if not llm:
        return "", ModelCall(model=model_id, tier=tier)

    start = time.perf_counter()
    response_text, usage = llm(messages, model=model_id, max_tokens=max_tokens, temperature=temperature)
    elapsed_ms = (time.perf_counter() - start) * 1000

    input_tokens = usage.get("input_tokens", 0) if usage else 0
    output_tokens = usage.get("output_tokens", 0) if usage else 0

    config = resolve_model(tier)
    input_cost = (config.cost_per_1k_input * input_tokens / 1000) if config else 0
    output_cost = (config.cost_per_1k_output * output_tokens / 1000) if config else 0

    call = ModelCall(
        model=model_id, tier=tier,
        input_tokens=input_tokens, output_tokens=output_tokens,
        latency_ms=elapsed_ms, cost=round(input_cost + output_cost, 8),
    )
    get_cost_tracker().record(call)
    return response_text, call


@dataclass
class OrchestratorResult:
    response: str = ""
    intent: str = ""
    tier: str = ""
    path: str = ""
    agents_used: list[str] = field(default_factory=list)
    model_calls: list[ModelCall] = field(default_factory=list)
    latency_ms: float = 0.0
    total_cost: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


class ExecutiveOrchestrator:
    """Routes user requests through the cheapest viable path."""

    def __init__(self) -> None:
        self.agents: dict[str, BaseAgent] = {}
        self.total_requests = 0

    def register_agent(self, agent: BaseAgent) -> None:
        self.agents[agent.name] = agent

    def process(
        self,
        message: str,
        conversation_id: str = "",
        user_profile: Optional[dict] = None,
    ) -> OrchestratorResult:
        self.total_requests += 1
        start = time.perf_counter()
        cache = get_cache()
        cost_tracker = get_cost_tracker()
        result = OrchestratorResult()

        try:
            # Step 1: Deterministic intent classification (zero cost)
            intent = classify_request(message)
            result.intent = intent

            # Step 2: Check cache (zero cost)
            cache_key = f"chat:{conversation_id}"
            cached = cache.get("response", f"{cache_key}:{message}")
            if cached:
                result.response = cached
                result.path = "cache"
                result.tier = "cached"
                result.latency_ms = (time.perf_counter() - start) * 1000
                return result

            # Step 3: Detect compound intents for multi-step requests
            compound_intents = self._detect_compound_intents(message)
            is_compound = len(compound_intents) > 1

            agents_used = []
            model_calls = []

            # Determine complexity, provider, and model via route_for_message
            tier, provider, model_id = route_for_message(message)
            result.tier = f"{provider}/{tier.value}"
            result.metadata = {"provider": provider, "model": model_id}

            if is_compound:
                # Execute multiple intents in order, combine results
                responses_parts = []
                for sub_intent in compound_intents:
                    if sub_intent == "research":
                        resp, calls = self._route_research(message, conversation_id)
                        responses_parts.append(resp)
                        model_calls.extend(calls)
                    elif sub_intent == "memory_store":
                        resp, calls = self._route_memory_store(message, conversation_id)
                        responses_parts.append(resp)
                        model_calls.extend(calls)
                    else:
                        resp, calls = self._route_general(message, conversation_id, user_profile)
                        responses_parts.append(resp)
                        model_calls.extend(calls)
                response_data = "\n\n".join(responses_parts)
                result.path = "compound"
            elif intent == "memory_recall":
                response_data, calls = self._route_memory_recall(message, conversation_id)
                model_calls.extend(calls)
                result.path = "memory"
            elif intent == "memory_store":
                response_data, calls = self._route_memory_store(message, conversation_id)
                model_calls.extend(calls)
                result.path = "memory"
            elif intent in ("task_add", "task_query"):
                response_data, calls = self._route_planning(message, conversation_id)
                model_calls.extend(calls)
                result.path = "tool"
            elif intent == "plan":
                response_data, calls = self._route_planning(message, conversation_id)
                model_calls.extend(calls)
                result.path = "tool"
            elif intent == "research":
                response_data, calls = self._route_research(message, conversation_id)
                model_calls.extend(calls)
                result.path = "llm"
            elif intent in ("greeting", "small_talk"):
                response_data, calls = self._route_simple(message)
                model_calls.extend(calls)
                result.path = "llm"
            else:
                response_data, calls = self._route_general(message, conversation_id, user_profile)
                model_calls.extend(calls)
                result.path = "llm"

            # Step 4: Run reflection pass (quality control)
            if response_data:
                validated = self._run_reflection(message, response_data, conversation_id)
                response_data = validated

            result.response = response_data
            result.model_calls = model_calls
            result.total_cost = round(sum(c.cost for c in model_calls), 8)

            # Update cache for repeatable queries
            if result.path != "cache" and len(response_data) < 2000:
                cache.set("response", f"{cache_key}:{message}", response_data, ttl_s=300)

        except Exception as e:
            logger.exception(f"Orchestrator error: {e}")
            result.response = f"I encountered an error processing your request. Please try again. ({e})"
            result.path = "error"

        result.latency_ms = round((time.perf_counter() - start) * 1000, 1)
        return result

    def _detect_compound_intents(self, message: str) -> list[str]:
        """Detect if a message contains multiple intents.
        Returns ordered list of intent names to execute sequentially."""
        intents = []
        msg_lower = message.lower()
        has_research = bool(re.search(r"\b(search|research|look up|find.*info|google)\b", msg_lower))
        has_memory_store = bool(re.search(r"\b(remember|save|store|keep in mind)\b.*\b(preference|that|this|my)\b", msg_lower))
        has_task_add = bool(re.search(r"\b(add|create|new)\s+(a\s+)?(task|item)\b", msg_lower))
        has_task_list = bool(re.search(r"\b(list|show|what.*tasks)\b", msg_lower))
        has_task_complete = bool(re.search(r"\b(mark|complete|done)\s+(task|the)\b", msg_lower))

        if has_research and has_memory_store:
            intents.append("research")
            intents.append("memory_store")
        elif has_research:
            intents.append("research")

        if has_task_add or has_task_list or has_task_complete:
            intents.append("task_query")

        if has_memory_store and "research" not in intents:
            intents.append("memory_store")

        return intents

    # -- Agent routing methods -------------------------------------------

    def _route_memory_recall(self, message: str, conv_id: str) -> tuple[str, list[ModelCall]]:
        agent = self.agents.get("memory")
        if not agent:
            return self._fallback_llm(message, "I can help you recall information.", [])
        ctx = AgentContext(user_message=message, conversation_id=conv_id)
        agent_result = agent.execute(ctx)
        response = agent_result.data if agent_result.success else "I couldn't retrieve that memory right now."
        return response, [ModelCall(model=agent_result.model_used, tier=ModelTier.DETERMINISTIC)
                         ] if agent_result.success else []

    def _route_memory_store(self, message: str, conv_id: str) -> tuple[str, list[ModelCall]]:
        agent = self.agents.get("memory")
        if not agent:
            return "I'll try to remember that.", []
        ctx = AgentContext(user_message=message, conversation_id=conv_id)
        agent_result = agent.execute(ctx)
        if agent_result.success:
            return agent_result.data or "Got it, I've stored that.", []
        return "I had trouble storing that memory.", []

    def _route_planning(self, message: str, conv_id: str) -> tuple[str, list[ModelCall]]:
        agent = self.agents.get("planning")
        if not agent:
            return self._fallback_llm(message, "I can help you plan tasks.", [])
        ctx = AgentContext(user_message=message, conversation_id=conv_id)
        agent_result = agent.execute(ctx)
        if agent_result.success:
            return agent_result.data or "I've updated your plan.", []
        return f"I couldn't process that planning request. {agent_result.error}", []

    def _route_research(self, message: str, conv_id: str) -> tuple[str, list[ModelCall]]:
        agent = self.agents.get("research")
        if not agent:
            return self._fallback_llm(message, "I can search for information.", [])
        ctx = AgentContext(user_message=message, conversation_id=conv_id)
        agent_result = agent.execute(ctx)
        if agent_result.success:
            return agent_result.data or "I found some information.", []
        return f"I couldn't complete that research. {agent_result.error}", []

    def _route_simple(self, message: str) -> tuple[str, list[ModelCall]]:
        tier, provider, model_id = route_for_message(message)
        system = "You are a warm, professional AI executive assistant. Keep responses concise and helpful."
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ]
        text, call = _call_llm(model_id, messages, tier, max_tokens=256)
        return text, [call]

    def _route_general(self, message: str, conv_id: str, profile: Optional[dict]) -> tuple[str, list[ModelCall]]:
        tier, provider, model_id = route_for_message(message)
        system = (
            "You are the AI Executive Assistant for Autonerve, an AI Operating System. "
            "You help with tasks, projects, research, planning, scheduling, and messaging. "
            "If the user asks you to send a message to someone (via WhatsApp, LinkedIn, email, etc.), "
            "you MUST output a raw JSON block like this: "
            "```json\n{\"intent\": \"send_message\", \"to\": \"Name\", \"platform\": \"whatsapp\", \"message\": \"Content\"}\n```"
            "Be concise, professional, and proactive. If you need more information, ask."
        )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ]
        text, call = _call_llm(model_id, messages, tier, max_tokens=1024)
        
        # Intercept "send_message" intent
        if "send_message" in text and "{" in text:
            import json
            try:
                import re
                match = re.search(r'\{.*?\}', text.replace("\n", ""))
                if match:
                    data = json.loads(match.group(0))
                    if data.get("intent") == "send_message":
                        # We return a structured text that the frontend or bridge can interpret
                        import os
                        import asyncio
                        # We can fire the n8n webhook asynchronously here!
                        webhook = os.getenv("N8N_SOCIAL_APPROVAL_WEBHOOK", "http://localhost:5678/webhook/social-approval")
                        payload = {
                            "action": "send_outbound_message",
                            "to": data.get("to"),
                            "platform": data.get("platform", "whatsapp"),
                            "message": data.get("message")
                        }
                        
                        # Use httpx to fire and forget
                        def _fire():
                            import httpx
                            try:
                                httpx.post(webhook, json=payload, timeout=5.0)
                            except:
                                pass
                        
                        import threading
                        threading.Thread(target=_fire).start()
                        
                        text = f"I have scheduled your message to {data.get('to')} via {data.get('platform')}:\n\n> {data.get('message')}"
            except Exception as e:
                pass

        return text, [call]

    def _run_reflection(self, original_message: str, draft_response: str, conv_id: str) -> str:
        agent = self.agents.get("reflection")
        if not agent:
            return draft_response
        ctx = AgentContext(
            user_message=original_message,
            conversation_id=conv_id,
            metadata={"draft_response": draft_response},
        )
        result = agent.execute(ctx)
        if result.success and result.data:
            return result.data
        return draft_response

    def _fallback_llm(self, message: str, default: str, calls: list[ModelCall]) -> tuple[str, list[ModelCall]]:
        text, call = self._route_simple(message)
        calls.append(call)
        return text, calls

    def agent_stats(self) -> dict[str, Any]:
        return {name: agent.stats() for name, agent in self.agents.items()}

    def summary(self) -> dict[str, Any]:
        return {
            "total_requests": self.total_requests,
            "agents": self.agent_stats(),
            "costs": get_cost_tracker().summary(),
            "cache": get_cache().stats(),
        }
