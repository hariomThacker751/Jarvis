"""
core/model_router.py
===============================================================================
Intelligent model routing with Groq (primary) and Sarvam AI (Indic).

Rate-limit aware: tracks per-minute and per-day usage, degrades gracefully
when approaching quota boundaries. Falls back to lighter models or alternative
providers automatically.

Current Groq production models (2026):
  - llama-3.1-8b-instant      560 t/s  | 250K TPM / 1K RPM / 131K ctx  | $0.05/$0.08
  - llama-3.3-70b-versatile   280 t/s  | 300K TPM / 1K RPM / 131K ctx  | $0.59/$0.79
  - openai/gpt-oss-20b       1000 t/s  | 250K TPM / 1K RPM / 131K ctx  | $0.075/$0.30
  - openai/gpt-oss-120b       500 t/s  | 250K TPM / 1K RPM / 131K ctx  | $0.15/$0.60

Free tier limits: ~30 RPM / 6,000 TPM / 1,000 RPD (binding constraint)
Developer tier: 250K-300K TPM / 1K RPM

Goal: never return 429 to the user. Degrade model quality before degrading
availability.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import logging
from dataclasses import dataclass, field
from enum import Enum
from threading import Lock
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Model tiers
# ---------------------------------------------------------------------------

class ModelTier(str, Enum):
    DETERMINISTIC = "deterministic"
    EMBEDDING = "embedding"
    LIGHTWEIGHT = "lightweight"
    MEDIUM = "medium"
    HIGH_CAPABILITY = "high_capability"
    SPECIALIZED = "specialized"


class Provider:
    GROQ = "groq"
    SARVAM = "sarvam"
    GEMINI = "gemini"
    FALLBACK = "fallback"


@dataclass
class ModelConfig:
    tier: ModelTier
    provider: str
    model_id: str
    cost_per_1k_input: float = 0.0
    cost_per_1k_output: float = 0.0
    max_tokens: int = 8192
    supports_streaming: bool = True
    supports_tools: bool = True
    rpm_limit: int = 30        # requests per minute (free tier)
    rpd_limit: int = 1000      # requests per day (free tier)
    fallbacks: list[str] = field(default_factory=list)


@dataclass
class ModelCall:
    model: str
    tier: ModelTier
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cost: float = 0.0
    cached: bool = False


# ---------------------------------------------------------------------------
# Rate-limit tracker (per-model, thread-safe)
# ---------------------------------------------------------------------------

class RateLimitTracker:
    """Tracks request volume per model to stay within rate limits.

    Maintains a sliding window for RPM and a daily counter for RPD.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        # model_id -> list of timestamps (for RPM sliding window)
        self._rpm_windows: dict[str, list[float]] = {}
        # model_id -> list of dates (for RPD)
        self._rpd_counts: dict[str, int] = {}
        self._rpd_date: str = ""

    def record_request(self, model_id: str) -> None:
        now = time.time()
        today = time.strftime("%Y-%m-%d")
        with self._lock:
            if today != self._rpd_date:
                self._rpd_counts.clear()
                self._rpd_date = today
            window = self._rpm_windows.setdefault(model_id, [])
            window.append(now)
            self._rpd_counts[model_id] = self._rpd_counts.get(model_id, 0) + 1

    def can_call(self, model_id: str, rpm_limit: int, rpd_limit: int) -> bool:
        """Check if we can make another request without exceeding limits."""
        now = time.time()
        today = time.strftime("%Y-%m-%d")
        with self._lock:
            window = self._rpm_windows.get(model_id, [])
            cutoff = now - 60
            window[:] = [t for t in window if t > cutoff]
            rpm = len(window)
            if rpm >= rpm_limit:
                return False
            if today != self._rpd_date:
                return True
            rpd = self._rpd_counts.get(model_id, 0)
            if rpd >= rpd_limit:
                return False
        return True

    def remaining(self, model_id: str, rpm_limit: int, rpd_limit: int) -> dict[str, int]:
        """Return remaining quota info for logging/headers."""
        now = time.time()
        today = time.strftime("%Y-%m-%d")
        with self._lock:
            window = self._rpm_windows.get(model_id, [])
            cutoff = now - 60
            window[:] = [t for t in window if t > cutoff]
            rpm_used = len(window)
            rpm_remaining = max(0, rpm_limit - rpm_used)
            rpd_used = self._rpd_counts.get(model_id, 0) if today == self._rpd_date else 0
            rpd_remaining = max(0, rpd_limit - rpd_used)
        return {"rpm_remaining": rpm_remaining, "rpd_remaining": rpd_remaining}

    def seconds_until_rpm_slot(self, model_id: str) -> float:
        """How long until the next RPM slot opens up."""
        now = time.time()
        with self._lock:
            window = self._rpm_windows.get(model_id, [])
            if len(window) < 30:
                return 0
            oldest = min(window)
            return max(0, oldest + 60 - now)

    def stats(self) -> dict[str, Any]:
        today = time.strftime("%Y-%m-%d")
        with self._lock:
            result = {}
            for mid in set(list(self._rpm_windows.keys()) + list(self._rpd_counts.keys())):
                result[mid] = {
                    "rpm_window": len(self._rpm_windows.get(mid, [])),
                    "rpd_count": self._rpd_counts.get(mid, 0) if today == self._rpd_date else 0,
                }
            return result


# ---------------------------------------------------------------------------
# Indic language detection
# ---------------------------------------------------------------------------

_INDIC_RANGES = [
    (0x0900, 0x097F), (0x0980, 0x09FF), (0x0A00, 0x0A7F),
    (0x0A80, 0x0AFF), (0x0B00, 0x0B7F), (0x0B80, 0x0BFF),
    (0x0C00, 0x0C7F), (0x0C80, 0x0CFF), (0x0D00, 0x0D7F),
]

_INDIC_KEYWORDS = [
    "namaste", "kaise ho", "kya haal", "theek hoon", "aap kaise",
    "main theek", "accha", "sahi", "dhanyavaad", "shukriya",
    "vanakkam", "namaskaram", "nomoshkar", "sat sri akal",
]


def is_indic_language(text: str) -> bool:
    for ch in text:
        cp = ord(ch)
        for start, end in _INDIC_RANGES:
            if start <= cp <= end:
                return True
    text_lower = text.lower()
    for kw in _INDIC_KEYWORDS:
        if kw in text_lower:
            return True
    return False


# ---------------------------------------------------------------------------
# Intent classification
# ---------------------------------------------------------------------------

_INTENT_PATTERNS: dict[str, list[str]] = {
    "research": [
        r"\b(search|research|look up|find.*(info|about)|google|investigate|gather)\b",
    ],
    "plan": [
        r"\b(plan|schedule|milestone|timeline|roadmap|project plan|sprint)\b",
    ],
    "memory_store": [
        r"\b(remember this|remember that|save this|store that|note that|keep in mind)\b",
        r"\b(remind me to|don't forget|add fact|new fact|fact:)\b",
        r"\b(my\s+\w+\s+is\s+)\b",
        r"\bremember\s+(my|the|that|this)\s+.+\b",
    ],
    "memory_recall": [
        r"\b(what do you know|recall|tell me about|memory)\b",
        r"\b(who am i|facts about me|stored)\b",
        r"\b(what.*remember|what.*know about)\b",
        r"\b(do you remember|can you recall)\b",
    ],
    "task_add": [
        r"\b(add\s+(a\s+)?task|new task|create task|todo|to.?do|add to list)\b",
    ],
    "task_query": [
        r"\b(what.*task|show.*task|list.*task|my tasks|tasks due|overdue)\b",
    ],
    "calendar": [
        r"\b(calendar|event|meeting|schedule|appointment|book|remind me)\b",
    ],
    "greeting": [
        r"\b(hi|hello|hey|good morning|good afternoon|good evening)\b",
        r"\b(नमस्ते|नमस्कार|सत श्री अकाल|वणक्कम|नमस्कारम्)\b",
    ],
    "help": [
        r"\b(help|what can you do|capabilities|commands|guide|how to)\b",
    ],
    "small_talk": [
        r"\b(how are you|what's up|how is it going|nice|thanks|thank you)\b",
    ],
}

_DEFAULT_INTENT = "chat"


def classify_request(message: str) -> str:
    msg_lower = message.lower().strip()
    for intent, patterns in _INTENT_PATTERNS.items():
        for pat in patterns:
            if re.search(pat, msg_lower):
                return intent
    return _DEFAULT_INTENT


# ---------------------------------------------------------------------------
# Complexity estimation
# ---------------------------------------------------------------------------

def estimate_complexity(message: str) -> ModelTier:
    if is_indic_language(message):
        return ModelTier.SPECIALIZED
    msg_lower = message.lower()
    word_count = len(msg_lower.split())
    if word_count < 5:
        return ModelTier.LIGHTWEIGHT
    complex_signals = [
        r"\b(analyze|compare|contrast|evaluate|synthesize|why|how does|explain.*detail)\b",
        r"\b(architecture|design|implement|refactor|optimize|strategy|trade.?off)\b",
        r"\b(code|function|class|algorithm|database|schema|api)\b",
        r"\b(multiple|several|various|comprehensive|thorough)\b",
    ]
    for sig in complex_signals:
        if re.search(sig, msg_lower):
            return ModelTier.HIGH_CAPABILITY
    if word_count > 15:
        return ModelTier.MEDIUM
    return ModelTier.LIGHTWEIGHT


# ---------------------------------------------------------------------------
# Provider preference (env overridable)
# ---------------------------------------------------------------------------

_PRIMARY_PROVIDER: str = os.getenv("AI_PRIMARY_PROVIDER", Provider.GROQ).lower()
_INDIC_PROVIDER: str = os.getenv("AI_INDIC_PROVIDER", Provider.SARVAM).lower()

_GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
_HAS_GROQ: bool = bool(_GROQ_API_KEY)
_GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
_HAS_GEMINI: bool = bool(_GEMINI_API_KEY)


def get_primary_provider() -> str:
    return _PRIMARY_PROVIDER


def get_indic_provider() -> str:
    return _INDIC_PROVIDER


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

class ResponseCache:
    def __init__(self, max_size: int = 500, default_ttl_s: int = 3600) -> None:
        self._cache: dict[str, tuple[float, Any]] = {}
        self._max_size = max_size
        self._default_ttl = default_ttl_s

    def _key(self, namespace: str, query: str) -> str:
        raw = f"{namespace}:{query.strip().lower()}"
        return hashlib.md5(raw.encode()).hexdigest()

    def get(self, namespace: str, query: str) -> Optional[Any]:
        key = self._key(namespace, query)
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.time() > expires_at:
            del self._cache[key]
            return None
        return value

    def set(self, namespace: str, query: str, value: Any, ttl_s: Optional[int] = None) -> None:
        key = self._key(namespace, query)
        expires = time.time() + (ttl_s or self._default_ttl)
        if len(self._cache) >= self._max_size:
            self._evict_one()
        self._cache[key] = (expires, value)

    def _evict_one(self) -> None:
        if not self._cache:
            return
        oldest_key = min(self._cache, key=lambda k: self._cache[k][0])
        del self._cache[oldest_key]

    def clear(self) -> None:
        self._cache.clear()

    def stats(self) -> dict[str, Any]:
        now = time.time()
        valid = sum(1 for v in self._cache.values() if v[0] > now)
        return {"size": len(self._cache), "valid": valid}


# ---------------------------------------------------------------------------
# Model registry — ONLY currently supported Groq production models
# ---------------------------------------------------------------------------

_MODEL_REGISTRY: dict[str, ModelConfig] = {}


def register_model(config: ModelConfig) -> None:
    _MODEL_REGISTRY[config.model_id] = config


def get_model(model_id: str) -> Optional[ModelConfig]:
    return _MODEL_REGISTRY.get(model_id)


def resolve_model(tier: ModelTier, provider: str = "") -> Optional[ModelConfig]:
    if tier == ModelTier.SPECIALIZED:
        candidates = [c for c in _MODEL_REGISTRY.values()
                      if c.tier == tier and c.provider == _INDIC_PROVIDER]
        return candidates[0] if candidates else None
    pref = provider or _PRIMARY_PROVIDER
    candidates = sorted(
        [c for c in _MODEL_REGISTRY.values() if c.tier == tier],
        key=lambda c: 0 if c.provider == pref else 1,
    )
    return candidates[0] if candidates else None


# ---------------------------------------------------------------------------
# REGISTER MODELS — Groq production lineup (2026)
# ---------------------------------------------------------------------------

# Lightweight — fastest, cheapest, for simple tasks
register_model(ModelConfig(
    tier=ModelTier.LIGHTWEIGHT, provider=Provider.GROQ, model_id="llama-3.1-8b-instant",
    cost_per_1k_input=0.00005, cost_per_1k_output=0.00008, max_tokens=8192,
    rpm_limit=30, rpd_limit=1000,
    fallbacks=["llama-3.2-3b-preview", "gpt-4o-mini"],
))

# Medium — balanced quality/speed
register_model(ModelConfig(
    tier=ModelTier.MEDIUM, provider=Provider.GROQ, model_id="openai/gpt-oss-20b",
    cost_per_1k_input=0.000075, cost_per_1k_output=0.00030, max_tokens=8192,
    rpm_limit=30, rpd_limit=1000,
    fallbacks=["llama-3.1-8b-instant", "gpt-4o-mini"],
))

# High-capability — complex reasoning, code, planning
register_model(ModelConfig(
    tier=ModelTier.HIGH_CAPABILITY, provider=Provider.GROQ, model_id="llama-3.3-70b-versatile",
    cost_per_1k_input=0.00059, cost_per_1k_output=0.00079, max_tokens=16384,
    rpm_limit=30, rpd_limit=1000,
    fallbacks=["openai/gpt-oss-20b", "llama-3.1-8b-instant", "gpt-4o"],
))

# Ultra-lightweight emergency fallback
register_model(ModelConfig(
    tier=ModelTier.LIGHTWEIGHT, provider=Provider.GROQ, model_id="llama-3.2-3b-preview",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=4096,
    rpm_limit=30, rpd_limit=1000,
))

# Sarvam AI — Indic language tasks
register_model(ModelConfig(
    tier=ModelTier.SPECIALIZED, provider=Provider.SARVAM, model_id="sarvam-2",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=4096,
    supports_tools=False, rpm_limit=30, rpd_limit=500,
    fallbacks=["sarvam-1", "llama-3.1-8b-instant"],
))

register_model(ModelConfig(
    tier=ModelTier.SPECIALIZED, provider=Provider.SARVAM, model_id="sarvam-1",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=4096,
    supports_tools=False, rpm_limit=30, rpd_limit=500,
    fallbacks=["llama-3.1-8b-instant"],
))

# Gemini models — powerful conversation, multimodal, free tier available
register_model(ModelConfig(
    tier=ModelTier.HIGH_CAPABILITY, provider=Provider.GEMINI, model_id="gemini-2.0-flash",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=16384,
    rpm_limit=30, rpd_limit=1500,
    fallbacks=["gemini-1.5-pro", "llama-3.3-70b-versatile"],
))
register_model(ModelConfig(
    tier=ModelTier.MEDIUM, provider=Provider.GEMINI, model_id="gemini-1.5-flash",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=16384,
    rpm_limit=30, rpd_limit=1500,
    fallbacks=["gemini-2.0-flash", "llama-3.1-8b-instant"],
))
register_model(ModelConfig(
    tier=ModelTier.LIGHTWEIGHT, provider=Provider.GEMINI, model_id="gemini-2.0-flash-lite",
    cost_per_1k_input=0.0, cost_per_1k_output=0.0, max_tokens=8192,
    supports_tools=False, rpm_limit=30, rpd_limit=1500,
    fallbacks=["gemini-1.5-flash", "llama-3.1-8b-instant"],
))

# Fallback models (when Groq rate-limited or unavailable)
register_model(ModelConfig(
    tier=ModelTier.LIGHTWEIGHT, provider=Provider.FALLBACK, model_id="gpt-4o-mini",
    cost_per_1k_input=0.00015, cost_per_1k_output=0.0006, max_tokens=16384,
    rpm_limit=500, rpd_limit=10000,
))
register_model(ModelConfig(
    tier=ModelTier.MEDIUM, provider=Provider.FALLBACK, model_id="gpt-4o",
    cost_per_1k_input=0.0025, cost_per_1k_output=0.01, max_tokens=16384,
    rpm_limit=500, rpd_limit=10000,
))
register_model(ModelConfig(
    tier=ModelTier.HIGH_CAPABILITY, provider=Provider.FALLBACK, model_id="gpt-4o",
    cost_per_1k_input=0.0025, cost_per_1k_output=0.01, max_tokens=16384,
    rpm_limit=500, rpd_limit=10000,
))


# ---------------------------------------------------------------------------
# Rate-limit-aware model routing
# ---------------------------------------------------------------------------

_rate_tracker = RateLimitTracker()


def get_rate_tracker() -> RateLimitTracker:
    return _rate_tracker


def route_for_message(message: str) -> tuple[ModelTier, str, str]:
    """Return (tier, provider, model_id) for a given message.

    Rate-limit aware: if the ideal model is approaching its quota, degrades
    to a lighter model within the same provider before falling back.
    """
    tier = estimate_complexity(message)

    if tier == ModelTier.SPECIALIZED:
        config = resolve_model(tier)
        if config and _rate_tracker.can_call(config.model_id, config.rpm_limit, config.rpd_limit):
            return (tier, config.provider, config.model_id)
        tier = ModelTier.LIGHTWEIGHT

    config = resolve_model(tier)
    if config:
        model_id = _find_available_model(config, tier)
        return (tier, config.provider, model_id)

    for ftier in [ModelTier.MEDIUM, ModelTier.LIGHTWEIGHT, ModelTier.HIGH_CAPABILITY]:
        config = resolve_model(ftier)
        if config:
            model_id = _find_available_model(config, ftier)
            return (ftier, config.provider, model_id)

    return (ModelTier.LIGHTWEIGHT, Provider.GROQ, "llama-3.1-8b-instant")


def _find_available_model(config: ModelConfig, tier: ModelTier) -> str:
    """Walk the model + fallback chain until we find one with quota remaining.
    If none available, returns the original model anyway (the caller will
    handle 429 gracefully with backoff)."""
    candidates = [config] + [get_model(fb) for fb in config.fallbacks if get_model(fb)]
    for cfg in candidates:
        if cfg and _rate_tracker.can_call(cfg.model_id, cfg.rpm_limit, cfg.rpd_limit):
            return cfg.model_id
    return config.model_id


# ---------------------------------------------------------------------------
# Cost tracking
# ---------------------------------------------------------------------------

class CostTracker:
    def __init__(self) -> None:
        self._calls: list[ModelCall] = []

    def record(self, call: ModelCall) -> None:
        self._calls.append(call)

    def summary(self) -> dict[str, Any]:
        total_cost = sum(c.cost for c in self._calls)
        total_input = sum(c.input_tokens for c in self._calls)
        total_output = sum(c.output_tokens for c in self._calls)
        by_model: dict[str, dict] = {}
        for c in self._calls:
            m = by_model.setdefault(c.model, {"calls": 0, "cost": 0.0, "input_tokens": 0, "output_tokens": 0})
            m["calls"] += 1
            m["cost"] += c.cost
            m["input_tokens"] += c.input_tokens
            m["output_tokens"] += c.output_tokens
        return {
            "total_calls": len(self._calls),
            "total_cost": round(total_cost, 6),
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "by_model": by_model,
        }

    def clear(self) -> None:
        self._calls.clear()


# ---------------------------------------------------------------------------
# Singleton instances
# ---------------------------------------------------------------------------

_cache: Optional[ResponseCache] = None
_cost_tracker: Optional[CostTracker] = None


def get_cache() -> ResponseCache:
    global _cache
    if _cache is None:
        _cache = ResponseCache()
    return _cache


def get_cost_tracker() -> CostTracker:
    global _cost_tracker
    if _cost_tracker is None:
        _cost_tracker = CostTracker()
    return _cost_tracker
