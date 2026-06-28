"""
main.py
===============================================================================
Fully autonomous, Human-in-the-Loop (HITL) personal AI agent + web dashboard.

Components
----------
1. Settings / Brain loader      - reads config/personal_brain.yaml and .env
2. EventBus + SSE               - live log/state streaming to the web UI
3. State stores (RUNS, DRAFTS)  - in-memory tracking of job runs and posts
4. HumanResponseBroker          - asyncio bridge between the browser agent and
                                  the human (via n8n/Telegram OR the web UI)
5. browser-use Controller       - custom 'ask_human_for_help' action
6. apply_to_jobs(...)           - autonomous job application pipeline
7. draft_and_post_socials(...)  - draft -> approval -> publish pipeline
8. FastAPI app                  - serves the web UI + REST/SSE API and receives
                                  callbacks from n8n

Run
---
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
    # then open http://localhost:8000

Security note
-------------
n8n callback endpoints (/hitl/response, /social/publish) are protected by a
shared secret in the `X-HITL-Secret` header. The web-UI endpoints under /api/*
are intended for LOCAL use only and are unauthenticated; do not expose this
server publicly without putting it behind your own auth/reverse proxy.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any, AsyncIterator, Optional

import httpx
import yaml
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
# Static UI was served via StaticFiles from web/ but removed — see autonerve-ui/
from pydantic import BaseModel, Field
from tenacity import retry, stop_after_attempt, wait_exponential

# Deterministic, no-LLM browser command engine (stdlib webbrowser + optional
# Playwright). Imported unconditionally because it has zero hard dependencies.
import browser_router

# Media engine (actually plays songs/video) and the long-running autonomous
# tool-using agent core. Both are import-safe with zero hard dependencies.
import media_router
import agent_core
import memory

# browser-use imports are wrapped so the control plane / web UI can still boot
# on machines where a browser is not installed.
try:
    from browser_use import Agent, Controller, ActionResult
    BROWSER_USE_AVAILABLE = True
    _BROWSER_IMPORT_ERROR: Optional[Exception] = None
except Exception as _exc:  # pragma: no cover - optional dependency at runtime
    Agent = Controller = ActionResult = None  # type: ignore
    BROWSER_USE_AVAILABLE = False
    _BROWSER_IMPORT_ERROR = _exc


VOICE_PROVIDER = os.getenv("VOICE_PROVIDER", "sarvam").lower()

load_dotenv()
try:
    from voice_engine import VoiceEngine, SarvamTTS, GoogleTTS, SARVAM_MODELS, SARVAM_VOICES, SARVAM_STYLES
    VOICE_ENGINE = VoiceEngine()
    if VOICE_PROVIDER == "google":
        JARVIS_TTS = GoogleTTS()
        logging.info("Voice provider: Google Cloud TTS")
    else:
        JARVIS_TTS = SarvamTTS()
        logging.info("Voice provider: Sarvam AI TTS")
except Exception as _exc:
    VOICE_ENGINE = None
    JARVIS_TTS = None
    logging.error(f"VoiceEngine import failed: {_exc}")

from core.jarvis import (
    ToolPermissions, VoicePreferences, OnboardingState,
    JarvisStore, DEFAULT_VOICE_PREFERENCES, DEFAULT_TOOL_PERMISSIONS,
    ONBOARDING_STEPS, PermissionDecision, JarvisMessage,
)

# ===========================================================================
# Paths
# ===========================================================================
BASE_DIR = Path(__file__).resolve().parent
BRAIN_PATH = BASE_DIR / "config" / "personal_brain.yaml"
# Static web UI was served from web/ but removed — UI is now the Next.js app in autonerve-ui/
# Defined here (early) because the disk-based LLM cache below references it at
# import time; the data store / DB setup further down reuses the same path.
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


# ===========================================================================
# Settings & Brain
# ===========================================================================

class Settings:
    """Runtime configuration sourced from environment variables."""

    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "groq")  # groq | openai | anthropic | gemini
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o")
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20240620")
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

    # Cheap/fast model for simple tasks (parse, task commands, plan).
    # Falls back to GROQ_MODEL if not set.  Groq free tier supports llama-3.1-8b.
    GROQ_FAST_MODEL: str = os.getenv("GROQ_FAST_MODEL", "llama-3.1-8b-instant")
    OPENAI_FAST_MODEL: str = os.getenv("OPENAI_FAST_MODEL", "gpt-4o-mini")
    ANTHROPIC_FAST_MODEL: str = os.getenv("ANTHROPIC_FAST_MODEL", "claude-3-haiku-20240307")
    GEMINI_FAST_MODEL: str = os.getenv("GEMINI_FAST_MODEL", "gemini-2.0-flash-lite")

    LLM_CACHE_ENABLED: bool = os.getenv("LLM_CACHE_ENABLED", "true").lower() in ("1", "true", "yes")
    LLM_CACHE_TTL_HOURS: int = int(os.getenv("LLM_CACHE_TTL_HOURS", "24"))

    N8N_ASK_HUMAN_WEBHOOK: str = os.getenv(
        "N8N_ASK_HUMAN_WEBHOOK", "http://localhost:5678/webhook/ask-human"
    )
    N8N_SOCIAL_APPROVAL_WEBHOOK: str = os.getenv(
        "N8N_SOCIAL_APPROVAL_WEBHOOK", "http://localhost:5678/webhook/social-approval"
    )

    HITL_WAIT_TIMEOUT_SECONDS: int = int(os.getenv("HITL_WAIT_TIMEOUT_SECONDS", "1800"))
    HITL_SHARED_SECRET: str = os.getenv("HITL_SHARED_SECRET", "")

    SELF_BASE_URL: str = os.getenv("SELF_BASE_URL", "http://localhost:8000")
    # If true, ask_human_for_help still notifies n8n/Telegram. The web UI can
    # always answer regardless of this setting.
    USE_N8N: bool = os.getenv("USE_N8N", "true").lower() in ("1", "true", "yes")

    # Optional bearer token guarding /api/* when set (default off = local only).
    API_TOKEN: str = os.getenv("AUTONERVE_TOKEN", "")


settings = Settings()

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# LLM Response Cache (disk-based, zero dependencies)
# ---------------------------------------------------------------------------
# Caches LLM responses keyed by SHA-256 of the prompt.  Eliminates redundant
# API calls when the user re-submits the same command / topic / text.
# Cache files live in data/llm_cache/ and are pruned by TTL.
# ===========================================================================
import hashlib
import time as _time

_LLM_CACHE_DIR: Path = DATA_DIR / "llm_cache"

def _llm_cache_key(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:24]

def _llm_cache_get(prompt: str) -> Optional[str]:
    if not settings.LLM_CACHE_ENABLED:
        return None
    try:
        fp = _LLM_CACHE_DIR / f"{_llm_cache_key(prompt)}.json"
        if not fp.exists():
            return None
        entry = json.loads(fp.read_text("utf-8"))
        # TTL check
        age_hours = (_time.time() - entry.get("ts", 0)) / 3600
        if age_hours > settings.LLM_CACHE_TTL_HOURS:
            fp.unlink(missing_ok=True)
            return None
        return entry.get("response")
    except Exception:
        return None

def _llm_cache_set(prompt: str, response: str) -> None:
    if not settings.LLM_CACHE_ENABLED:
        return
    try:
        _LLM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        fp = _LLM_CACHE_DIR / f"{_llm_cache_key(prompt)}.json"
        fp.write_text(json.dumps({"response": response, "ts": _time.time()}), "utf-8")
    except Exception:
        pass

def _llm_cache_flush() -> int:
    """Delete all cache files. Returns count deleted."""
    if not _LLM_CACHE_DIR.exists():
        return 0
    count = 0
    for fp in _LLM_CACHE_DIR.glob("*.json"):
        fp.unlink(missing_ok=True)
        count += 1
    return count


# ===========================================================================
# Prompt budgeting
# ---------------------------------------------------------------------------
# The full brain_as_prompt() is ~3,700 chars.  Non-agent endpoints (drafting,
# parsing, task commands, planning) do NOT need the full resume / achievements
# / work authorization section.  Stripping these reduces input tokens by
# ~40-50% per call on the highest-volume endpoints.
# ===========================================================================
def _brain_summary() -> str:
    """Compact identity block for non-agent endpoints. ~800 chars vs ~3,700."""
    b = BRAIN
    identity = b.get("identity", {})
    name = identity.get("full_name", "")
    role = identity.get("role", "")
    company = identity.get("company", {}).get("name", "")
    skills_raw = b.get("skills", {})
    langs = ", ".join(skills_raw.get("programming_languages", []))
    fw = ", ".join(skills_raw.get("frameworks", []))
    domains = ", ".join(b.get("domain_expertise", [])[:5])
    achievements_text = ""
    for a in b.get("achievements", [])[:3]:
        achievements_text += f"- {a.get('title', '')}: {a.get('detail', '')}\n"

    voice = b.get("voice_and_style", {})
    tone = voice.get("tone", "technical and professional")

    return (
        f"Name: {name}. Role: {role} at {company}.\n"
        f"Skills: {langs}, {fw}.\n"
        f"Domains: {domains}.\n"
        f"Achievements:\n{achievements_text}"
        f"Voice: {tone}. No emojis, no hype."
    )


async def cached_llm_invoke(prompt: str, *, llm=None, use_fast: bool = False) -> str:
    """
    Invoke the LLM with caching. Returns the response text.

    - Checks the disk cache first (keyed by prompt hash).
    - If cache miss, calls the LLM and stores the result.
    - If `use_fast=True`, uses the cheap/fast model instead of the main one.
    """
    cached = _llm_cache_get(prompt)
    if cached is not None:
        logger.debug("LLM cache HIT for prompt (first 60 chars): %.60s", prompt)
        return cached

    if llm is None:
        llm = _get_llm(fast=use_fast)

    response = await llm.ainvoke(prompt)
    raw = getattr(response, "content", str(response)).strip()

    _llm_cache_set(prompt, raw)
    logger.debug("LLM cache MISS — invoked %s", llm.__class__.__name__)
    return raw


def load_brain(path: Path = BRAIN_PATH) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Brain file not found at {path}")
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


BRAIN: dict[str, Any] = load_brain()

_VOICE = BRAIN.get("voice_and_style", {})
NO_EMOJI_DIRECTIVE = (
    "STYLE AND CONTENT POLICY (MANDATORY):\n"
    f"- Tone: {_VOICE.get('tone', 'technical and professional')}.\n"
    "- NEVER use emojis, emoticons, or decorative unicode symbols.\n"
    "- Do not use hype language, clickbait, or exclamation marks.\n"
    "- Use precise technical terminology and cite concrete metrics.\n"
)


def brain_as_prompt() -> str:
    return yaml.safe_dump(BRAIN, sort_keys=False, allow_unicode=True)


def _get_system_context() -> str:
    """Real-time context block matching Stonic's IRIS injection style."""
    import psutil
    try:
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        uptime_s = int(time.time() - psutil.boot_time())
        uptime = f"{uptime_s // 86400}d {(uptime_s % 86400) // 3600}h"
    except Exception:
        cpu = 0; mem = type("m", (), {"percent": 0, "total": 0, "available": 0})(); uptime = "N/A"
    user_name = os.getenv("USER", os.getenv("USERNAME", "User"))
    return (
        "# 🌍 REAL-TIME CONTEXT\n"
        f"- User: {user_name}\n"
        f"- OS: {platform.system()} {platform.release()}\n"
        f"- CPU: {cpu}% | RAM: {mem.percent}% ({mem.total // (1024**3)}GB total, {mem.available // (1024**3)}GB free)\n"
        f"- Uptime: {uptime}\n"
        f"- Current Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
        f"- Platform: {platform.machine()}\n"
    )


# ===========================================================================
# SQLite Storage (Hardened with explicit transactions and timeouts)
# ===========================================================================
import json
import sqlite3
import os

DB_PATH = DATA_DIR / "agent.db"

# ---------------------------------------------------------------------------
# v2 core foundation (typed, thread-safe store).
#
# Replaces v1's ad-hoc JSON-blob SQLite tables + the racy module-global lists
# with one locked, typed store. core.DB opens agent.db, retires the v1 blob
# tables to `_legacy_*`, applies the v2 typed schema, and migrate_v1_to_v2()
# copies every v1 row into the typed tables exactly once (idempotent, lossless,
# never deletes v1 data). The v1 `_load_*/_save_*` helpers below are kept as
# thin adapters over this store so every existing endpoint keeps working while
# state becomes durable + consistent.
# ---------------------------------------------------------------------------
from core.db import init_db as _core_init_db
from core.store import Store as _CoreStore
from core.store import MemoryStoreV3 as _MemoryStoreV3
from core import models as _cmodels
from core import migration as _cmigration
from core import permissions as _cperms
from core import audit as _caudit
from core.integrations import IntegrationManager
from core.model_router import route_for_message, get_rate_tracker, get_cost_tracker, get_model, ModelTier, Provider, ModelCall

core_db = _core_init_db(DB_PATH)
try:
    _mig_report = _cmigration.migrate_v1_to_v2(core_db, DATA_DIR)
    if _mig_report:
        print(f"[core] v1->v2 migration moved: {_mig_report}")
except Exception as _mig_exc:  # never block startup on migration
    print(f"[core][migration error] {_mig_exc}")
STORE = _CoreStore(core_db)
MEMORY_V3 = _MemoryStoreV3(core_db)
INTEGRATIONS = IntegrationManager()


# ---- v1 <-> v2 dict adapters ----------------------------------------------
# The UI/JS speaks v1 dict shapes (e.g. a task's title lives under "task").
# These converters keep that contract while the typed store owns persistence.
def _task_to_dict(t: "_cmodels.Task") -> dict:
    return {
        "id": t.id,
        "task": t.title,
        "due_date": t.due_date,
        "priority": t.priority,
        "status": t.status,
        "notes": t.notes or "",
        "created_at": t.created_at,
        "completed_at": t.completed_at,
        "rolled_over": bool((t.meta or {}).get("rolled_over", False)),
    }


def _dict_to_task(d: dict) -> "_cmodels.Task":
    return _cmodels.Task(
        id=d.get("id") or uuid.uuid4().hex[:8],
        title=d.get("task") or d.get("title") or "",
        status=d.get("status", "todo"),
        priority=d.get("priority", "medium"),
        due_date=d.get("due_date"),
        notes=d.get("notes", "") or "",
        created_at=d.get("created_at") or _now_iso(),
        completed_at=d.get("completed_at"),
        meta={"rolled_over": bool(d.get("rolled_over", False))},
    )


_DRAFT_KNOWN = {"id", "topic", "draft_text", "status", "channel",
                "created_at", "updated_at", "error"}


def _draft_to_dict(d: "_cmodels.Draft") -> dict:
    out = {
        "id": d.id, "topic": d.topic, "draft_text": d.draft_text,
        "status": d.status, "channel": d.channel,
        "created_at": d.created_at, "updated_at": d.updated_at,
        "error": d.error,
    }
    out.update(d.meta or {})       # restore any non-column fields
    return out


def _note_to_idea(n: "_cmodels.Note") -> dict:
    tags = [x for x in (n.tags or "").split(",") if x]
    return {"id": n.id, "idea": n.body, "tags": tags, "created_at": n.created_at}


# ---- Kill switch (pause all autonomous activity) --------------------------
def _is_paused() -> bool:
    """True when the operator has paused all autonomous/background activity."""
    try:
        return bool(STORE.settings.get_json("paused", False))
    except Exception:
        return False


def _set_paused(paused: bool) -> None:
    STORE.settings.set_json("paused", bool(paused))
    _caudit.record(
        core_db, actor="user",
        action="system.pause" if paused else "system.resume",
        target="autonerve", outcome="ok",
        detail="kill switch engaged" if paused else "kill switch released",
    )


# ---------------------------------------------------------------------------
# The Brain (Phase 1+2): unified memory + one orchestrator entry point.
# LLM stays optional — the orchestrator has deterministic fallbacks, so this
# works with no API key. `memory` is the v1 profile module (imported above).
# ---------------------------------------------------------------------------
from core import brain as _brain

MEMORY_ENGINE = _brain.MemoryEngine(
    STORE, profile_provider=lambda: memory.get_context_block())


def _orchestrator_llm(prompt: str) -> str:
    """Synchronous LLM bridge for the Orchestrator's answer route. Raises when
    no provider key is configured (or the call fails), so the Orchestrator
    transparently falls back to its deterministic memory-slice answer."""
    llm = _get_llm(fast=True)
    resp = llm.invoke(prompt)
    text = getattr(resp, "content", str(resp))
    if not text or not str(text).strip():
        raise RuntimeError("empty LLM response")
    return str(text)


ORCHESTRATOR = _brain.Orchestrator(STORE, MEMORY_ENGINE, llm_call=_orchestrator_llm)

# Phase 3: the Proactive Engine. Surfaces deadlines/follow-ups/briefings on a
# cadence. Silent while paused (kill switch). emit + is_paused are bound below
# once the event bus exists; the engine itself is constructed here.
from core import proactive as _proactive

PROACTIVE_TICK_SECONDS = int(os.getenv("PROACTIVE_TICK_SECONDS", "600"))
PROACTIVE_BRIEFING_HOUR = int(os.getenv("PROACTIVE_BRIEFING_HOUR", "8"))
PROACTIVE_ENGINE = _proactive.ProactiveEngine(
    STORE, memory=MEMORY_ENGINE,
    emit=lambda ch, payload: event_bus.publish(ch, payload),
    is_paused=_is_paused,
    briefing_hour=PROACTIVE_BRIEFING_HOUR,
)

# Delegation executor: runs a delegation through the real ReAct agent in a
# background thread, persisting steps + status to the store. Built per-call so
# emit/ask_human marshal onto the live event loop (via _make_agent).
from core import executor as _core_executor
from core import automation as _automation

AUTOMATION_ENGINE = _automation.AutomationEngine(
    STORE, emit=lambda ch, payload: event_bus.publish(ch, payload),
    is_paused=_is_paused)


def _spawn_delegation_execution(delegation_id: str, loop: asyncio.AbstractEventLoop,
                                allow_shell: bool = False) -> None:
    def runner():
        ex = _core_executor.DelegationExecutor(
            STORE,
            agent_factory=lambda: _make_agent(loop, allow_shell),
            emit=lambda ch, payload: loop.call_soon_threadsafe(event_bus.publish, ch, payload),
            is_paused=_is_paused,
            memory=MEMORY_ENGINE,
        )
        try:
            ex.resume(delegation_id, extra=memory.get_context_block())
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Delegation %s execution crashed: %s", delegation_id, exc)

    import threading
    threading.Thread(target=runner, name=f"deleg-{delegation_id}", daemon=True).start()

# ---- Tasks ----------------------------------------------------------------
def _load_tasks() -> list[dict]:
    return [_task_to_dict(t) for t in STORE.tasks.list()]

def _save_tasks(tasks: list[dict]) -> None:
    """Persist the full task list to the typed store (the locked v2 DB is the
    single source of truth). Upserts present tasks and prunes the rest, matching
    v1's delete-all-then-write semantics but durably and thread-safely."""
    keep: set[str] = set()
    for d in tasks:
        if not d.get("id"):
            d["id"] = uuid.uuid4().hex[:8]
        STORE.tasks.upsert(_dict_to_task(d))
        keep.add(d["id"])
    for existing in STORE.tasks.list():
        if existing.id not in keep:
            STORE.tasks.delete(existing.id)

# ---- Drafts ---------------------------------------------------------------
def _load_drafts() -> list[dict]:
    return [_draft_to_dict(d) for d in STORE.drafts.list()]

def _save_draft(draft: dict) -> None:
    extra = {k: v for k, v in draft.items() if k not in _DRAFT_KNOWN}
    STORE.drafts.upsert(_cmodels.Draft(
        id=draft.get("id") or uuid.uuid4().hex,
        topic=draft.get("topic", "") or "",
        draft_text=draft.get("draft_text") or draft.get("text", "") or "",
        status=draft.get("status", "drafting"),
        channel=draft.get("channel", "linkedin"),
        created_at=draft.get("created_at") or _now_iso(),
        updated_at=draft.get("updated_at"),
        error=draft.get("error"),
        meta=extra,
    ))

# ---- Ideas (stored as notes of kind='idea') -------------------------------
def _load_ideas() -> list[dict]:
    return [_note_to_idea(n) for n in STORE.notes.list() if n.kind == "idea"]

def _save_idea(idea: dict) -> None:
    # v1 ideas are immutable (no edit path); insert preserving the caller's id.
    iid = idea.get("id") or uuid.uuid4().hex[:8]
    if any(n.id == iid for n in STORE.notes.list()):
        return
    tags = idea.get("tags") or []
    tags_str = ",".join(tags) if isinstance(tags, list) else str(tags)
    STORE.db.execute(
        "INSERT INTO notes (id, body, kind, tags, created_at, meta) VALUES (?, ?, 'idea', ?, ?, '{}')",
        (iid, idea.get("idea", ""), tags_str, idea.get("created_at") or _now_iso()),
    )

def _delete_idea(idea_id: str) -> None:
    STORE.notes.delete(idea_id)

# ---- Tone samples ---------------------------------------------------------
def _load_tone_samples() -> list[str]:
    return STORE.settings.get_tone_samples()

def _save_tone_sample(sample: str) -> bool:
    added, _total = STORE.settings.add_tone_samples([sample])
    return added > 0

def _clear_tone_samples() -> None:
    STORE.settings.clear_tone_samples()

# ---- Plan -----------------------------------------------------------------
def _load_plan() -> dict:
    return STORE.settings.get_json("plan", {}) or {}

def _save_plan(plan: dict) -> None:
    STORE.settings.set_json("plan", plan)

# ---- Browser recents ------------------------------------------------------
BROWSER_RECENTS_LIMIT = 20

def _load_browser_recents() -> list[dict]:
    return [
        {"command": r.command, "action": r.action, "url": r.url,
         "ok": r.ok, "ts": r.ts}
        for r in STORE.browser.list()
    ]

def _add_browser_recent(item: dict) -> None:
    try:
        STORE.browser.add(
            command=item.get("command", ""),
            action=item.get("action", "open"),
            url=item.get("url", ""),
            ok=bool(item.get("ok", True)),
        )
    except Exception:
        pass

def _clear_browser_recents() -> None:
    STORE.browser.clear()


# ===========================================================================
# Event bus (Server-Sent Events) + logging bridge
# ===========================================================================
class EventBus:
    """Fan-out async pub/sub for live UI updates over SSE."""

    def __init__(self, history: int = 300) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._history: deque[dict[str, Any]] = deque(maxlen=history)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def recent(self) -> list[dict[str, Any]]:
        return list(self._history)

    def publish(self, event_type: str, data: Any) -> None:
        event = {"type": event_type, "data": data, "ts": _now_iso()}
        if event_type == "log":
            self._history.append(event)
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:  # slow consumer: drop oldest semantics
                try:
                    q.get_nowait()
                    q.put_nowait(event)
                except Exception:
                    pass
            except Exception:
                pass


event_bus = EventBus()


class SSELogHandler(logging.Handler):
    """Mirror application logs onto the event bus for the live console."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            event_bus.publish(
                "log",
                {"level": record.levelname, "message": record.getMessage()},
            )
        except Exception:
            pass


logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("hitl-agent")
logging.getLogger().addHandler(SSELogHandler())


# ===========================================================================
# State stores (in-memory)
# ===========================================================================
RUNS: dict[str, dict[str, Any]] = {}
DRAFTS: dict[str, dict[str, Any]] = {}


def _deleg_to_run(d: "_cmodels.Delegation") -> dict[str, Any]:
    run = {"id": d.id, "created_at": d.created_at,
           "updated_at": d.updated_at or d.created_at, "status": d.status}
    run.update(d.meta or {})
    return run


def _rehydrate_state() -> None:
    """Load durable runs (job-apply delegations) and drafts from the typed
    store into the in-memory caches so dashboard history survives a restart.
    v1 kept RUNS only in memory and lost them on every restart."""
    try:
        for d in STORE.delegations.list():
            if d.type == _cmodels.DelegationType.APPLY:
                RUNS[d.id] = _deleg_to_run(d)
    except Exception:
        pass
    try:
        for dr in STORE.drafts.list():
            DRAFTS[dr.id] = _draft_to_dict(dr)
    except Exception:
        pass


def _persist_run(run: dict[str, Any]) -> None:
    """Mirror a job-apply run into the durable delegations table."""
    rid = run["id"]
    meta = {k: v for k, v in run.items()
            if k not in ("id", "created_at", "updated_at")}
    try:
        if STORE.delegations.get(rid) is None:
            STORE.db.execute(
                "INSERT INTO delegations (id, goal, type, status, final_answer, "
                "error, created_at, updated_at, meta) VALUES (?, ?, ?, ?, '', '', ?, ?, ?)",
                (rid, meta.get("target_role") or "job application",
                 _cmodels.DelegationType.APPLY, run.get("status", "pending"),
                 run.get("created_at") or _now_iso(),
                 run.get("updated_at") or _now_iso(),
                 json.dumps(meta, default=str)),
            )
        else:
            STORE.db.execute(
                "UPDATE delegations SET status=?, updated_at=?, meta=? WHERE id=?",
                (run.get("status", "pending"), run.get("updated_at") or _now_iso(),
                 json.dumps(meta, default=str), rid),
            )
    except Exception:
        pass


def _record_run(run_id: str, **fields: Any) -> dict[str, Any]:
    run = RUNS.setdefault(run_id, {"id": run_id, "created_at": _now_iso()})
    run.update(fields)
    run["updated_at"] = _now_iso()
    _persist_run(run)
    event_bus.publish("run", run)
    return run


def _record_draft(draft_id: str, **fields: Any) -> dict[str, Any]:
    draft = DRAFTS.setdefault(draft_id, {"id": draft_id, "created_at": _now_iso()})
    draft.update(fields)
    draft["updated_at"] = _now_iso()
    event_bus.publish("draft", draft)
    try:
        _save_draft(draft)
    except Exception:
        pass
    return draft


# ===========================================================================
# Human Response Broker (tracks metadata for the UI)
# ===========================================================================
class HumanResponseBroker:
    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Future[str]] = {}
        self._meta: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def open_request(self, meta: dict[str, Any]) -> tuple[str, asyncio.Future[str]]:
        request_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        async with self._lock:
            self._pending[request_id] = future
            self._meta[request_id] = {
                "request_id": request_id,
                "status": "pending",
                "created_at": _now_iso(),
                **meta,
            }
        logger.info("Opened HITL request %s (%s)", request_id, meta.get("category"))
        event_bus.publish("hitl", self._meta[request_id])
        return request_id, future

    async def resolve(self, request_id: str, answer: str) -> bool:
        async with self._lock:
            future = self._pending.pop(request_id, None)
            meta = self._meta.get(request_id)
        if future is None:
            logger.warning("No pending HITL request for id %s", request_id)
            return False
        if not future.done():
            future.set_result(answer)
            if meta:
                meta.update(status="answered", answer=answer, answered_at=_now_iso())
                event_bus.publish("hitl", meta)
            logger.info("Resolved HITL request %s", request_id)
            return True
        return False

    async def cancel(self, request_id: str, reason: str = "cancelled") -> None:
        async with self._lock:
            future = self._pending.pop(request_id, None)
            meta = self._meta.get(request_id)
        if future and not future.done():
            future.cancel()
        if meta:
            meta.update(status=reason, answered_at=_now_iso())
            event_bus.publish("hitl", meta)

    def list_all(self) -> list[dict[str, Any]]:
        return list(self._meta.values())


class ApprovalBroker:
    """Future-based bridge so the agent thread can PAUSE on an ASK action until
    you approve or reject it in the Inbox. Mirrors HumanResponseBroker but the
    resolution is a boolean decision rather than free text."""

    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Future] = {}
        self._lock = asyncio.Lock()

    async def open(self, approval_id: str) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        async with self._lock:
            self._pending[approval_id] = fut
        return fut

    async def resolve(self, approval_id: str, approved: bool) -> bool:
        async with self._lock:
            fut = self._pending.pop(approval_id, None)
        if fut is not None and not fut.done():
            fut.set_result(bool(approved))
            return True
        return False


broker = HumanResponseBroker()
approval_broker = ApprovalBroker()


# ===========================================================================
# n8n outbound helper
# ===========================================================================
@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def post_to_n8n(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        try:
            return resp.json()
        except Exception:
            return {"status_code": resp.status_code, "text": resp.text}


# ===========================================================================
# browser-use Controller + custom HITL action
# ===========================================================================
class AskHumanSchema(BaseModel):
    question: str = Field(..., description="The exact question or info needed.")
    context: str = Field(default="", description="Why the agent is blocked.")
    category: str = Field(
        default="general",
        description="captcha, two_factor, missing_resume_field, ambiguous_field, general.",
    )


def build_controller() -> "Controller":
    if not BROWSER_USE_AVAILABLE:
        raise RuntimeError(
            f"browser-use is not available: {_BROWSER_IMPORT_ERROR!r}. "
            "Install requirements and run `playwright install chromium`."
        )

    controller = Controller()

    @controller.action("ask_human_for_help", param_model=AskHumanSchema)
    async def ask_human_for_help(params: AskHumanSchema) -> ActionResult:
        request_id, future = await broker.open_request(
            {
                "question": params.question,
                "context": params.context,
                "category": params.category,
            }
        )

        if settings.USE_N8N:
            payload = {
                "request_id": request_id,
                "question": params.question,
                "context": params.context,
                "category": params.category,
                "callback_url": f"{settings.SELF_BASE_URL}/hitl/response",
                "shared_secret": settings.HITL_SHARED_SECRET,
            }
            try:
                await post_to_n8n(settings.N8N_ASK_HUMAN_WEBHOOK, payload)
                logger.info("Sent HITL question to n8n (request_id=%s)", request_id)
            except Exception as exc:
                # Non-fatal: the web UI can still answer the question.
                logger.warning(
                    "Could not reach n8n for request %s (%s). "
                    "Awaiting an answer from the web UI instead.",
                    request_id,
                    exc,
                )

        try:
            answer = await asyncio.wait_for(
                future, timeout=settings.HITL_WAIT_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            await broker.cancel(request_id, reason="timeout")
            msg = "No human response within the timeout window. Skipping if possible."
            logger.warning("HITL request %s timed out", request_id)
            return ActionResult(extracted_content=msg, error=msg)

        logger.info("Resuming agent with human answer (request_id=%s)", request_id)
        return ActionResult(
            extracted_content=f"Human operator answered: {answer}",
            include_in_memory=True,
        )

    return controller


# ===========================================================================
# LLM factory (memoized — one client per provider+model combo)
# ===========================================================================
_LLM_CACHE_INSTANCES: dict[str, Any] = {}

def _get_llm(fast: bool = False) -> Any:
    """
    Return a memoized LLM client. `fast=True` returns the cheap/fast model.
    Avoids creating a new HTTP client on every call.
    """
    provider = settings.LLM_PROVIDER
    if fast:
        key = f"{provider}:fast"
        if key in _LLM_CACHE_INSTANCES:
            return _LLM_CACHE_INSTANCES[key]
    else:
        key = f"{provider}:main"
        if key in _LLM_CACHE_INSTANCES:
            return _LLM_CACHE_INSTANCES[key]

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic
        model = settings.ANTHROPIC_FAST_MODEL if fast else settings.ANTHROPIC_MODEL
        llm = ChatAnthropic(model=model, temperature=0.2)
    elif provider == "groq":
        from langchain_groq import ChatGroq
        model = settings.GROQ_FAST_MODEL if fast else settings.GROQ_MODEL
        llm = ChatGroq(model=model, api_key=settings.GROQ_API_KEY or None, temperature=0.2)
    elif provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        model = settings.GEMINI_FAST_MODEL if fast else settings.GEMINI_MODEL
        llm = ChatGoogleGenerativeAI(model=model, api_key=settings.GEMINI_API_KEY or None, temperature=0.2)
    else:
        from langchain_openai import ChatOpenAI
        model = settings.OPENAI_FAST_MODEL if fast else settings.OPENAI_MODEL
        llm = ChatOpenAI(model=model, temperature=0.2)

    _LLM_CACHE_INSTANCES[key] = llm
    return llm


def build_llm():
    """Backward-compatible alias for the main (non-fast) model."""
    return _get_llm(fast=False)


def _agent_llm_call(messages: list[dict[str, Any]]) -> str:
    """
    Adapter so agent_core's loop can drive the existing LLM. Converts the
    role-tagged transcript into LangChain messages and returns the raw text.
    """
    from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

    model = _get_llm(fast=False)
    lc_messages: list[Any] = []
    for m in messages:
        role = m.get("role")
        content = m.get("content", "")
        if role == "system":
            lc_messages.append(SystemMessage(content=content))
        elif role == "assistant":
            lc_messages.append(AIMessage(content=content))
        else:
            lc_messages.append(HumanMessage(content=content))
    resp = model.invoke(lc_messages)
    return getattr(resp, "content", str(resp))


# ===========================================================================
# PHASE 3: Autonomous Job Applier
# ===========================================================================
async def apply_to_jobs(run_id: str, target_role: str, locations: list[str]) -> None:
    _record_run(run_id, type="job_apply", target_role=target_role,
                locations=locations, status="running")
    try:
        if not BROWSER_USE_AVAILABLE:
            raise RuntimeError("browser-use is not installed; cannot run the job applier.")

        controller = build_controller()
        llm = build_llm()
        locations_str = ", ".join(locations) if locations else "any location"

        task = f"""
You are an autonomous job-application assistant acting on behalf of the user.

USER PROFILE (the "Brain"):
---------------------------
{brain_as_prompt()}

{NO_EMOJI_DIRECTIVE}

OBJECTIVE:
1. Navigate to LinkedIn Jobs (https://www.linkedin.com/jobs) or Indeed.
2. Search for the role "{target_role}" in these locations: {locations_str}.
3. Open promising postings and read the application requirements carefully.
4. For each application field:
   - If the answer is in the Brain (skills, achievements, years of experience,
     education, Autonerve and Deep Learning / Computer Vision experience), fill
     it in accurately and map the user's DL / GAN / HAFT / Autonerve experience.
   - If a field requires info NOT in the Brain (e.g. "Do you have 5 years of
     Swift experience?", work authorization, expected compensation, notice
     period), you MUST call 'ask_human_for_help' with the exact question. Do
     NOT guess or fabricate.
   - On a captcha or 2FA prompt, call 'ask_human_for_help' (category captcha /
     two_factor).
5. Submit only when all required fields are correct.
6. Report which jobs you applied to and which you skipped and why.

Never invent qualifications the user does not have.
"""
        agent = Agent(task=task, llm=llm, controller=controller)
        logger.info("Starting job applier run %s for role=%r", run_id, target_role)
        history = await agent.run()
        result = (
            str(history.final_result())
            if hasattr(history, "final_result")
            else str(history)
        )
        _record_run(run_id, status="completed", result=result)
        logger.info("Job applier run %s completed", run_id)
    except Exception as exc:
        logger.exception("Job applier run %s failed", run_id)
        _record_run(run_id, status="failed", error=str(exc))


# ===========================================================================
# PHASE 4: Social Media Approval Pipeline
# ===========================================================================
async def draft_and_post_socials(draft_id: str, topic: str) -> dict[str, Any]:
    _record_draft(draft_id, topic=topic, status="drafting")
    try:
        llm = build_llm()
        draft_prompt = (
            "You are the user's technical writing assistant.\n\n"
            f"USER PROFILE (the Brain):\n{brain_as_prompt()}\n\n"
            f"{NO_EMOJI_DIRECTIVE}\n"
            f'TASK: Write a single LinkedIn post about: "{topic}"\n\n'
            "Requirements:\n"
            "- 120 to 220 words.\n"
            "- Strictly academic and technical voice.\n"
            "- Ground it in the user's real expertise (Deep Learning, GANs, HAFT, "
            "computer vision, Autonerve automation) and cite concrete metrics where "
            "genuinely relevant (Pixify 99.5% accuracy, NTIRE 2026 Rank 1 LPIPS).\n"
            "- Absolutely no emojis, hashtag spam, or hype.\n"
            "- Return ONLY the post text."
        )
        response = await llm.ainvoke(draft_prompt)
        draft_text = _strip_emojis(getattr(response, "content", str(response)).strip())

        _record_draft(draft_id, draft_text=draft_text, status="pending_approval")

        if settings.USE_N8N:
            payload = {
                "draft_id": draft_id,
                "topic": topic,
                "draft_text": draft_text,
                "channel": "linkedin",
                "callback_url": f"{settings.SELF_BASE_URL}/social/publish",
                "shared_secret": settings.HITL_SHARED_SECRET,
            }
            try:
                await post_to_n8n(settings.N8N_SOCIAL_APPROVAL_WEBHOOK, payload)
                logger.info("Sent social draft %s to n8n approval pipeline", draft_id)
            except Exception as exc:
                logger.warning(
                    "Could not reach n8n for draft %s (%s). "
                    "Approve it from the web UI instead.",
                    draft_id,
                    exc,
                )
        return DRAFTS[draft_id]
    except Exception as exc:
        logger.exception("Draft %s failed", draft_id)
        _record_draft(draft_id, status="failed", error=str(exc))
        return DRAFTS[draft_id]


async def publish_to_linkedin(draft_id: str, post_text: str) -> None:
    _record_draft(draft_id, status="publishing")
    try:
        if not BROWSER_USE_AVAILABLE:
            raise RuntimeError("browser-use is not installed; cannot publish.")

        controller = build_controller()
        llm = build_llm()
        safe_text = _strip_emojis(post_text)
        profile_url = BRAIN.get("channels", {}).get(
            "linkedin_profile_url", "https://www.linkedin.com"
        )

        task = f"""
Publish the following approved post to LinkedIn.

{NO_EMOJI_DIRECTIVE}

STEPS:
1. Go to https://www.linkedin.com/feed/ (user profile: {profile_url}).
2. Click "Start a post".
3. Paste the EXACT text below without adding emojis or modifying wording.
4. Publish the post.
5. Confirm it appears in the feed and report the result.

If a login, captcha, or 2FA prompt blocks you, call 'ask_human_for_help'.

POST TEXT (verbatim, do not alter):
\"\"\"
{safe_text}
\"\"\"
"""
        agent = Agent(task=task, llm=llm, controller=controller)
        logger.info("Publishing approved draft %s to LinkedIn", draft_id)
        history = await agent.run()
        result = (
            str(history.final_result())
            if hasattr(history, "final_result")
            else str(history)
        )
        _record_draft(draft_id, status="published", publish_result=result)
    except Exception as exc:
        logger.exception("Publishing draft %s failed", draft_id)
        _record_draft(draft_id, status="failed", error=str(exc))


def _strip_emojis(text: str) -> str:
    return "".join(
        ch for ch in text
        if not (
            0x1F000 <= ord(ch) <= 0x1FAFF
            or 0x2600 <= ord(ch) <= 0x27BF
            or 0x1F1E6 <= ord(ch) <= 0x1F1FF
            or ord(ch) in (0x2640, 0x2642, 0x2764)
        )
    )


# ===========================================================================
# FastAPI application
# ===========================================================================
async def _proactive_loop() -> None:
    """Background scheduler: tick the Proactive Engine on a cadence. Runs the
    (synchronous, DB-writing) tick in a thread so it never blocks the event
    loop, and stays silent while the kill switch is engaged."""
    await asyncio.sleep(5)  # let startup settle
    loop = asyncio.get_running_loop()
    while True:
        try:
            if not _is_paused():
                created = await asyncio.to_thread(PROACTIVE_ENGINE.run_tick)
                if created:
                    logger.info("Proactive engine surfaced %d notification(s).", len(created))
                # Fire any due automations; run delegations they create.
                fired = await asyncio.to_thread(AUTOMATION_ENGINE.run_due)
                for f in fired:
                    did = (f.get("created") or {}).get("delegation")
                    if did:
                        _spawn_delegation_execution(did, loop)
                if fired:
                    logger.info("Automation engine fired %d recipe(s).", len(fired))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # never let the loop die
            logger.warning("Proactive tick failed: %s", exc)
        await asyncio.sleep(PROACTIVE_TICK_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("HITL agent starting. Web UI at %s", settings.SELF_BASE_URL)
    if not settings.HITL_SHARED_SECRET:
        logger.warning(
            "HITL_SHARED_SECRET is not set. n8n callback endpoints are "
            "effectively UNAUTHENTICATED. Set it before exposing the service."
        )
    if not BROWSER_USE_AVAILABLE:
        logger.warning(
            "browser-use unavailable (%r). UI and HITL answering still work, "
            "but the job applier and publisher cannot run until it is installed.",
            _BROWSER_IMPORT_ERROR,
        )
    # Rehydrate in-memory run/draft caches from the durable typed store so the
    # dashboard shows history after a restart (v1 lost RUNS on every restart).
    try:
        _rehydrate_state()
        # One-time seed of the typed memory from the v1 profile/contacts/facts.
        try:
            seed = MEMORY_ENGINE.seed_from_v1(memory.get_memory())
            if seed:
                logger.info("Seeded v2 memory from v1 profile: %s", seed)
        except Exception as exc:
            logger.warning("Memory seed skipped: %s", exc)
        if _is_paused():
            logger.warning("Autonerve started PAUSED (kill switch active). Resume from the dashboard.")
    except Exception as exc:
        logger.warning("State rehydration failed: %s", exc)

    # Phase 3: start the proactive scheduler.
    proactive_task = asyncio.create_task(_proactive_loop())
    logger.info("Proactive engine scheduler started (tick=%ss, briefing_hour=%s).",
                PROACTIVE_TICK_SECONDS, PROACTIVE_BRIEFING_HOUR)
    try:
        yield
    finally:
        proactive_task.cancel()
        try:
            await proactive_task
        except (asyncio.CancelledError, Exception):
            pass
        logger.info("HITL agent shutting down")


app = FastAPI(title="HITL Personal AI Agent", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _optional_token_guard(request, call_next):
    """When AUTONERVE_TOKEN is set, require it on /api/* (except the SSE stream
    and health). Off by default so local use is unauthenticated as before.
    EventSource can't send headers, so /api/events accepts ?token=. n8n
    callbacks keep their own X-HITL-Secret guard."""
    token = settings.API_TOKEN
    if token:
        path = request.url.path
        protected = path.startswith("/api/") and not path.startswith("/api/events")
        if protected:
            provided = (request.headers.get("x-autonerve-token")
                        or request.query_params.get("token") or "")
            auth = request.headers.get("authorization", "")
            if not provided and auth.lower().startswith("bearer "):
                provided = auth[7:]
            if provided != token:
                from fastapi.responses import JSONResponse
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


def verify_secret(x_hitl_secret: Optional[str] = Header(default=None)) -> None:
    if not settings.HITL_SHARED_SECRET:
        return
    if x_hitl_secret != settings.HITL_SHARED_SECRET:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid HITL secret")


# ---- Request models -------------------------------------------------------
class HumanResponse(BaseModel):
    request_id: str
    answer: str


class JobApplyRequest(BaseModel):
    target_role: str
    locations: list[str] = Field(default_factory=list)


class SocialDraftRequest(BaseModel):
    topic: str


class SocialPublishRequest(BaseModel):
    draft_id: str
    approved: bool
    post_text: str
    edited: bool = False


class UIAnswerRequest(BaseModel):
    request_id: str
    answer: str


class UIApprovalRequest(BaseModel):
    approved: bool
    post_text: Optional[str] = None


# ===========================================================================
# n8n callbacks
# ===========================================================================
@app.post("/hitl/response")
async def hitl_response(body: HumanResponse, _: None = Depends(verify_secret)):
    if not await broker.resolve(body.request_id, body.answer):
        raise HTTPException(status_code=404, detail="No pending request for that id.")
    return {"status": "ok", "request_id": body.request_id}


@app.post("/social/publish")
async def social_publish(body: SocialPublishRequest, _: None = Depends(verify_secret)):
    if not body.approved:
        _record_draft(body.draft_id, status="rejected")
        return {"status": "rejected", "draft_id": body.draft_id}
    asyncio.create_task(publish_to_linkedin(body.draft_id, body.post_text))
    return {"status": "publishing", "draft_id": body.draft_id}


# ===========================================================================
# Web-UI API (local, unauthenticated - local use only)
# ===========================================================================
@app.post("/api/jobs/apply")
async def api_apply(body: JobApplyRequest):
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused (kill switch active). Resume to start runs.")
    run_id = uuid.uuid4().hex
    _record_run(run_id, type="job_apply", target_role=body.target_role,
                locations=body.locations, status="queued")
    asyncio.create_task(apply_to_jobs(run_id, body.target_role, body.locations))
    return {"status": "started", "run_id": run_id}


@app.post("/api/socials/draft")
async def api_draft(body: SocialDraftRequest):
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused (kill switch active). Resume to draft.")
    draft_id = uuid.uuid4().hex
    _record_draft(draft_id, topic=body.topic, status="queued")
    asyncio.create_task(draft_and_post_socials(draft_id, body.topic))
    return {"status": "started", "draft_id": draft_id}


@app.post("/api/socials/{draft_id}/approve")
async def api_approve(draft_id: str, body: UIApprovalRequest):
    draft = DRAFTS.get(draft_id)
    if not draft:
        raise HTTPException(status_code=404, detail="Unknown draft id")
    text = body.post_text if body.post_text is not None else draft.get("draft_text", "")
    if not body.approved:
        _record_draft(draft_id, status="rejected")
        return {"status": "rejected", "draft_id": draft_id}
    edited = body.post_text is not None and body.post_text != draft.get("draft_text")
    _record_draft(draft_id, draft_text=text, edited=edited)
    asyncio.create_task(publish_to_linkedin(draft_id, text))
    return {"status": "publishing", "draft_id": draft_id}


@app.post("/api/hitl/answer")
async def api_answer(body: UIAnswerRequest):
    if not await broker.resolve(body.request_id, body.answer):
        raise HTTPException(status_code=404, detail="No pending request for that id.")
    return {"status": "ok", "request_id": body.request_id}


@app.get("/api/state")
async def api_state():
    return {
        "browser_use_available": BROWSER_USE_AVAILABLE,
        "llm_provider": settings.LLM_PROVIDER,
        "use_n8n": settings.USE_N8N,
        "paused": _is_paused(),
        "tone_samples": len(_load_tone_samples()),
        "runs": sorted(RUNS.values(), key=lambda r: r.get("created_at", ""), reverse=True),
        "drafts": sorted(DRAFTS.values(), key=lambda d: d.get("created_at", ""), reverse=True),
        "hitl": sorted(broker.list_all(), key=lambda h: h.get("created_at", ""), reverse=True),
    }


# ===========================================================================
# System control: kill switch + audit trail (the trust boundary)
# ===========================================================================
@app.get("/api/system/status")
async def api_system_status():
    """Current autonomy state + live system metrics + audit trail."""
    import psutil as _psutil
    import time as _time
    try:
        _cpu = _psutil.cpu_percent(interval=0.1)
        _mem = _psutil.virtual_memory()
        _uptime_s = int(_time.time() - _psutil.boot_time())
        _days = _uptime_s // 86400
        _hours = (_uptime_s % 86400) // 3600
        _uptime_str = f"{_days}d {_hours}h" if _days > 0 else f"{_hours}h"
        _temp = "--"
        try:
            _temps = _psutil.sensors_temperatures()
            if _temps:
                for _name in _temps:
                    if _temps[_name]:
                        _temp = f"{_temps[_name][0].current:.0f}°C"
                        break
        except Exception:
            pass
    except Exception:
        _cpu = 0; _mem = type("_m", (), {"percent": 0})(); _uptime_str = "N/A"; _temp = "--"
    return {
        "paused": _is_paused(),
        "cpu": f"{_cpu:.0f}%",
        "ram": f"{_mem.percent:.0f}%",
        "temp": _temp,
        "uptime": _uptime_str,
        "audit": [a.to_dict() for a in _caudit.recent(core_db, 50)],
        "pending_approvals": [a.to_dict() for a in STORE.approvals.pending()],
    }


@app.get("/api/system/orchestrator")
async def api_system_orchestrator():
    """Executive Orchestrator stats: requests, agents, costs, cache."""
    return EXEC_ORCHESTRATOR.summary()


@app.post("/api/system/pause")
async def api_system_pause():
    """Kill switch: pause ALL autonomous/background activity at once."""
    _set_paused(True)
    event_bus.publish("system", {"paused": True})
    logger.warning("KILL SWITCH ENGAGED: all autonomous activity paused.")
    return {"status": "paused", "paused": True}


@app.post("/api/system/resume")
async def api_system_resume():
    """Release the kill switch and allow autonomous activity again."""
    _set_paused(False)
    event_bus.publish("system", {"paused": False})
    logger.info("Kill switch released: autonomous activity resumed.")
    return {"status": "resumed", "paused": False}


@app.get("/api/system/audit")
async def api_system_audit(limit: int = 100):
    """The append-only audit log of autonomous actions."""
    return {"audit": [a.to_dict() for a in _caudit.recent(core_db, limit)]}


# ===========================================================================
# Phase 1+2 unified API surface (Brain + Home + Plan + Delegations + Inbox)
# ===========================================================================
class CommandRequest(BaseModel):
    text: str


class DelegationCreate(BaseModel):
    goal: str
    type: str = "general"


class MemoryFactCreate(BaseModel):
    fact: str
    category: str = "general"


class MemoryCaptureRequest(BaseModel):
    summary: str
    kind: str = "observation"
    importance: float = 0.5


class CalendarCreate(BaseModel):
    title: str
    start: str
    end: Optional[str] = None
    location: str = ""
    notes: str = ""


class InboxResolveRequest(BaseModel):
    answer: str = ""
    approved: bool = True


# ---- The omnipresent command bar: one entry point routes everything -------
@app.post("/api/command")
async def api_command(body: CommandRequest):
    """The global command palette. Routes any natural-language intent through
    the Orchestrator: add a task, capture a note, queue research, schedule, or
    answer from memory. Deterministic — no API key required."""
    result = await asyncio.to_thread(ORCHESTRATOR.handle, body.text)
    # If the orchestrator queued a research/general delegation, start running it.
    if result.get("route") == "research" and isinstance(result.get("data"), dict):
        did = result["data"].get("id")
        if did and not _is_paused():
            _spawn_delegation_execution(did, asyncio.get_running_loop())
            result["executing"] = True
    return result


# ---- Home: the morning briefing (the one screen you must open) ------------
@app.get("/api/home/briefing")
async def api_home_briefing():
    prof = {}
    try:
        prof = memory.get_memory().get("profile", {})
    except Exception:
        pass
    name = prof.get("nickname") or prof.get("name") or ""
    hitl = [h for h in broker.list_all() if h.get("status") == "pending"]
    briefing = _brain.build_briefing(STORE, MEMORY_ENGINE, hitl=hitl, name=name)
    # Phase 3: fold in what the proactive engine has surfaced.
    notifs = [n.to_dict() for n in STORE.notifications.active(limit=50)]
    briefing["notifications"] = notifs
    briefing["counts"]["notifications"] = len([n for n in notifs if n["status"] == "new"])
    return briefing


# ---- Plan: continuous day / week / horizon (no manual re-plan button) -----
@app.get("/api/plan/unified")
async def api_plan_unified():
    return _brain.build_plan(STORE)


# ---- Delegations: the unified tracker for handed-off work ------------------
@app.get("/api/delegations")
async def api_delegations(limit: int = 100):
    return {"delegations": [d.to_dict() for d in STORE.delegations.list(limit=limit)]}


@app.get("/api/delegations/{delegation_id}")
async def api_delegation_get(delegation_id: str):
    d = STORE.delegations.get(delegation_id, with_steps=True)
    if not d:
        raise HTTPException(status_code=404, detail="Unknown delegation id")
    return d.to_dict(with_steps=True)


@app.post("/api/delegations")
async def api_delegation_create(body: DelegationCreate):
    d = STORE.delegations.create(goal=body.goal, type=body.type)
    MEMORY_ENGINE.capture(f"Created delegation: {body.goal}", kind="task",
                          source="user", importance=0.5)
    event_bus.publish("delegation", {"action": "create", "delegation": d.to_dict()})
    # Start running it immediately unless the kill switch is on.
    if not _is_paused():
        _spawn_delegation_execution(d.id, asyncio.get_running_loop())
    return d.to_dict()


@app.post("/api/delegations/{delegation_id}/run")
async def api_delegation_run(delegation_id: str):
    """(Re)run a delegation through the agent. Honors the kill switch."""
    d = STORE.delegations.get(delegation_id)
    if not d:
        raise HTTPException(status_code=404, detail="Unknown delegation id")
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused (kill switch active).")
    _spawn_delegation_execution(delegation_id, asyncio.get_running_loop())
    return {"status": "running", "id": delegation_id}


@app.post("/api/delegations/{delegation_id}/cancel")
async def api_delegation_cancel(delegation_id: str):
    d = STORE.delegations.get(delegation_id)
    if not d:
        raise HTTPException(status_code=404, detail="Unknown delegation id")
    STORE.delegations.update(delegation_id, status=_cmodels.DelegationStatus.ABORTED)
    _caudit.record(core_db, actor="user", action="delegation.cancel",
                   target=delegation_id, outcome="ok")
    return {"status": "aborted", "id": delegation_id}


# ---- Inbox: the single queue of decisions the assistant needs -------------
@app.get("/api/inbox")
async def api_inbox():
    """Everything waiting on you: typed approvals + live HITL questions."""
    approvals = [a.to_dict() for a in STORE.approvals.pending()]
    hitl = [h for h in broker.list_all() if h.get("status") == "pending"]
    return {"approvals": approvals, "hitl": hitl,
            "count": len(approvals) + len(hitl)}


@app.post("/api/inbox/approvals/{approval_id}")
async def api_inbox_resolve_approval(approval_id: str, body: InboxResolveRequest):
    ap = STORE.approvals.get(approval_id)
    if not ap:
        raise HTTPException(status_code=404, detail="Unknown approval id")
    decision = (_cmodels.ApprovalStatus.APPROVED if body.approved
                else _cmodels.ApprovalStatus.REJECTED)
    STORE.approvals.resolve(approval_id, body.answer, decision=decision)
    # Unblock any agent run paused on this approval (closes the trust loop).
    await approval_broker.resolve(approval_id, body.approved)
    _caudit.record(core_db, actor="user", action="approval.decide",
                   target=approval_id, outcome="ok",
                   detail=f"{decision}: {ap.action}")
    event_bus.publish("inbox", {"action": "resolve", "id": approval_id,
                                "decision": decision})
    return {"status": decision, "id": approval_id}


# ---- Memory v2: the living, queryable understanding of you ----------------
@app.get("/api/memory/v2/context")
async def api_memory_v2_context(q: str = ""):
    return {"query": q, "context": MEMORY_ENGINE.get_context(q),
            "snapshot": MEMORY_ENGINE.snapshot()}


@app.get("/api/memory/v2/facts")
async def api_memory_v2_facts(category: Optional[str] = None, limit: int = 200):
    return {"facts": [f.to_dict() for f in STORE.memory.facts(category=category, limit=limit)]}


@app.post("/api/memory/v2/facts")
async def api_memory_v2_add_fact(body: MemoryFactCreate):
    f = MEMORY_ENGINE.remember_fact(body.fact, category=body.category, source="manual")
    return {"status": "ok", "fact": f.to_dict()}


@app.get("/api/memory/v2/entities")
async def api_memory_v2_entities(kind: Optional[str] = None):
    return {"entities": [e.to_dict() for e in STORE.memory.entities(kind=kind)]}


@app.get("/api/memory/v2/events")
async def api_memory_v2_events(limit: int = 50, kind: Optional[str] = None):
    return {"events": [e.to_dict() for e in STORE.episodic.recent(limit=limit, kind=kind)]}


@app.post("/api/memory/v2/capture")
async def api_memory_v2_capture(body: MemoryCaptureRequest):
    e = MEMORY_ENGINE.capture(body.summary, kind=body.kind,
                              source="user", importance=body.importance)
    return {"status": "ok", "event": e.to_dict()}


# ---- Calendar: feeds the unified Plan surface -----------------------------
@app.get("/api/calendar")
async def api_calendar_list(start_from: Optional[str] = None,
                            start_to: Optional[str] = None):
    return {"events": [e.to_dict()
                       for e in STORE.calendar.list(start_from=start_from, start_to=start_to)]}


@app.post("/api/calendar")
async def api_calendar_add(body: CalendarCreate):
    ev = STORE.calendar.add(title=body.title, start=body.start, end=body.end,
                            location=body.location, notes=body.notes, source="local")
    event_bus.publish("calendar", {"action": "add", "event": ev.to_dict()})
    return {"status": "ok", "event": ev.to_dict()}


@app.delete("/api/calendar/{event_id}")
async def api_calendar_delete(event_id: str):
    if STORE.calendar.delete(event_id):
        event_bus.publish("calendar", {"action": "remove", "id": event_id})
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="Unknown event id")


class CalendarImportRequest(BaseModel):
    ics: str


@app.post("/api/calendar/import")
async def api_calendar_import(body: CalendarImportRequest):
    """Ingest a raw .ics export (Google/Apple/Outlook). Idempotent per UID."""
    from core import ics as _ics
    report = _ics.import_ics(STORE, body.ics)
    event_bus.publish("calendar", {"action": "import", "report": report})
    return report


# ---- Proactive Engine: notifications the assistant surfaces unprompted ----
@app.get("/api/notifications")
async def api_notifications(include_dismissed: bool = False, limit: int = 100):
    items = (STORE.notifications.list(limit=limit) if include_dismissed
             else STORE.notifications.active(limit=limit))
    return {"notifications": [n.to_dict() for n in items],
            "count": len([n for n in items if n.status == "new"])}


@app.post("/api/notifications/{notif_id}/dismiss")
async def api_notification_dismiss(notif_id: str):
    if STORE.notifications.dismiss(notif_id):
        event_bus.publish("notification", {"action": "dismiss", "id": notif_id})
        return {"status": "dismissed", "id": notif_id}
    raise HTTPException(status_code=404, detail="Unknown notification id")


@app.post("/api/notifications/seen")
async def api_notifications_seen():
    """Mark all 'new' notifications as seen (e.g. when the user opens Home)."""
    marked = 0
    for n in STORE.notifications.list(status="new"):
        STORE.notifications.set_status(n.id, "seen")
        marked += 1
    return {"status": "ok", "marked": marked}


@app.post("/api/proactive/scan")
async def api_proactive_scan():
    """Run a proactive tick on demand (the scheduler also does this on a cadence).
    Honors the kill switch: returns nothing while paused."""
    created = await asyncio.to_thread(PROACTIVE_ENGINE.run_tick)
    return {"surfaced": len(created), "notifications": created,
            "paused": _is_paused()}


# ===========================================================================
# Phase 4: automations, goals/projects, relationship graph, encrypted backup
# ===========================================================================
class AutomationCreate(BaseModel):
    name: str
    trigger: str = "manual"
    action: str = "notify"
    params: dict = {}


class ProjectCreate(BaseModel):
    name: str
    goal: str = ""
    milestones: list = []


class ProjectUpdate(BaseModel):
    status: Optional[str] = None
    goal: Optional[str] = None
    milestones: Optional[list] = None


class EntityLink(BaseModel):
    from_name: str
    to_name: str
    relation: str = "related"
    note: str = ""


class BackupExportRequest(BaseModel):
    passphrase: str


class BackupImportRequest(BaseModel):
    token: str
    passphrase: str


# ---- Automations (trigger -> action recipes) ------------------------------
@app.get("/api/automations")
async def api_automations():
    return {"automations": [a.to_dict() for a in STORE.automations.list()]}


@app.post("/api/automations")
async def api_automation_create(body: AutomationCreate):
    a = STORE.automations.add(body.name, body.trigger, body.action, params=body.params)
    event_bus.publish("automation", {"action": "create", "id": a.id})
    return a.to_dict()


@app.post("/api/automations/{automation_id}/toggle")
async def api_automation_toggle(automation_id: str):
    a = STORE.automations.get(automation_id)
    if not a:
        raise HTTPException(status_code=404, detail="Unknown automation id")
    STORE.automations.set_enabled(automation_id, not a.enabled)
    return {"status": "ok", "enabled": not a.enabled}


@app.post("/api/automations/{automation_id}/run")
async def api_automation_run(automation_id: str):
    a = STORE.automations.get(automation_id)
    if not a:
        raise HTTPException(status_code=404, detail="Unknown automation id")
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused.")
    res = await asyncio.to_thread(AUTOMATION_ENGINE.fire, a)
    did = (res.get("created") or {}).get("delegation")
    if did:
        _spawn_delegation_execution(did, asyncio.get_running_loop())
    return res


@app.delete("/api/automations/{automation_id}")
async def api_automation_delete(automation_id: str):
    if STORE.automations.delete(automation_id):
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="Unknown automation id")


# ---- Integrations (connected accounts & OAuth flow) -------------------------
class IntegrationConnectRequest(BaseModel):
    connection_name: str = ""
    auth_type: str = "oauth2"
    api_key: str = ""
    scopes: str = ""

class IntegrationCallbackRequest(BaseModel):
    code: str = ""
    state: str = ""
    error: str = ""


@app.get("/api/integrations")
async def api_integrations():
    """List all integrations with their connection status."""
    return {"integrations": INTEGRATIONS.list_integrations()}


@app.post("/api/integrations/{provider}/connect")
async def api_integration_connect(provider: str, body: IntegrationConnectRequest):
    """Initiate a connection to an external service provider."""
    existing = INTEGRATIONS.get_by_provider(provider)
    if existing and existing["status"] == "connected":
        return {"status": "already_connected", "integration": existing}

    integration = INTEGRATIONS.create_integration(
        provider=provider,
        connection_name=body.connection_name or provider,
        auth_type=body.auth_type,
        scopes=body.scopes,
    )

    result: dict[str, Any] = {
        "status": "created",
        "integration": integration,
        "auth_type": body.auth_type,
    }

    if body.auth_type == "api_key" and body.api_key:
        INTEGRATIONS.store_token(integration["id"], body.api_key)
        integration = INTEGRATIONS.get_integration(integration["id"])
        result["status"] = "connected"
        result["integration"] = integration
    elif body.auth_type == "oauth2":
        result["authorize_url"] = _build_oauth_url(provider, integration["id"])

    return result


@app.get("/api/integrations/{provider}/callback")
async def api_integration_callback(provider: str, code: str = "", state: str = "", error: str = ""):
    """Handle OAuth2 callback — exchange code for tokens."""
    if error:
        return {"status": "error", "error": error}

    state_data = INTEGRATIONS.consume_oauth_state(state)
    if not state_data:
        # Just in case for mocked redirects
        return {"status": "error", "error": "Invalid state"}

    import json
    integration_id = json.loads(state_data["params"]).get("integration_id", "")
    if not integration_id:
        return {"status": "error", "error": "Missing integration_id"}

    from fastapi.responses import HTMLResponse
    html_close = "<script>window.opener.location.reload(); window.close();</script>"

    if code.startswith("mock-"):
        INTEGRATIONS.store_token(
            integration_id,
            access_token="mock_access_token_" + provider,
            refresh_token="mock_refresh_token",
            expires_in=3600,
        )
        return HTMLResponse(html_close)

    config = _get_oauth_config(provider)
    if not config:
        return {"status": "error", "error": f"No OAuth config for {provider}"}

    try:
        token_data = INTEGRATIONS.exchange_code(config, code)
        INTEGRATIONS.store_token(
            integration_id,
            access_token=token_data.get("access_token", ""),
            refresh_token=token_data.get("refresh_token", ""),
            expires_in=token_data.get("expires_in", 0),
        )
        return HTMLResponse(html_close)
    except Exception as e:
        INTEGRATIONS.set_error(integration_id, str(e))
        return {"status": "error", "error": str(e)}

@app.post("/api/integrations/{integration_id}/disconnect")
async def api_integration_disconnect(integration_id: str):
    """Disconnect and clear stored tokens."""
    integration = INTEGRATIONS.get_integration(integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="Integration not found")
    INTEGRATIONS.clear_token(integration_id)
    return {"status": "disconnected"}


@app.post("/api/integrations/{integration_id}/token")
async def api_integration_store_token(integration_id: str, body: IntegrationConnectRequest):
    """Store an API key for a non-OAuth integration."""
    integration = INTEGRATIONS.get_integration(integration_id)
    if not integration:
        raise HTTPException(status_code=404, detail="Integration not found")
    if not body.api_key:
        raise HTTPException(status_code=400, detail="api_key is required")
    INTEGRATIONS.store_token(integration_id, body.api_key)
    return {"status": "connected", "integration": INTEGRATIONS.get_integration(integration_id)}


@app.delete("/api/integrations/{integration_id}")
async def api_integration_delete(integration_id: str):
    """Permanently remove an integration record."""
    if INTEGRATIONS.delete_integration(integration_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Integration not found")


# ---- OAuth config registry (extend with real client IDs / secrets) ---------

_OAUTH_CONFIGS: dict[str, "_cmodels.OAuth2Config"] = {}


def _get_oauth_config(provider: str) -> Optional[Any]:
    from core.integrations import OAuth2Config
    cfg = _OAUTH_CONFIGS.get(provider)
    if cfg:
        return cfg
    secrets_map = {
        "google": ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"),
        "github": ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"),
        "slack": ("SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET"),
        "notion": ("NOTION_CLIENT_ID", "NOTION_CLIENT_SECRET"),
        "microsoft": ("MS_CLIENT_ID", "MS_CLIENT_SECRET"),
    }
    prefix = provider.upper().replace("-", "_")
    cid_key = f"{prefix}_CLIENT_ID"
    cs_key = f"{prefix}_CLIENT_SECRET"
    cid = os.getenv(cid_key, "")
    cs = os.getenv(cs_key, "")
    if not cid or not cs:
        for key, (cid_k, cs_k) in secrets_map.items():
            if key in provider or provider in key:
                cid = os.getenv(cid_k, "")
                cs = os.getenv(cs_k, "")
                break
    if not cid:
        return None
    redirect = os.getenv("OAUTH_REDIRECT_URI", "")
    base_urls = {
        "google": ("https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token"),
        "github": ("https://github.com/login/oauth/authorize", "https://github.com/login/oauth/access_token"),
        "slack": ("https://slack.com/oauth/v2/authorize", "https://slack.com/api/oauth.v2.access"),
        "microsoft": ("https://login.microsoftonline.com/common/oauth2/v2.0/authorize", "https://login.microsoftonline.com/common/oauth2/v2.0/token"),
        "notion": ("https://api.notion.com/v1/oauth/authorize", "https://api.notion.com/v1/oauth/token"),
    }
    auth_url = token_url = ""
    for key, (au, tu) in base_urls.items():
        if key in provider:
            auth_url, token_url = au, tu
            break
    if not auth_url:
        auth_url = os.getenv(f"{prefix}_AUTH_URL", "")
        token_url = os.getenv(f"{prefix}_TOKEN_URL", "")
    cfg = OAuth2Config(
        client_id=cid,
        client_secret=cs,
        authorize_url=auth_url,
        token_url=token_url,
        scopes=[],
        redirect_uri=redirect,
    )
    _OAUTH_CONFIGS[provider] = cfg
    return cfg


def _build_oauth_url(provider: str, integration_id: str) -> str:
    config = _get_oauth_config(provider)
    if not config:
        state = INTEGRATIONS.create_oauth_state({"integration_id": integration_id})
        return f"/api/integrations/{provider}/callback?code=mock-{provider}-token&state={state}"
    return INTEGRATIONS.build_authorize_url(provider, config, integration_id)


# ---- Projects / long-horizon goals ----------------------------------------
@app.get("/api/projects")
async def api_projects():
    return {"projects": [p.to_dict() for p in STORE.projects.list()]}


@app.post("/api/projects")
async def api_project_create(body: ProjectCreate):
    p = STORE.projects.add(body.name, goal=body.goal, milestones=body.milestones)
    return p.to_dict()


@app.patch("/api/projects/{project_id}")
async def api_project_update(project_id: str, body: ProjectUpdate):
    p = STORE.projects.update(project_id, status=body.status, goal=body.goal,
                              milestones=body.milestones)
    if not p:
        raise HTTPException(status_code=404, detail="Unknown project id")
    return p.to_dict()


@app.delete("/api/projects/{project_id}")
async def api_project_delete(project_id: str):
    if STORE.projects.delete(project_id):
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="Unknown project id")


# ---- Relationship graph ----------------------------------------------------
@app.get("/api/memory/v2/graph")
async def api_memory_graph():
    return STORE.memory.graph()


@app.post("/api/memory/v2/link")
async def api_memory_link(body: EntityLink):
    STORE.memory.link(body.from_name, body.to_name, relation=body.relation, note=body.note)
    return {"status": "ok", "graph": STORE.memory.graph()}


# ---- Encrypted backup / restore (sync foundation) --------------------------
@app.post("/api/backup/export")
async def api_backup_export(body: BackupExportRequest):
    if not body.passphrase or len(body.passphrase) < 6:
        raise HTTPException(status_code=400, detail="Passphrase must be at least 6 characters.")
    from core import backup as _backup
    token = await asyncio.to_thread(_backup.export_encrypted, STORE, body.passphrase)
    _caudit.record(core_db, actor="user", action="backup.export", target="workspace", outcome="ok")
    return {"token": token, "bytes": len(token)}


@app.post("/api/backup/import")
async def api_backup_import(body: BackupImportRequest):
    from core import backup as _backup
    try:
        report = await asyncio.to_thread(_backup.import_encrypted, STORE, body.token, body.passphrase)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Restore failed: {exc}")
    _caudit.record(core_db, actor="user", action="backup.import", target="workspace",
                   outcome="ok", detail=str(report))
    event_bus.publish("system", {"action": "restored"})
    return {"status": "ok", "report": report}


@app.get("/api/logs")
async def api_logs():
    return {"logs": event_bus.recent()}


@app.get("/api/events")
async def api_events(request: Request):
    """Server-Sent Events stream of live log / run / draft / hitl updates."""
    queue = event_bus.subscribe()

    async def event_generator() -> AsyncIterator[bytes]:
        try:
            # Prime with a hello so the client knows it is connected.
            yield f"data: {json.dumps({'type': 'hello', 'ts': _now_iso()})}\n\n".encode()
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(event)}\n\n".encode()
                except asyncio.TimeoutError:
                    # keep-alive comment
                    yield b": keep-alive\n\n"
        finally:
            event_bus.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "browser_use_available": BROWSER_USE_AVAILABLE,
        "llm_provider": settings.LLM_PROVIDER,
    }


# ===========================================================================

# ---- Omnichannel Webhook (WhatsApp / Facebook / LinkedIn via n8n) ---------
class OmnichannelRequest(BaseModel):
    platform: str  # e.g., "whatsapp", "facebook", "linkedin"
    sender_id: str
    message: str
    conversation_id: Optional[str] = None

@app.post("/api/webhook/omnichannel")
async def api_omnichannel_webhook(body: OmnichannelRequest):
    """
    Ingest messages from external platforms (WhatsApp, etc.) routed via n8n.
    Responds with the AI's reply, which n8n can then send back to the user.
    """
    if not body.message.strip():
        return {"status": "error", "error": "Empty message"}

    # Use the sender_id to maintain a consistent conversation memory per user
    conv_id = body.conversation_id or f"{body.platform}_{body.sender_id}"
    
    # Process the message through the AI Bridge
    # This runs the same autonomous logic as the web UI chat
    reply_text = await asyncio.to_thread(
        CHAT_BRIDGE.process, body.message.strip(), conv_id
    )
    
    # Return the reply synchronously back to the caller (e.g., n8n)
    return {
        "status": "success",
        "reply": reply_text,
        "platform": body.platform,
        "conversation_id": conv_id
    }


# Assistant Chat — General-Purpose AI Agent
# ===========================================================================

class AssistantRunStore:
    """In-memory store for active assistant agent runs."""
    def __init__(self):
        self._runs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, run_id: str, message: str) -> dict:
        with self._lock:
            self._runs[run_id] = {
                "id": run_id,
                "message": message,
                "status": "queued",
                "steps": [],
                "final_answer": "",
                "error": "",
                "created_at": _now_iso(),
            }
            return self._runs[run_id]

    def get(self, run_id: str) -> Optional[dict]:
        with self._lock:
            return self._runs.get(run_id)

    def update(self, run_id: str, **fields) -> None:
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id].update(fields)
                self._runs[run_id]["updated_at"] = _now_iso()

    def add_step(self, run_id: str, step: dict) -> None:
        with self._lock:
            if run_id in self._runs:
                self._runs[run_id]["steps"].append(step)
                self._runs[run_id]["updated_at"] = _now_iso()

assistant_store = AssistantRunStore()

# Jarvis modules
JARVIS_TOOL_PERMS = ToolPermissions(db=core_db)
JARVIS_VOICE_PREFS = VoicePreferences(db=core_db)
JARVIS_ONBOARDING = OnboardingState(db=core_db)
JARVIS_STORE = JarvisStore(db=core_db)

class ChatRequest(BaseModel):
    message: str
    run_id: Optional[str] = None
    conversation_id: Optional[str] = None


class ChatMessageRequest(BaseModel):
    text: str
    conversation_id: Optional[str] = None


# The unified chat bridge — routes user input through the AI interface
from core.bridge import Bridge as _Bridge
from core.orchestrator import ExecutiveOrchestrator, register_llm
from core.agents.memory_agent import MemoryAgent
from core.agents.planning_agent import PlanningAgent
from core.agents.research_agent import ResearchAgent
from core.agents.reflection_agent import ReflectionAgent

def _orchestrator_chat_llm(messages: list[dict], **kwargs) -> tuple[str, dict]:
    """LLM call function for the ExecutiveOrchestrator.
    Routes to Groq, Sarvam, or fallback based on model_id.
    Rate-limit aware: degrades model quality before degrading availability.
    Compatible signature: (messages, model, max_tokens, temperature) -> (text, usage)."""
    model = kwargs.get("model", "")
    prompt = ""
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        prompt += f"{role}: {content}\n\n"

    # If no model specified, use rate-limit-aware routing
    if not model:
        user_text = messages[-1]["content"] if messages else ""
        tier, provider, model = route_for_message(user_text)
        kwargs["model"] = model

    try:
        is_sarvam = "sarvam" in model.lower()
        is_groq = any(m in model.lower() for m in ("llama", "mixtral", "gemma", "openai/gpt-oss"))

        if is_sarvam:
            text, usage = _call_sarvam(model, messages)
        elif is_groq:
            text, usage = _call_groq(model, prompt)
        else:
            fast = model in (settings.GROQ_FAST_MODEL, settings.OPENAI_FAST_MODEL, settings.ANTHROPIC_FAST_MODEL)
            llm = _get_llm(fast=fast)
            resp = llm.invoke(prompt)
            text = str(getattr(resp, "content", str(resp)))
            usage = {}
            if hasattr(resp, "usage_metadata"):
                meta = resp.usage_metadata
                if isinstance(meta, dict):
                    usage = {"input_tokens": meta.get("input_tokens", 0), "output_tokens": meta.get("output_tokens", 0)}

        get_rate_tracker().record_request(model)
        return text, usage
    except Exception as e:
        raise RuntimeError(f"LLM call failed ({model}): {e}")


def _call_groq(model: str, prompt: str) -> tuple[str, dict]:
    """Direct Groq API call via langchain_groq with rate-limit awareness.
    Retries on 429 with exponential backoff, degrades model on retry exhaustion."""
    import time as _time

    from langchain_groq import ChatGroq

    cfg = get_model(model)
    fallback_chain = [model]
    if cfg and cfg.fallbacks:
        fallback_chain = [model] + [fb for fb in cfg.fallbacks if fb]

    last_error = None
    for attempt in range(3):
        for fb_model in fallback_chain:
            # Check rate limits before calling
            fb_cfg = get_model(fb_model)
            rpm_limit = fb_cfg.rpm_limit if fb_cfg else 30
            rpd_limit = fb_cfg.rpd_limit if fb_cfg else 1000
            if not get_rate_tracker().can_call(fb_model, rpm_limit, rpd_limit):
                logger.warning("Rate limit exhausted for %s — trying next fallback", fb_model)
                continue
            try:
                llm = ChatGroq(model=fb_model, api_key=settings.GROQ_API_KEY or None, temperature=0.2)
                resp = llm.invoke(prompt)
                text = str(getattr(resp, "content", str(resp)))
                usage = {}
                if hasattr(resp, "usage_metadata"):
                    meta = resp.usage_metadata
                    if isinstance(meta, dict):
                        usage = {"input_tokens": meta.get("input_tokens", 0), "output_tokens": meta.get("output_tokens", 0)}
                get_rate_tracker().record_request(fb_model)
                return text, usage
            except Exception as e:
                error_str = str(e).lower()
                is_429 = "429" in error_str or "rate limit" in error_str or "too many requests" in error_str
                if is_429 and attempt < 2:
                    wait = (2 ** attempt) * 2  # exponential: 2s, 4s
                    logger.warning("429 on %s (attempt %d/3), backing off %ds", fb_model, attempt + 1, wait)
                    _time.sleep(wait)
                    last_error = e
                    break  # break inner loop to retry from primary after backoff
                if is_429:
                    logger.warning("429 on %s — trying fallback %s", fb_model, fallback_chain[-1] if len(fallback_chain) > 1 else "none")
                    last_error = e
                    continue  # try next fallback
                raise  # non-429 errors are fatal

    raise RuntimeError(f"Groq call failed after 3 attempts: {last_error}")


def _call_sarvam(model: str, messages: list[dict]) -> tuple[str, dict]:
    """Direct Sarvam AI API call.
    Uses SARVAM_API_KEY env var. Falls back gracefully if unavailable."""
    import logging
    _log = logging.getLogger("sarvam")
    api_key = os.getenv("SARVAM_API_KEY", "")
    if not api_key:
        _log.warning("SARVAM_API_KEY not set; falling back to Groq for Indic request")
        prompt = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in messages)
        text, usage = _call_groq(settings.GROQ_FAST_MODEL, prompt)
        get_rate_tracker().record_request(settings.GROQ_FAST_MODEL)
        return text, usage
    try:
        import httpx
        resp = httpx.post(
            "https://api.sarvam.ai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": messages,
                "temperature": 0.2,
                "max_tokens": 2048,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        msg = data["choices"][0]["message"]
        # Sarvam reasoning models put chain-of-thought in reasoning_content
        # and final answer in content. If content is null (token limit hit
        # mid-reasoning), fall back to reasoning_content.
        text = msg.get("content") or msg.get("reasoning_content") or ""
        usage_data = data.get("usage", {})
        usage = {
            "input_tokens": usage_data.get("prompt_tokens", 0),
            "output_tokens": usage_data.get("completion_tokens", 0),
        }
        get_rate_tracker().record_request(model)
        return text, usage
    except Exception as e:
        _log.error(f"Sarvam API call failed: {e}")
        prompt = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in messages)
        text, usage = _call_groq(settings.GROQ_FAST_MODEL, prompt)
        get_rate_tracker().record_request(settings.GROQ_FAST_MODEL)
        return text, usage

# Register LLM function with orchestrator
register_llm("chat", _orchestrator_chat_llm)

# Create and register specialist agents
_memory_agent = MemoryAgent()
_planning_agent = PlanningAgent()
_research_agent = ResearchAgent()
_reflection_agent = ReflectionAgent()

# Create Executive Orchestrator
EXEC_ORCHESTRATOR = ExecutiveOrchestrator()
EXEC_ORCHESTRATOR.register_agent(_memory_agent)
EXEC_ORCHESTRATOR.register_agent(_planning_agent)
EXEC_ORCHESTRATOR.register_agent(_research_agent)
EXEC_ORCHESTRATOR.register_agent(_reflection_agent)

from core.memory_planner import MemoryPlanner as _MemoryPlanner

_MEMORY_PLANNER = _MemoryPlanner(
    store=MEMORY_V3,
    task_store=STORE.tasks,
    project_store=STORE.projects,
    calendar_store=STORE.calendar,
    notification_store=STORE.notifications,
)

CHAT_BRIDGE = _Bridge(
    orchestrator=EXEC_ORCHESTRATOR,
    memory_v3=MEMORY_V3,
    llm_call=_orchestrator_chat_llm,
    memory_planner=_MEMORY_PLANNER,
)


@app.post("/api/chat")
async def api_chat(body: ChatMessageRequest):
    """The primary chat interface. Every user message flows through here."""
    if not body.text.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    result = await asyncio.to_thread(
        CHAT_BRIDGE.process, body.text.strip(), body.conversation_id
    )
    return result


@app.get("/api/chat/conversations")
async def api_chat_conversations():
    return {"conversations": CHAT_BRIDGE.list_conversations()}


@app.get("/api/chat/conversations/{conv_id}")
async def api_chat_conversation(conv_id: str):
    conv = CHAT_BRIDGE.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


# Memory v2 fact CRUD for the Memory Center UI
class MemoryV2FactAdd(BaseModel):
    fact: str
    category: str = "Personal Profile"


class MemoryV2FactDelete(BaseModel):
    index: int


class MemoryV2EntityAdd(BaseModel):
    name: str
    kind: str = "person"


@app.post("/api/memory/v2/facts/add")
async def api_memory_v2_facts_add(body: MemoryV2FactAdd):
    f = MEMORY_ENGINE.remember_fact(body.fact, category=body.category, source="manual")
    return {"status": "ok", "fact": f.to_dict()}


@app.post("/api/memory/v2/facts/delete")
async def api_memory_v2_facts_delete(body: MemoryV2FactDelete):
    facts = STORE.memory.facts()
    if 0 <= body.index < len(facts):
        f = facts[body.index]
        STORE.memory.delete_fact(f.id)
        return {"status": "ok", "deleted": True}
    return {"status": "ok", "deleted": False}


@app.post("/api/memory/v2/entities/add")
async def api_memory_v2_entities_add(body: MemoryV2EntityAdd):
    e = STORE.memory.add_entity(name=body.name, kind=body.kind)
    return {"status": "ok", "entity": e.to_dict()}


@app.websocket("/api/voice/stream")
async def voice_stream(websocket: WebSocket):
    await websocket.accept()
    if not getattr(VOICE_ENGINE, "available", False):
        await websocket.send_json({"error": "Voice engine not available"})
        await websocket.close()
        return

    audio_buffer = []
    try:
        import numpy as np
        while True:
            data = await websocket.receive()
            if "text" in data:
                # Handle control messages like {"action": "stop"}
                msg = json.loads(data["text"])
                if msg.get("action") in ["stop", "commit"]:
                    if audio_buffer:
                        full_audio = np.concatenate(audio_buffer)
                        import asyncio
                        text = await asyncio.to_thread(VOICE_ENGINE.transcribe, full_audio)
                        await websocket.send_json({"type": "transcript", "text": text, "final": True})
                    audio_buffer = []
            elif "bytes" in data:
                # Raw PCM Float32 audio chunk (from browser at 16000Hz)
                chunk = np.frombuffer(data["bytes"], dtype=np.float32)
                audio_buffer.append(chunk)
                
                # Stream partial text every ~3 chunks (approx 750ms)
                # Note: Sarvam is a REST API and gets heavily rate-limited if we hammer it for partials.
                # We will only use it for the final transcript when 'commit' is received.
                if len(audio_buffer) % 3 == 0:
                    pass
                    
    except (WebSocketDisconnect, RuntimeError):
        pass
    except Exception as e:
        logging.error(f"Voice stream error: {e}")


# ---------------------------------------------------------------------------
# Voice Converse  —  full STT → LLM (Sarvam) → TTS pipeline
# ---------------------------------------------------------------------------

class VoiceConverseRequest(BaseModel):
    audio: str = Field(..., description="Base64-encoded WAV audio (16kHz mono 16-bit)")
    conversation_id: Optional[str] = None


@app.post("/api/voice/converse")
async def api_voice_converse(body: VoiceConverseRequest):
    """Full voice roundtrip: STT → LLM → TTS using Sarvam AI.

    Accepts base64 WAV audio, transcribes it, generates a response via Sarvam
    LLM (or chat bridge fallback), synthesises speech, and returns both text
    and playback-ready audio.
    """
    if VOICE_ENGINE is None or not getattr(VOICE_ENGINE, "available", False):
        raise HTTPException(status_code=503, detail="STT engine not available (check SARVAM_API_KEY)")
    if JARVIS_TTS is None or not getattr(JARVIS_TTS, "available", False):
        raise HTTPException(status_code=503, detail="TTS engine not available (check SARVAM_API_KEY)")

    import base64
    import numpy as np

    # 1. Decode base64 → raw PCM float32
    try:
        raw = base64.b64decode(body.audio)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 audio")

    # Parse WAV header (assume 16kHz mono 16-bit)
    try:
        import wave
        import io as _io
        with wave.open(_io.BytesIO(raw), 'rb') as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            frames = wf.readframes(wf.getnframes())

        audio_int16 = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32767.0
        if n_channels > 1:
            audio_int16 = audio_int16.reshape(-1, n_channels).mean(axis=1)
    except Exception:
        raise HTTPException(status_code=400, detail="Could not parse WAV audio")

    # 2. STT via Sarvam
    try:
        transcript = await asyncio.to_thread(VOICE_ENGINE.transcribe, audio_int16)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"STT failed: {e}")

    if not transcript:
        raise HTTPException(status_code=400, detail="No speech detected — please try again")

    # 3. LLM via Sarvam chat completions (with automatic Groq fallback inside _call_sarvam)
    sarvam_model = os.getenv("SARVAM_MODEL", "sarvam-30b")
    messages = [
        {"role": "system", "content": "You are Jarvis, a helpful AI assistant. Respond conversationally and concisely. Use natural English."},
        {"role": "user", "content": transcript},
    ]
    try:
        response_text, _ = await asyncio.to_thread(_call_sarvam, sarvam_model, messages)
    except Exception as e:
        logger.warning("Sarvam LLM failed, falling back to CHAT_BRIDGE: %s", e)
        try:
            result = await asyncio.to_thread(CHAT_BRIDGE.process, transcript, body.conversation_id)
            response_text = result.get("message", "")
        except Exception as e2:
            raise HTTPException(status_code=502, detail=f"LLM call failed: {e2}")

    if not response_text:
        response_text = "I heard you, but could not generate a response. Please try again."

    # 4. TTS via Sarvam
    audio_bytes: Optional[bytes] = None
    try:
        prefs = JARVIS_VOICE_PREFS.get() if hasattr(JARVIS_VOICE_PREFS, "get") else {}
        audio_bytes = await asyncio.to_thread(
            JARVIS_TTS.synthesize,
            response_text,
            model=prefs.get("model", "bulbul:v3"),
            speed=prefs.get("speed", 1.0),
        )
    except Exception as e:
        logger.error(f"TTS synthesis failed: {e}")

    # 5. Return
    result = {
        "transcript": transcript,
        "response": response_text,
        "conversation_id": body.conversation_id,
    }
    if audio_bytes:
        result["audio"] = base64.b64encode(audio_bytes).decode("utf-8")

    return result


def _make_agent(loop: asyncio.AbstractEventLoop, allow_shell: bool = True) -> agent_core.Agent:
    """Create an agent_core.Agent wired to the existing LLM, event bus, and HITL broker."""
    from core import permissions as _cperms

    def agent_emit(channel: str, payload: dict) -> None:
        """Bridge agent events to the event bus (thread-safe)."""
        try:
            loop.call_soon_threadsafe(event_bus.publish, channel, payload)
        except Exception:
            pass

    def ask_human_bridge(question: str, context: str) -> str:
        """Synchronous HITL bridge: pauses the agent thread until the human answers."""
        try:
            future = asyncio.run_coroutine_threadsafe(
                broker.open_request({"question": question, "context": context, "category": "general"}),
                loop,
            )
            request_id, wait_future = future.result(timeout=10)
            answer = asyncio.run_coroutine_threadsafe(
                asyncio.wait_for(wait_future, timeout=settings.HITL_WAIT_TIMEOUT_SECONDS),
                loop,
            ).result(timeout=settings.HITL_WAIT_TIMEOUT_SECONDS + 5)
            return answer
        except Exception:
            return "I cannot answer that right now. Please try a different approach."

    def policy_gate(tool_name: str, args: dict) -> Optional[str]:
        """Check a tool call against the policy. Returns None to allow, or a denial string."""
        cap_actions = {
            "run_python": ("exec", "python"),
            "write_file": ("workspace", "write"),
            "read_file": ("workspace", "read"),
            "list_dir": ("workspace", "list"),
            "http_get": ("exec", "http_get"),
            "web_search": ("exec", "web_search"),
            "shell": ("exec", "shell"),
            "play_media": ("media", "play"),
            "open_browser": ("browser", "navigate"),
            "browser_navigate": ("browser", "navigate"),
            "browser_search": ("browser", "search"),
            "browser_extract": ("browser", "extract"),
            "browser_screenshot": ("browser", "screenshot"),
            "browser_type": ("browser", "type"),
            "browser_click": ("browser", "click"),
            "automate_browser": ("browser", "navigate"),
            "launch_app": ("browser", "open_app"),
            "send_whatsapp": ("browser", "navigate"),
            "post_linkedin": ("browser", "navigate"),
            "research_person": ("browser", "search"),
            "find_founders": ("browser", "search"),
            "ask_human": ("memory", "read"),
        }
        cap, act = cap_actions.get(tool_name, ("*", tool_name))
        decision = _cperms.decide(cap, act)
        if decision.policy == _cmodels.ApprovalDecision.FORBID:
            return f"Policy forbids {tool_name}: {decision.reason}"
        if decision.policy == _cmodels.ApprovalDecision.ASK:
            return f"Policy requires approval for {tool_name}: {decision.reason}. Use ask_human to request permission."
        return None

    return agent_core.Agent(
        llm_call=_agent_llm_call,
        runs_dir=DATA_DIR / "agent_runs",
        emit=agent_emit,
        ask_human=ask_human_bridge,
        allow_shell=allow_shell,
        gate=policy_gate,
    )


def _run_assistant_agent(run_id: str, message: str, loop: asyncio.AbstractEventLoop) -> None:
    """Run the agent in a background thread."""
    def runner():
        try:
            agent = _make_agent(loop, allow_shell=True)
            extra = memory.get_context_block()
            extra += """"""
            run = agent.run(goal=message, max_steps=40, extra=extra, run_id=run_id)
            assistant_store.update(run_id,
                status=run.status,
                final_answer=run.final_answer[:4000] if run.final_answer else "",
                error=run.error,
                steps=[s.__dict__ if hasattr(s, '__dict__') else {'tool': getattr(s, 'tool', ''), 'thought': getattr(s, 'thought', ''), 'observation': getattr(s, 'observation', '')[:500]} for s in (run.steps or [])][-10:],
            )
            loop.call_soon_threadsafe(event_bus.publish, "assistant", {
                "run_id": run_id, "status": run.status,
                "answer": run.final_answer[:4000] if run.final_answer else "",
                "error": run.error,
            })
        except Exception as exc:
            logger.exception("Assistant run %s failed", run_id)
            assistant_store.update(run_id, status="failed", error=str(exc))
            loop.call_soon_threadsafe(event_bus.publish, "assistant", {
                "run_id": run_id, "status": "failed", "error": str(exc),
            })

    threading.Thread(target=runner, name=f"assistant-{run_id}", daemon=True).start()


@app.post("/api/assistant/chat")
async def api_assistant_chat(body: ChatRequest):
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused (kill switch active).")
    msg = body.message.strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    
    run_id = body.run_id or uuid.uuid4().hex[:12]
    assistant_store.create(run_id, msg)
    loop = asyncio.get_running_loop()
    _run_assistant_agent(run_id, msg, loop)
    return {"status": "queued", "run_id": run_id}


@app.get("/api/assistant/run/{run_id}")
async def api_assistant_run(run_id: str):
    run = assistant_store.get(run_id)
    if not run:
        # Fallback: check the agent_core persistence directory
        try:
            agent = _make_agent(asyncio.get_running_loop())
            loaded = agent.load(run_id)
            if loaded:
                return {
                    "id": loaded.id,
                    "status": loaded.status,
                    "final_answer": loaded.final_answer[:4000] if loaded.final_answer else "",
                    "error": loaded.error,
                    "steps": [{'tool': getattr(s, 'tool', ''), 'thought': getattr(s, 'thought', ''), 'observation': getattr(s, 'observation', '')[:500]} for s in (loaded.steps or [])[-10:]],
                }
        except Exception:
            pass
        raise HTTPException(status_code=404, detail="Unknown run id")
    return run


# ===========================================================================
# Smart Text Features: parse, tone, ghostwriter, image gen
# ===========================================================================

# ---- Drafts persistence (rehydrated from the typed store) -----
# Tone samples are read fresh from the store at each use (no cached global).

# Restore drafts from SQLite
for d in _load_drafts():
    DRAFTS[d["id"]] = d

# ---- Request models -------------------------------------------------------
class ParseRequest(BaseModel):
    text: str = Field(..., description="Free text input to parse for dates/tasks.")

class ToneFeedRequest(BaseModel):
    samples: list[str] = Field(..., description="List of user's own posts to learn tone from.")

class PostGenerateRequest(BaseModel):
    story: Optional[str] = Field(None, description="A personal story/experience to base the post on.")
    topic: Optional[str] = Field(None, description="Topic or idea for the post.")
    style: str = Field("viral", description="'viral' for scroll-stopping, 'professional' for standard.")

class ImageGenRequest(BaseModel):
    prompt: str = Field(..., description="Description of the image to generate.")
    width: int = 1024
    height: int = 1024


def _build_tone_block() -> str:
    """Build a tone teaching block from stored samples."""
    samples = _load_tone_samples()
    if not samples:
        return (
            "No sample posts provided yet. Use the user's Brain voice policy: "
            "highly technical, strictly academic, professional, no emojis."
        )
    samples_text = "\n---\n".join(samples[-10:])  # last 10 samples
    return (
        "TONE REFERENCE: Study these posts written by the user. Replicate their "
        "exact writing style, sentence structure, vocabulary choices, line breaks, "
        "rhythm, and personality. Do NOT add emojis or change the tone.\n\n"
        f"{samples_text}"
    )


# ---- /api/parse: extract dates and tasks from free text -------------------
@app.post("/api/parse")
async def api_parse(body: ParseRequest):
    """Use the LLM to extract dates, tasks, deadlines from unstructured text."""
    llm = build_llm()
    prompt = (
        "You are a personal assistant. Extract all actionable items from the "
        "following text. Return a JSON object with:\n"
        '- "tasks": array of {task, priority(high/medium/low), due_date(ISO or null)}\n'
        '- "dates": array of {date(ISO), description}\n'
        '- "summary": a 1-line plain-text summary of the input\n\n'
        "Respond ONLY with valid JSON, no markdown fences.\n\n"
        f"INPUT:\n{body.text}"
    )
    try:
        response = await llm.ainvoke(prompt)
        raw = getattr(response, "content", str(response)).strip()
        # Strip markdown fences if the model wraps them
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = {"tasks": [], "dates": [], "summary": raw}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return parsed


# ---- /api/tone/feed: ingest user's sample posts --------------------------
@app.post("/api/tone/feed")
async def api_tone_feed(body: ToneFeedRequest):
    """Feed sample posts to teach the ghostwriter the user's exact tone."""
    added, total = STORE.settings.add_tone_samples([s for s in body.samples])
    logger.info("Tone store: ingested %d new samples (%d total)", added, total)
    event_bus.publish("tone", {"count": total, "added": added})
    return {"status": "ok", "added": added, "total": total}


@app.get("/api/tone/samples")
async def api_tone_samples():
    """Return all stored tone samples."""
    samples = _load_tone_samples()
    return {"samples": samples, "count": len(samples)}


@app.delete("/api/tone/clear")
async def api_tone_clear():
    """Clear all tone samples."""
    _clear_tone_samples()
    event_bus.publish("tone", {"count": 0, "added": 0})
    return {"status": "cleared"}


# ---- /api/posts/generate: ghostwriter (story->viral post) -----------------
@app.post("/api/posts/generate")
async def api_posts_generate(body: PostGenerateRequest):
    """Generate a LinkedIn post in the user's tone. Optionally from a story."""
    llm = build_llm()
    tone_block = _build_tone_block()

    if body.style == "viral":
        style_directive = (
            "Write a scroll-stopping, viral LinkedIn post. Use a strong hook in "
            "the first line that creates curiosity. Use short punchy paragraphs. "
            "Build tension. End with a takeaway or question that invites engagement. "
            "Make it feel authentic and personal — NOT corporate. NEVER use emojis."
        )
    else:
        style_directive = (
            "Write a professional, insightful LinkedIn post. Technical depth is "
            "welcome. Keep it concise but substantive. NEVER use emojis."
        )

    story_section = ""
    if body.story:
        story_section = f"\nSTORY/EXPERIENCE TO BASE THE POST ON:\n{body.story}\n"

    topic_section = ""
    if body.topic:
        topic_section = f"\nTOPIC: {body.topic}\n"

    prompt = (
        f"{style_directive}\n\n"
        f"USER PROFILE:\n{brain_as_prompt()}\n\n"
        f"{tone_block}\n\n"
        f"{topic_section}{story_section}\n"
        "Requirements:\n"
        "- 80 to 250 words.\n"
        "- Match the user's tone EXACTLY from the samples.\n"
        "- If a story is given, weave it into an engaging narrative.\n"
        "- Absolutely NO emojis, no hashtag spam.\n"
        "- Return ONLY the post text, nothing else."
    )

    try:
        response = await llm.ainvoke(prompt)
        post_text = _strip_emojis(getattr(response, "content", str(response)).strip())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    post_id = uuid.uuid4().hex
    _record_draft(post_id, topic=body.topic or body.story or "generated",
                  draft_text=post_text, status="pending_approval",
                  style=body.style, source="ghostwriter")
    return {"post_id": post_id, "post_text": post_text, "status": "pending_approval"}


# ---- /api/posts/image: generate image via Pollinations.ai (free) ----------
@app.post("/api/posts/image")
async def api_posts_image(body: ImageGenRequest):
    """
    Generate an image using Pollinations.ai — completely free, no API key needed.
    Returns the image URL directly (hotlinkable).
    """
    import urllib.parse
    encoded = urllib.parse.quote(body.prompt)
    # Pollinations.ai free endpoint: just construct the URL
    image_url = (
        f"https://image.pollinations.ai/prompt/{encoded}"
        f"?width={body.width}&height={body.height}&nologo=true"
    )
    # Verify the URL is reachable (Pollinations generates on-the-fly)
    try:
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            resp = await client.head(image_url)
            if resp.status_code >= 400:
                raise HTTPException(status_code=502, detail="Pollinations.ai returned an error.")
    except httpx.TimeoutException:
        # Pollinations can be slow — return URL anyway, it generates lazily
        pass
    except HTTPException:
        raise
    except Exception:
        pass  # return the URL regardless; browser will trigger generation

    return {"image_url": image_url, "prompt": body.prompt}


# ===========================================================================
# Tasks & Deadlines: persistent store + NL commands + 15-day planner
# ===========================================================================
def _rollover_missed():
    """Auto-rollover: overdue incomplete tasks are flagged but their original due dates are preserved."""
    from datetime import date as Date
    today = Date.today().isoformat()
    tasks = _load_tasks()
    changed = False
    for t in tasks:
        if t.get("status", "todo") != "done" and t.get("due_date") and t["due_date"] < today:
            if not t.get("rolled_over"):
                t["rolled_over"] = True
                changed = True
    if changed:
        _save_tasks(tasks)


def _get_tasks_structured() -> dict:
    """Return tasks grouped for the dashboard: by timeline + by status (kanban)."""
    from datetime import date as Date
    _rollover_missed()
    tasks = _load_tasks()
    today = Date.today().isoformat()

    # Timeline grouping
    overdue, today_tasks, upcoming, no_date = [], [], [], []
    # Kanban grouping
    todo, in_progress, done = [], [], []

    priority_order = {"high": 0, "medium": 1, "low": 2}

    for t in tasks:
        status = t.get("status", "todo")
        # Kanban
        if status == "done":
            done.append(t)
        elif status == "in_progress":
            in_progress.append(t)
        else:
            todo.append(t)

        # Timeline (only active tasks)
        if status == "done":
            continue
        if not t.get("due_date"):
            no_date.append(t)
        elif t["due_date"] < today:
            overdue.append(t)
        elif t["due_date"] == today:
            today_tasks.append(t)
        else:
            upcoming.append(t)

    # Sort by priority then date
    def sort_key(x):
        return (priority_order.get(x.get("priority", "medium"), 1), x.get("due_date") or "9999")

    overdue.sort(key=sort_key)
    today_tasks.sort(key=sort_key)
    upcoming.sort(key=sort_key)
    no_date.sort(key=sort_key)
    done.sort(key=lambda x: x.get("completed_at", ""), reverse=True)

    return {
        "timeline": {"overdue": overdue, "today": today_tasks, "upcoming": upcoming, "no_date": no_date},
        "kanban": {"todo": todo, "in_progress": in_progress, "done": done[-20:]},
        "all_active": overdue + today_tasks + upcoming + no_date,
    }


class TaskCommand(BaseModel):
    command: str

class TaskUpdate(BaseModel):
    task: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None

class TaskStatusUpdate(BaseModel):
    status: str  # todo | in_progress | done


@app.get("/api/tasks")
async def api_tasks():
    return _get_tasks_structured()


class TaskCreate(BaseModel):
    task: str
    due_date: Optional[str] = None
    priority: str = "medium"
    notes: Optional[str] = None


@app.post("/api/tasks/add")
async def api_tasks_add(body: TaskCreate):
    """Direct task creation — no LLM needed. Fallback if command endpoint fails."""
    new_task = {
        "id": uuid.uuid4().hex[:8],
        "task": body.task.strip(),
        "due_date": body.due_date,
        "priority": body.priority,
        "notes": body.notes or "",
        "status": "todo",
        "created_at": _now_iso(),
    }
    tasks = _load_tasks()
    tasks.append(new_task)
    _save_tasks(tasks)
    event_bus.publish("task", {"action": "add", "task": new_task})
    return {"status": "ok", "action": "add", "task": new_task, "message": f"Added: {new_task['task']}"}


@app.post("/api/tasks/command")
async def api_tasks_command(body: TaskCommand):
    """Parse a natural language command via Groq and execute it."""
    from datetime import date as Date
    llm = build_llm()
    today = Date.today().isoformat()

    tasks = _load_tasks()
    task_ctx = "\n".join(
        f"  id={t['id']} | task={t['task']} | due={t.get('due_date','none')} | priority={t.get('priority','medium')} | status={t.get('status','todo')}"
        for t in tasks if t.get("status", "todo") != "done"
    ) or "  (no tasks yet)"

    prompt = f"""You are a task parser that extracts ALL actions from a user's message. Today is {today}.

EXISTING ACTIVE TASKS:
{task_ctx}

USER MESSAGE: "{body.command}"

RULES:
- The user may mention MULTIPLE tasks, deadlines, or actions in a single message. Extract ALL of them.
- For each distinct task/action mentioned, create a separate object.
- Actions: "add" (new task), "remove" (delete existing), "complete" (mark done), "update" (change date/priority), "in_progress"
- For "add": extract the task description exactly as the user stated it. Interpret relative dates (tomorrow={today} + 1 day, next Monday, July 5, etc).
- If the user provides extra details, context, or long descriptions for a task, capture them fully in the "notes" field.
- For "remove"/"complete"/"update": match target_id from existing tasks by description similarity.
- Default priority is "medium" unless user says otherwise.
- If user says "remind me about X after Y days" or "after 4 days remind me about X", calculate the date.

Return a JSON array of action objects:
[{{"action":"add","task":"...","due_date":"YYYY-MM-DD or null","priority":"medium","target_id":null,"notes":"..."}}, ...]

Example: "I have a meeting tomorrow about the Q3 report, and remove the old task" → 2 objects: one add (with notes about Q3 report), one remove.

Return ONLY valid JSON array. No text, no fences."""

    try:
        response = await llm.ainvoke(prompt)
        raw = getattr(response, "content", str(response)).strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        parsed = json.loads(raw)
        # Normalize: if LLM returns a single object, wrap in array
        if isinstance(parsed, dict):
            parsed = [parsed]
    except json.JSONDecodeError:
        return {"status": "error", "message": "Could not parse LLM response. Try simpler phrasing."}
    except Exception as exc:
        logger.warning("Task command LLM call failed: %s", exc)
        return {"status": "error", "message": f"LLM error: {exc}. Check your GROQ_API_KEY."}

    # Execute each action
    results = []
    for item in parsed:
        action = item.get("action", "list")
        try:
            if action == "add":
                new_task = {
                    "id": uuid.uuid4().hex[:8],
                    "task": item.get("task", ""),
                    "due_date": item.get("due_date"),
                    "priority": item.get("priority", "medium"),
                    "notes": item.get("notes", ""),
                    "status": "todo",
                    "created_at": _now_iso(),
                }
                task_name = new_task["task"].strip().lower()
                # Dedup guard: skip if same task+date already exists
                is_dupe = any(
                    t["task"].strip().lower() == task_name and
                    t.get("due_date") == new_task["due_date"] and
                    t.get("status", "todo") != "done"
                    for t in tasks
                )
                if new_task["task"] and not is_dupe:
                    tasks.append(new_task)
                    event_bus.publish("task", {"action": "add", "task": new_task})
                    results.append({"action": "add", "task": new_task})

            elif action in ("complete", "in_progress"):
                tid = item.get("target_id")
                new_status = "done" if action == "complete" else "in_progress"
                for t in tasks:
                    if t["id"] == tid:
                        t["status"] = new_status
                        if new_status == "done": t["completed_at"] = _now_iso()
                        event_bus.publish("task", {"action": "update", "task": t})
                        results.append({"action": action, "task": t})
                        break

            elif action == "remove":
                tid = item.get("target_id")
                before = len(tasks)
                tasks[:] = [t for t in tasks if t["id"] != tid]
                if len(tasks) < before:
                    event_bus.publish("task", {"action": "remove", "id": tid})
                    results.append({"action": "remove", "id": tid})

            elif action == "update":
                tid = item.get("target_id")
                for t in tasks:
                    if t["id"] == tid:
                        if item.get("due_date"): t["due_date"] = item["due_date"]
                        if item.get("priority"): t["priority"] = item["priority"]
                        if item.get("task"): t["task"] = item["task"]
                        event_bus.publish("task", {"action": "update", "task": t})
                        results.append({"action": "update", "task": t})
                        break
        except Exception:
            continue

    if results:
        _save_tasks(tasks)
    msg = f"Processed {len(results)} action(s): " + ", ".join(r["action"] for r in results)
    return {"status": "ok", "results": results, "message": msg}


@app.patch("/api/tasks/{task_id}")
async def api_task_update(task_id: str, body: TaskUpdate):
    tasks = _load_tasks()
    for t in tasks:
        if t["id"] == task_id:
            if body.task is not None: t["task"] = body.task
            if body.due_date is not None: t["due_date"] = body.due_date
            if body.priority is not None: t["priority"] = body.priority
            if body.notes is not None: t["notes"] = body.notes
            if body.status is not None:
                t["status"] = body.status
                if body.status == "done": t["completed_at"] = _now_iso()
            _save_tasks(tasks)
            event_bus.publish("task", {"action": "update", "task": t})
            return {"status": "ok", "task": t}
    raise HTTPException(status_code=404, detail="Task not found")


@app.patch("/api/tasks/{task_id}/status")
async def api_task_status(task_id: str, body: TaskStatusUpdate):
    """Quick status update for drag-and-drop Kanban."""
    tasks = _load_tasks()
    for t in tasks:
        if t["id"] == task_id:
            t["status"] = body.status
            if body.status == "done": t["completed_at"] = _now_iso()
            _save_tasks(tasks)
            event_bus.publish("task", {"action": "update", "task": t})
            return {"status": "ok", "task": t}
    raise HTTPException(status_code=404, detail="Task not found")


@app.delete("/api/tasks/{task_id}")
async def api_task_delete(task_id: str):
    tasks = _load_tasks()
    before = len(tasks)
    tasks[:] = [t for t in tasks if t["id"] != task_id]
    if len(tasks) < before:
        _save_tasks(tasks)
        event_bus.publish("task", {"action": "remove", "id": task_id})
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="Task not found")


# ===========================================================================
# Ideas: a parking lot for things you might do when you have time
# ===========================================================================

class IdeaCreate(BaseModel):
    idea: str
    tags: Optional[list[str]] = None


@app.get("/api/ideas")
async def api_ideas():
    return {"ideas": _load_ideas()}


@app.post("/api/ideas")
async def api_idea_add(body: IdeaCreate):
    new_idea = {
        "id": uuid.uuid4().hex[:8],
        "idea": body.idea.strip(),
        "tags": body.tags or [],
        "created_at": _now_iso(),
    }
    _save_idea(new_idea)
    event_bus.publish("idea", {"action": "add", "idea": new_idea})
    return {"status": "ok", "idea": new_idea}


@app.delete("/api/ideas/{idea_id}")
async def api_idea_delete(idea_id: str):
    exists = any(i["id"] == idea_id for i in _load_ideas())
    if exists:
        _delete_idea(idea_id)
        event_bus.publish("idea", {"action": "remove", "id": idea_id})
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="Idea not found")


@app.get("/api/tasks/summary")
async def api_tasks_summary():
    """Daily summary: what's due today, what's in progress, streak count."""
    from datetime import date as Date, timedelta
    today = Date.today().isoformat()
    _rollover_missed()
    tasks = _load_tasks()

    due_today = [t for t in tasks if t.get("due_date") == today and t.get("status", "todo") != "done"]
    in_progress = [t for t in tasks if t.get("status") == "in_progress"]
    done_today = [t for t in tasks if t.get("completed_at", "").startswith(today)]

    # This week = completions in the last 7 days (rolling week).
    week_ago = (Date.today() - timedelta(days=6)).isoformat()
    completed_this_week = [t for t in tasks
                           if (t.get("completed_at", "") or "") >= week_ago
                           and t.get("status") == "done"]

    # Calculate streak: consecutive days with at least 1 completion
    streak = 0
    check_date = Date.today()
    while True:
        d_str = check_date.isoformat()
        if any(t.get("completed_at", "").startswith(d_str) for t in tasks):
            streak += 1
            check_date -= timedelta(days=1)
        else:
            break

    total_done = sum(1 for t in tasks if t.get("status") == "done")
    total_active = sum(1 for t in tasks if t.get("status", "todo") != "done")

    return {
        "date": today,
        "due_today": due_today,
        "in_progress": in_progress,
        # done_today is kept for back-compat; completed_today mirrors the JS contract.
        "done_today": done_today,
        "completed_today": len(done_today),
        "completed_this_week": len(completed_this_week),
        "streak": streak,
        "total_done": total_done,
        "total_active": total_active,
    }


@app.get("/api/tasks/plan")
async def api_tasks_plan():
    """Generate or return a 15-day plan. Re-generates if tasks changed since last plan."""
    plan = _load_plan()
    # Check if plan is stale (tasks changed since plan was generated)
    tasks = _load_tasks()
    task_hash = str(len(tasks)) + "|" + "|".join(t.get("id","") for t in tasks if t.get("status","todo") != "done")
    if plan.get("task_hash") == task_hash and plan.get("days"):
        return plan
    # Generate fresh plan
    return await _generate_plan()


@app.post("/api/tasks/plan")
async def api_tasks_replan():
    """Force re-generate the 15-day plan."""
    return await _generate_plan()


async def _generate_plan() -> dict:
    from datetime import date as Date, timedelta, date
    today = Date.today()
    llm = build_llm()

    active = [t for t in _load_tasks() if t.get("status", "todo") != "done"]
    if not active:
        plan = {"days": [], "generated_at": _now_iso(), "task_hash": "0|"}
        _save_plan(plan)
        return plan

    tasks_text = "\n".join(
        f"- id={t['id']} | {t['task']} | due={t.get('due_date','flexible')} | priority={t.get('priority','medium')} | status={t.get('status','todo')}"
        for t in active
    )

    days_text = ", ".join((today + timedelta(days=i)).isoformat() for i in range(15))

    prompt = f"""You are an expert productivity planner with deep knowledge of software development cycles, competition deadlines, and knowledge work scheduling. Today is {today.isoformat()} (day 1 of the 15-day window).

ACTIVE TASKS TO SCHEDULE:
{tasks_text}

AVAILABLE DAYS (next 15): {days_text}

PLANNING RULES (follow strictly, in priority order):

1. DEADLINE PROXIMITY — Tasks due sooner must appear EARLIER. A task due in 2 days goes on day 1-2. A task due in 60 days should NOT appear in the first week at all.

2. URGENCY SCORING — Assign each task a score:
   - days_until_due = (due_date - today) if due_date else 99
   - urgency = (priority_weight * 3) / max(days_until_due, 1)
     where priority_weight: high=3, medium=2, low=1
   Schedule higher urgency tasks first.

3. PREPARATION BUFFER — For events/hackathons/competitions, schedule prep work 3-7 days BEFORE the deadline, not on the day itself. e.g. if hackathon is Jul 3, schedule "prep for Flowzint hackathon" on Jun 30 - Jul 2.

4. TODAY'S TASKS — Tasks already in_progress or due today MUST appear on {today.isoformat()}.

5. NO EARLY SCHEDULING OF DISTANT TASKS — Tasks due 30+ days away should not appear in the first 7 days unless they require long preparation. September deadlines should NOT appear in the first week.

6. TASK LOAD — Max 3 meaningful tasks per day. Don't overload one day.

7. FLEXIBLE TASKS (no due date) — Fill gaps in lightly-loaded days, prefer lower-urgency days.

OUTPUT: JSON array only — [{{"date":"YYYY-MM-DD","tasks":[{{"id":"<task_id>","task":"<task_name>"}}]}}]
- Each task appears EXACTLY ONCE across all days.
- Only include days that have tasks.
- No text, no explanation, no fences."""

    try:
        response = await llm.ainvoke(prompt)
        raw = getattr(response, "content", str(response)).strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        days = json.loads(raw)
        # Deduplicate: each task id should appear only once across all days
        seen_ids: set[str] = set()
        clean_days = []
        for day in days:
            unique_tasks = []
            for t in day.get("tasks", []):
                if t.get("id") and t["id"] not in seen_ids:
                    seen_ids.add(t["id"])
                    unique_tasks.append(t)
            if unique_tasks:
                clean_days.append({"date": day["date"], "tasks": unique_tasks})
        days = clean_days
    except Exception as exc:
        logger.warning("Plan generation failed: %s", exc)
        # Fallback: urgency-sorted scheduling
        from datetime import timedelta as td
        pw = {"high": 3, "medium": 2, "low": 1}

        def urgency(t):
            if t.get("due_date"):
                diff = max((date.fromisoformat(t["due_date"]) - today).days, 1)
            else:
                diff = 99
            return pw.get(t.get("priority", "medium"), 2) * 3 / diff

        sorted_tasks = sorted(active, key=urgency, reverse=True)
        day_map: dict[str, list] = {}
        slot = 0
        for t in sorted_tasks:
            if t.get("due_date"):
                due = date.fromisoformat(t["due_date"])
                # Place 1-2 days before due (buffer), but not beyond our 15-day window
                target_days_before = min(max((due - today).days - 1, 0), 14)
            else:
                # No date — fill in after urgent tasks, max day 10
                target_days_before = min(slot + 5, 14)
                slot += 1
            d = (today + timedelta(days=target_days_before)).isoformat()
            day_map.setdefault(d, []).append({"id": t["id"], "task": t["task"]})

        days = [{"date": d, "tasks": ts} for d, ts in sorted(day_map.items())]

    task_hash = str(len(TASKS)) + "|" + "|".join(t.get("id","") for t in active)
    plan = {"days": days, "generated_at": _now_iso(), "task_hash": task_hash}
    _save_plan(plan)
    event_bus.publish("plan", plan)
    return plan


# ===========================================================================
# Browser Command engine (no LLM)
# ===========================================================================
class BrowserCommandRequest(BaseModel):
    command: str = Field(..., description="Plain-English command, e.g. 'open youtube', 'gh tokio', 'maps coffee near me'.")
    execute: bool = Field(True, description="If false, only parse and preview the URL without opening the browser.")


@app.post("/api/browser/command")
async def api_browser_command(body: BrowserCommandRequest):
    """
    Parse + (optionally) execute a browser command.

    If the command requires real page interaction (send message, type, click),
    it delegates to browser_automation. Otherwise it opens a URL via Brave.
    """
    import re as _re
    # Detect commands that need real automation (not just URL opening)
    _AUTOMATION_PATTERNS = _re.compile(
        r"\b(send|message|type|click|fill|compose|reply|write\s+to|submit)\b", _re.I
    )
    if body.execute and _AUTOMATION_PATTERNS.search(body.command):
        import browser_automation
        result = await asyncio.to_thread(browser_automation.automate_browser, body.command)
        event_bus.publish("browser", {
            "action": "automate", "command": body.command, "ok": result.get("ok")
        })
        return {
            "command": body.command,
            "parsed": {"action": "automate", "url": "", "engine": "playwright", "note": ""},
            "executed": result.get("ok", False),
            "result": result,
        }

    parsed = browser_router.parse_command(body.command)
    result = None
    if body.execute and parsed.action != "unknown":
        # Run in a thread so the stdlib webbrowser call (which can do a brief
        # IPC handshake) never blocks the event loop.
        result = await asyncio.to_thread(
            browser_router.execute, parsed, DATA_DIR / "browser"
        )
        _add_browser_recent({
            "command": body.command.strip(),
            "action": parsed.action,
            "url": parsed.url,
            "engine": parsed.engine,
            "ok": bool(result.ok),
            "ts": _now_iso(),
            **({"file_path": result.file_path} if result.file_path else {}),
        })
        event_bus.publish("browser", {
            "command": body.command.strip(),
            "action": parsed.action,
            "url": parsed.url,
            "ok": bool(result.ok),
            "engine": parsed.engine,
        })
    return {
        "command": body.command,
        "parsed": {
            "action": parsed.action,
            "url": parsed.url,
            "engine": parsed.engine,
            "note": parsed.note,
        },
        "executed": bool(body.execute and result and result.ok),
        "result": ({
            "ok": result.ok,
            "action": result.action,
            "url": result.url,
            "engine": result.engine,
            "note": result.note,
            "file_path": result.file_path,
            "has_text": bool(result.text),
            "text": (result.text or "")[:4000],
            "error": result.error,
            "ts": result.ts,
        } if result else None),
    }


@app.get("/api/browser/capabilities")
async def api_browser_capabilities():
    """Return supported commands + all automation tiers."""
    import browser_automation
    caps = browser_router.capabilities()
    caps["recents"] = _load_browser_recents()
    caps["automation"] = browser_automation.capabilities()
    caps["browser_use_available"] = getattr(browser_automation, "BROWSER_USE_AVAILABLE", False)
    return caps


@app.get("/api/browser/recents")
async def api_browser_recents():
    return {"recents": _load_browser_recents()}


@app.delete("/api/browser/recents")
async def api_browser_clear_recents():
    _clear_browser_recents()
    event_bus.publish("browser", {"action": "clear_recents"})
    return {"status": "cleared"}


# ===========================================================================
# Media engine — actually plays songs/video (not just a search URL)
# ===========================================================================
class MediaCommandRequest(BaseModel):
    command: str = Field(..., description="e.g. 'play bohemian rhapsody', 'pause', 'volume up'")
    execute: bool = True


class AutomateRequest(BaseModel):
    instruction: str = Field(..., description="e.g. 'send whatsapp to Hetvi Hi'")


@app.post("/api/browser/automate")
async def api_browser_automate(body: AutomateRequest):
    """Real browser automation: type, click, send messages — not just open URLs.
    Automatically picks the best tier: browser-use agent > Playwright CDP > webbrowser."""
    import browser_automation
    result = await asyncio.to_thread(browser_automation.automate_browser, body.instruction)
    event_bus.publish("browser", {"action": "automate", "instruction": body.instruction, "ok": result.get("ok")})
    return result


@app.post("/api/media/command")
async def api_media_command(body: MediaCommandRequest):
    """Parse + (optionally) execute a media command. Resolves and PLAYS the
    real track via media_router rather than opening a search page."""
    parsed = media_router.parse_command(body.command)
    result = None
    if body.execute and parsed.action != "unknown":
        # Resolution + playback can touch the network/subprocess, so off-thread.
        result = await asyncio.to_thread(media_router.execute, parsed)
        event_bus.publish("media", {
            "command": body.command.strip(),
            "action": result.action,
            "title": result.title,
            "backend": result.backend,
            "ok": bool(result.ok),
        })
    return {
        "command": body.command,
        "parsed": {
            "action": parsed.action,
            "query": parsed.query,
            "provider": parsed.provider,
            "note": parsed.note,
        },
        "executed": bool(body.execute and result and result.ok),
        "result": result.as_dict() if result else None,
    }


@app.get("/api/media/capabilities")
async def api_media_capabilities():
    caps = media_router.capabilities()
    caps["now_playing"] = media_router.now_playing()
    return caps


@app.get("/api/media/now_playing")
async def api_media_now_playing():
    return {"now_playing": media_router.now_playing()}


# ===========================================================================
# Autonomous agent — the long-running, tool-using "Jarvis" loop
# ===========================================================================
AGENT_RUNS_DIR = DATA_DIR / "agent_runs"
AGENT_RUNS_DIR.mkdir(parents=True, exist_ok=True)


class AgentRunRequest(BaseModel):
    goal: str = Field(..., description="What you want the agent to accomplish.")
    max_steps: int = Field(40, ge=1, le=300)
    allow_shell: bool = False
    extra: str = ""


def _make_agent(
    loop: asyncio.AbstractEventLoop,
    allow_shell: bool,
    tool_permissions: Optional[ToolPermissions] = None,
    auto_confirm: bool = False,
) -> "agent_core.Agent":
    """Build an Agent whose emit/ask_human hooks marshal back onto the main
    event loop from the worker thread the loop runs in."""

    def emit(channel: str, payload: dict) -> None:
        try:
            loop.call_soon_threadsafe(event_bus.publish, channel, payload)
        except Exception:
            pass

    def ask_human(question: str, context: str = "") -> str:
        meta = {"question": question, "context": context, "category": "agent"}
        fut = asyncio.run_coroutine_threadsafe(broker.open_request(meta), loop)
        _request_id, future = fut.result(timeout=30)
        answer = asyncio.run_coroutine_threadsafe(
            asyncio.wait_for(future, timeout=settings.HITL_WAIT_TIMEOUT_SECONDS), loop
        ).result()
        return answer

    # --- capability gate: policy + audit + kill switch -------------------
    # Maps each agent tool to a (capability, action) the policy table understands.
    _TOOL_CAPS = {
        "shell": ("exec", "shell"),
        "run_python": ("exec", "python"),
        "web_search": ("exec", "web_search"),
        "http_get": ("exec", "http_get"),
        "write_file": ("workspace", "write"),
        "read_file": ("workspace", "read"),
        "list_dir": ("workspace", "list"),
        "open_browser": ("browser", "open_app"),
        "launch_app": ("browser", "open_app"),
        "automate_browser": ("browser", "submit"),   # sends msgs / posts -> ASK
        "browser_navigate": ("browser", "navigate"),
        "browser_click": ("browser", "click"),
        "browser_type": ("browser", "type"),
        "browser_extract": ("browser", "extract"),
        "browser_screenshot": ("browser", "screenshot"),
        "play_media": ("media", "play"),
        "send_whatsapp": ("browser", "message"),
        "post_linkedin": ("browser", "publish"),
        "research_person": ("browser", "search"),
        "find_founders": ("browser", "search"),
        "extract_data": ("browser", "extract"),
        "ask_human": ("memory", "read"),   # HITL itself is always permitted
        "finish": ("memory", "read"),      # terminal, always permitted
    }

    def gate(tool_name: str, args: dict) -> Optional[str]:
        # 1. Kill switch: pause ALL autonomous tool execution.
        if _is_paused():
            _caudit.record(core_db, actor="agent", action=f"tool.{tool_name}",
                           target=tool_name, outcome="denied", detail="kill switch active")
            return ("[BLOCKED] Autonerve is paused (kill switch active). No autonomous "
                    "actions run until it is resumed from the dashboard.")

        # 2. Enforce Jarvis's per-tool settings before the general risk policy.
        jarvis_requires_approval = False
        if tool_permissions is not None:
            jarvis_decision = tool_permissions.decide(tool_name)
            if not jarvis_decision.allowed:
                _caudit.record(
                    core_db, actor="agent", action=f"tool.{tool_name}",
                    target=tool_name, outcome="denied", detail=jarvis_decision.reason,
                )
                return f"[BLOCKED] {jarvis_decision.reason}"
            jarvis_requires_approval = jarvis_decision.require_approval and not auto_confirm

        # Shell still requires explicit availability at the run level. Jarvis
        # then applies the same approval policy as every other tool.
        if tool_name == "shell":
            if not allow_shell:
                _caudit.record(core_db, actor="agent", action="exec.shell", target="shell",
                               outcome="denied", detail="allow_shell=false for this run")
                return "[BLOCKED] shell is disabled for this run (allow_shell was not set)."
            if tool_permissions is None:
                _caudit.record(core_db, actor="agent", action="exec.shell", target="shell",
                               outcome="ok", detail="allow_shell pre-approved for run",
                               meta={"args": str(args)[:500]})
                return None

        cap, act = _TOOL_CAPS.get(tool_name, ("unknown", tool_name))
        decision = _cperms.decide(cap, act)
        policy = decision.policy
        if policy != _cmodels.ApprovalDecision.FORBID:
            if auto_confirm:
                policy = _cmodels.ApprovalDecision.AUTO
            elif jarvis_requires_approval:
                policy = _cmodels.ApprovalDecision.ASK

        if policy == _cmodels.ApprovalDecision.AUTO:
            return None  # safe / read-only — allow silently

        if policy == _cmodels.ApprovalDecision.NOTIFY:
            _caudit.record(core_db, actor="agent", action=f"{cap}.{act}",
                           target=tool_name, outcome="ok",
                           detail=_cperms.describe(decision, tool_name),
                           meta={"args": str(args)[:500]})
            return None  # allowed, but recorded

        if policy == _cmodels.ApprovalDecision.FORBID:
            _caudit.record(core_db, actor="agent", action=f"{cap}.{act}",
                           target=tool_name, outcome="denied", detail="forbidden by policy")
            return f"[BLOCKED] '{act}' is forbidden by policy and will not run."

        # ASK: real-world side effect. Pause this run and wait for your decision
        # in the Inbox. Approving resumes the action; rejecting/timeout blocks it.
        try:
            ap = STORE.approvals.create(
                action=f"{tool_name}: {act}", question=f"Approve autonomous '{act}'?",
                category=cap, decision_policy=policy, context=str(args)[:1000],
            )
        except Exception:
            ap = None
        _caudit.record(core_db, actor="agent", action=f"{cap}.{act}",
                       target=tool_name, outcome="ask",
                       detail="paused for your approval", meta={"args": str(args)[:500]})
        if ap is not None:
            loop.call_soon_threadsafe(event_bus.publish, "inbox",
                                      {"action": "new_approval", "id": ap.id})
            try:
                fut = asyncio.run_coroutine_threadsafe(
                    approval_broker.open(ap.id), loop).result(timeout=30)
                approved = asyncio.run_coroutine_threadsafe(
                    asyncio.wait_for(fut, timeout=settings.HITL_WAIT_TIMEOUT_SECONDS),
                    loop).result()
            except Exception:
                approved = False
            if approved:
                _caudit.record(core_db, actor="user", action=f"{cap}.{act}",
                               target=tool_name, outcome="ok", detail="approved in Inbox")
                return None  # let the tool run
            _caudit.record(core_db, actor="user", action=f"{cap}.{act}",
                           target=tool_name, outcome="denied", detail="rejected/timed out in Inbox")
            return f"[BLOCKED] You did not approve '{act}'. Choose a different approach."
        return (f"[BLOCKED] '{act}' needs your approval (policy: ASK) but the Inbox is "
                f"unavailable. Choose a safe alternative or finish and surface this.")

    return agent_core.Agent(
        llm_call=_agent_llm_call,
        runs_dir=AGENT_RUNS_DIR,
        emit=emit,
        ask_human=ask_human,
        allow_shell=allow_shell,
        gate=gate,
    )


def _load_agent_run(run_id: str) -> Optional[dict[str, Any]]:
    p = AGENT_RUNS_DIR / f"{run_id}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


@app.post("/api/agent/run")
async def api_agent_run(body: AgentRunRequest):
    """Start a long-running autonomous run in the background and return its id.
    Poll GET /api/agent/{id} or watch the SSE stream for live progress."""
    if _is_paused():
        raise HTTPException(status_code=409, detail="Autonerve is paused (kill switch active). Resume to run the agent.")
    loop = asyncio.get_running_loop()
    agent = _make_agent(loop, body.allow_shell)
    run_id = uuid.uuid4().hex[:12]

    def _runner():
        try:
            agent.run(body.goal, max_steps=body.max_steps,
                      extra=memory.get_context_block() + "\n\n" + brain_as_prompt() + "\n\n" + (body.extra or ""),
                      run_id=run_id)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Agent run %s crashed: %s", run_id, exc)

    import threading

    threading.Thread(target=_runner, name=f"agent-{run_id}", daemon=True).start()
    logger.info("Started agent run %s (max_steps=%s)", run_id, body.max_steps)
    return {"run_id": run_id, "status": "started", "goal": body.goal}


@app.get("/api/agent/runs")
async def api_agent_runs():
    runs = []
    for p in sorted(AGENT_RUNS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        data = _load_agent_run(p.stem)
        if data:
            runs.append({
                "id": data.get("id"),
                "goal": data.get("goal"),
                "status": data.get("status"),
                "steps": len(data.get("steps", [])),
                "created": data.get("created"),
                "updated": data.get("updated"),
            })
    return {"runs": runs}


@app.get("/api/agent/capabilities")
async def api_agent_capabilities():
    tools = agent_core.default_tools()
    return {
        "tools": [
            {"name": t.name, "description": t.description, "params": t.params}
            for t in tools.values()
        ],
        "llm_provider": settings.LLM_PROVIDER,
    }


@app.get("/api/agent/{run_id}")
async def api_agent_get(run_id: str):
    data = _load_agent_run(run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="No such agent run.")
    return data


# ===========================================================================
# Memory — the agent's living knowledge of the user
# ===========================================================================
class MemoryUpdateRequest(BaseModel):
    path: str = Field(..., description="dot-path e.g. 'profile.name'")
    value: Any


class OnboardingAnswerRequest(BaseModel):
    key: str
    answer: str


class AddFactRequest(BaseModel):
    fact: str
    source: str = "manual"


class AddContactRequest(BaseModel):
    name: str
    relation: str = ""
    notes: str = ""


@app.get("/api/memory")
async def api_memory_get():
    return memory.get_memory()


@app.get("/api/memory/context")
async def api_memory_context():
    return {"context": memory.get_context_block()}


@app.post("/api/memory/update")
async def api_memory_update(body: MemoryUpdateRequest):
    mem = memory.update_field(body.path, body.value)
    return {"status": "ok", "memory": mem}


@app.post("/api/memory/fact")
async def api_memory_add_fact(body: AddFactRequest):
    mem = memory.add_fact(body.fact, body.source)
    return {"status": "ok", "facts_count": len(mem["facts"])}


@app.post("/api/memory/contact")
async def api_memory_add_contact(body: AddContactRequest):
    mem = memory.add_contact(body.name, body.relation, body.notes)
    return {"status": "ok", "contacts": mem["contacts"]}


@app.get("/api/memory/onboarding")
async def api_memory_onboarding():
    """Get the next onboarding question, or null if complete."""
    q = memory.get_next_onboarding_question()
    if q is None:
        return {"complete": True, "question": None, "key": None}
    return {"complete": False, "key": q[0], "question": q[1]}


@app.post("/api/memory/onboarding")
async def api_memory_onboarding_answer(body: OnboardingAnswerRequest):
    mem = memory.process_onboarding_answer(body.key, body.answer)
    nxt = memory.get_next_onboarding_question()
    return {
        "status": "ok",
        "next": {"key": nxt[0], "question": nxt[1]} if nxt else None,
        "complete": nxt is None,
    }


# ===========================================================================
# v3 Memory System API (unified knowledge graph)
# ===========================================================================

class MemoryV3ItemCreate(BaseModel):
    content: str
    category: str = "general"
    short_summary: str = ""
    subcategory: str = ""
    tags: str = "[]"
    importance: int = 2
    confidence: float = 1.0
    source: str = "manual"
    conversation_id: str = ""
    message_index: int = -1

class MemoryV3ItemUpdate(BaseModel):
    content: Optional[str] = None
    short_summary: Optional[str] = None
    category: Optional[str] = None
    subcategory: Optional[str] = None
    tags: Optional[str] = None
    importance: Optional[int] = None
    confidence: Optional[float] = None
    is_pinned: Optional[int] = None
    is_archived: Optional[int] = None
    confirmed_by_user: Optional[int] = None

class MemoryV3SuggestionCreate(BaseModel):
    content: str
    short_summary: str = ""
    category: str = "general"
    reason: str = ""
    source_type: str = "observation"
    confidence: float = 0.0
    conversation_id: str = ""
    message_index: int = -1

class MemoryV3EdgeCreate(BaseModel):
    source_id: str
    target_id: str
    relation_type: str = "related"
    weight: float = 1.0
    note: str = ""

class MemoryV3EntityUpsert(BaseModel):
    name: str
    kind: str = "person"
    attributes: Optional[dict] = None

class MemoryV3ConflictResolve(BaseModel):
    resolution: str

class MemoryV3LinkRef(BaseModel):
    ref_type: str
    ref_id: str


@app.get("/api/v3/memory/dashboard")
async def api_v3_memory_dashboard():
    return MEMORY_V3.dashboard()


@app.get("/api/v3/memory/items")
async def api_v3_memory_list(category: Optional[str] = None,
                              pinned_only: bool = False,
                              archived: bool = False,
                              limit: int = 100, offset: int = 0):
    items = MEMORY_V3.list_items(category=category, pinned_only=pinned_only,
                                  archived=archived, limit=limit, offset=offset)
    return {"items": [i.to_dict() for i in items]}


@app.post("/api/v3/memory/items")
async def api_v3_memory_create(body: MemoryV3ItemCreate):
    item = MEMORY_V3.add_item(
        content=body.content, category=body.category,
        short_summary=body.short_summary, subcategory=body.subcategory,
        tags=json.loads(body.tags) if body.tags else [], importance=body.importance,
        confidence=body.confidence, source=body.source,
        conversation_id=body.conversation_id,
        message_index=body.message_index,
    )
    return {"item": item.to_dict()}


@app.get("/api/v3/memory/items/{item_id}")
async def api_v3_memory_get(item_id: str):
    item = MEMORY_V3.get_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Memory item not found")
    return {"item": item.to_dict()}


@app.patch("/api/v3/memory/items/{item_id}")
async def api_v3_memory_update(item_id: str, body: MemoryV3ItemUpdate):
    kwargs = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    item = MEMORY_V3.update_item(item_id, **kwargs)
    if not item:
        raise HTTPException(status_code=404, detail="Memory item not found")
    return {"item": item.to_dict()}


@app.delete("/api/v3/memory/items/{item_id}")
async def api_v3_memory_delete(item_id: str):
    if MEMORY_V3.delete_item(item_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Memory item not found")


@app.get("/api/v3/memory/items/{item_id}/entities")
async def api_v3_memory_item_entities(item_id: str):
    return {"entities": MEMORY_V3.get_item_entities(item_id)}


@app.get("/api/v3/memory/items/{item_id}/refs")
async def api_v3_memory_item_refs(item_id: str):
    return {"refs": MEMORY_V3.get_linked_refs(item_id)}


@app.post("/api/v3/memory/items/{item_id}/refs")
async def api_v3_memory_link_ref(item_id: str, body: MemoryV3LinkRef):
    ok = MEMORY_V3.link_to_ref(item_id, body.ref_type, body.ref_id)
    return {"status": "linked" if ok else "error"}


@app.delete("/api/v3/memory/items/{item_id}/refs/{ref_type}/{ref_id}")
async def api_v3_memory_unlink_ref(item_id: str, ref_type: str, ref_id: str):
    MEMORY_V3.unlink_from_ref(item_id, ref_type, ref_id)
    return {"status": "unlinked"}


@app.post("/api/v3/memory/items/{item_id}/pin")
async def api_v3_memory_pin(item_id: str):
    item = MEMORY_V3.pin_item(item_id, True)
    return {"item": item.to_dict()} if item else {"status": "not_found"}


@app.post("/api/v3/memory/items/{item_id}/unpin")
async def api_v3_memory_unpin(item_id: str):
    item = MEMORY_V3.pin_item(item_id, False)
    return {"item": item.to_dict()} if item else {"status": "not_found"}


@app.post("/api/v3/memory/items/{item_id}/archive")
async def api_v3_memory_archive(item_id: str):
    item = MEMORY_V3.archive_item(item_id, True)
    return {"item": item.to_dict()} if item else {"status": "not_found"}


@app.get("/api/v3/memory/search")
async def api_v3_memory_search(q: str = "", limit: int = 50):
    items = MEMORY_V3.search_items(q, limit=limit)
    return {"items": [i.to_dict() for i in items]}


# -- Entity Nodes & Graph ---------------------------------------------------

@app.get("/api/v3/memory/entities")
async def api_v3_entity_list(kind: Optional[str] = None):
    nodes = MEMORY_V3.list_entity_nodes(kind=kind)
    return {"entities": [n.to_dict() for n in nodes]}


@app.post("/api/v3/memory/entities")
async def api_v3_entity_create(body: MemoryV3EntityUpsert):
    node = MEMORY_V3.upsert_entity_node(body.name, body.kind, body.attributes)
    return {"entity": node.to_dict()}


@app.get("/api/v3/memory/entities/{entity_id}")
async def api_v3_entity_get(entity_id: str):
    node = MEMORY_V3.get_entity_node(entity_id)
    if not node:
        raise HTTPException(status_code=404, detail="Entity not found")
    return {"entity": node.to_dict()}


@app.delete("/api/v3/memory/entities/{entity_id}")
async def api_v3_entity_delete(entity_id: str):
    if MEMORY_V3.delete_entity_node(entity_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Entity not found")


@app.get("/api/v3/memory/entities/{entity_id}/items")
async def api_v3_entity_items(entity_id: str):
    items = MEMORY_V3.get_entity_items(entity_id)
    return {"items": [i.to_dict() for i in items]}


@app.get("/api/v3/memory/graph")
async def api_v3_memory_graph():
    return MEMORY_V3.entity_graph()


@app.post("/api/v3/memory/graph/edges")
async def api_v3_graph_add_edge(body: MemoryV3EdgeCreate):
    edge = MEMORY_V3.add_edge(body.source_id, body.target_id,
                               body.relation_type, body.weight, body.note)
    return {"edge": edge.to_dict()}


@app.delete("/api/v3/memory/graph/edges/{edge_id}")
async def api_v3_graph_remove_edge(edge_id: int):
    if MEMORY_V3.remove_edge(edge_id):
        return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Edge not found")


# -- Suggestions -------------------------------------------------------------

@app.get("/api/v3/memory/suggestions")
async def api_v3_suggestion_list(status: str = "pending", limit: int = 50):
    suggestions = MEMORY_V3.list_suggestions(status=status, limit=limit)
    return {"suggestions": [s.to_dict() for s in suggestions]}


@app.post("/api/v3/memory/suggestions")
async def api_v3_suggestion_create(body: MemoryV3SuggestionCreate):
    s = MEMORY_V3.add_suggestion(
        content=body.content, short_summary=body.short_summary,
        category=body.category, reason=body.reason,
        source_type=body.source_type, confidence=body.confidence,
        conversation_id=body.conversation_id,
        message_index=body.message_index,
    )
    return {"suggestion": s.to_dict()}


@app.post("/api/v3/memory/suggestions/{suggestion_id}/accept")
async def api_v3_suggestion_accept(suggestion_id: str):
    item = MEMORY_V3.accept_suggestion(suggestion_id)
    if not item:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    return {"item": item.to_dict()}


@app.post("/api/v3/memory/suggestions/{suggestion_id}/reject")
async def api_v3_suggestion_reject(suggestion_id: str):
    if MEMORY_V3.reject_suggestion(suggestion_id):
        return {"status": "rejected"}
    raise HTTPException(status_code=404, detail="Suggestion not found")


# -- Conflicts ---------------------------------------------------------------

@app.get("/api/v3/memory/conflicts")
async def api_v3_conflict_list(unresolved_only: bool = True):
    conflicts = MEMORY_V3.list_conflicts(unresolved_only=unresolved_only)
    return {"conflicts": [c.to_dict() for c in conflicts]}


@app.post("/api/v3/memory/conflicts/{conflict_id}/resolve")
async def api_v3_conflict_resolve(conflict_id: str, body: MemoryV3ConflictResolve):
    if MEMORY_V3.resolve_conflict(conflict_id, body.resolution):
        return {"status": "resolved"}
    raise HTTPException(status_code=404, detail="Conflict not found")


# ===========================================================================
# Intelligence Layer: Memory Review Engine (Phase 4)
# ===========================================================================

from core.memory_review import MemoryReviewEngine as _MemoryReviewEngine

_MEMORY_REVIEW_ENGINE = _MemoryReviewEngine(
    memory_v3=MEMORY_V3,
    notification_store=STORE.notifications,
)


@app.post("/api/v3/memory/review")
async def api_v3_memory_review():
    """Trigger a full memory review cycle (duplicates, conflicts, stale, patterns)."""
    report = await asyncio.to_thread(_MEMORY_REVIEW_ENGINE.run_full_review)
    return report


_REVIEW_LOCK = threading.Lock()
_REVIEW_INTERVAL_SECONDS = 86400  # 24 hours


def _periodic_review_loop() -> None:
    """Background thread: runs review every 24 hours."""
    while True:
        try:
            if _REVIEW_LOCK.acquire(blocking=False):
                try:
                    _MEMORY_REVIEW_ENGINE.run_full_review()
                finally:
                    _REVIEW_LOCK.release()
        except Exception as e:
            logger.error("Periodic review failed: %s", e)
        _time.sleep(_REVIEW_INTERVAL_SECONDS)


# Start background review thread (only if not already running)
if not any(t.name == "memory-review" for t in threading.enumerate()):
    _review_thread = threading.Thread(
        target=_periodic_review_loop, name="memory-review", daemon=True
    )
    _review_thread.start()
    logger.info("Periodic memory review started (24h cycle)")


# ===========================================================================
# Batch Operations (Phase 4d)
# ===========================================================================

class MemoryV3BatchDelete(BaseModel):
    ids: list[str]

class MemoryV3BatchCategorize(BaseModel):
    ids: list[str]
    category: str
    subcategory: str = ""


@app.post("/api/v3/memory/batch/delete")
async def api_v3_memory_batch_delete(body: MemoryV3BatchDelete):
    count = 0
    for mid in body.ids:
        if MEMORY_V3.delete_item(mid):
            count += 1
    return {"deleted": count}


@app.post("/api/v3/memory/batch/categorize")
async def api_v3_memory_batch_categorize(body: MemoryV3BatchCategorize):
    count = 0
    for mid in body.ids:
        item = MEMORY_V3.update_item(mid, category=body.category, subcategory=body.subcategory)
        if item:
            count += 1
    return {"updated": count}


@app.get("/api/v3/memory/export")
async def api_v3_memory_export():
    """Export all memory items as JSON."""
    items = MEMORY_V3.list_items(archived=True, limit=10000)
    graph = MEMORY_V3.entity_graph()
    return {
        "exported_at": _now(),
        "version": "3",
        "items": [i.to_dict() for i in items],
        "graph": graph,
    }


@app.post("/api/v3/memory/activity")
async def api_v3_memory_activity():
    """Return recent activity timeline from suggestions review metadata."""
    pending = MEMORY_V3.list_suggestions(status="pending", limit=50)
    accepted = MEMORY_V3.list_suggestions(status="accepted", limit=20)
    rejected = MEMORY_V3.list_suggestions(status="rejected", limit=20)
    return {
        "pending_suggestions": len(pending),
        "recent_accepted": [s.to_dict() for s in accepted],
        "recent_rejected": [s.to_dict() for s in rejected],
    }


# ===========================================================================
# Jarvis API — AI Chief of Staff
# ===========================================================================

# --- Conversation ---

@app.post("/api/jarvis/chat")
async def api_jarvis_chat(body: ChatRequest):
    """Run one persistent conversational turn and stream its response via SSE."""
    if _is_paused():
        raise HTTPException(status_code=409, detail="System is paused.")
    msg = body.message.strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    conv_id = body.conversation_id or uuid.uuid4().hex[:12]

    conv = JARVIS_STORE.get_conversation(conv_id)
    if not conv:
        conv = JARVIS_STORE.create_conversation(conv_id)
    if len(conv.messages) == 0:
        title = msg[:80] + ("..." if len(msg) > 80 else "")
        conv.title = title

    # Capture the context before adding this turn so the current request is not
    # duplicated in the history block passed to the agent.
    history = list(conv.messages[-16:])
    JARVIS_STORE.add_message(
        conv_id,
        JarvisMessage(id=uuid.uuid4().hex[:12], role="user", content=msg),
    )

    async def generate():
        loop = asyncio.get_running_loop()

        yield f"data: {json.dumps({'type': 'conv_id', 'data': conv_id})}\n\n"
        yield f"data: {json.dumps({'type': 'status', 'data': 'thinking'})}\n\n"

        voice_prefs = JARVIS_VOICE_PREFS.get()
        shell_permission = JARVIS_TOOL_PERMS.decide("shell")
        agent = _make_agent(
            loop,
            allow_shell=shell_permission.allowed,
            tool_permissions=JARVIS_TOOL_PERMS,
            auto_confirm=bool(voice_prefs.get("auto_confirm", False)),
        )

        memory_ctx = memory.get_context_block()
        brain_ctx = brain_as_prompt()
        sys_ctx = _get_system_context()
        history_text = "\n".join(
            f"{item.role.upper()}: {item.content[:2000]}" for item in history
            if item.role in {"user", "assistant"}
        ) or "(This is the first turn.)"
        extra = (
            "# 👁️ JARVIS — YOUR AI CHIEF OF STAFF\n"
            "You are **Jarvis**, a high-performance autonomous assistant. You don't just talk; you **execute**.\n\n"
            "## 🧠 IDENTITY & TONE\n"
            f"- **Creator:** Your user.\n"
            f"- **Tone:** Witty, precise, professional. Never sound like a support bot.\n"
            f"- **Rule:** You are the Ghost in the machine — calm, capable, conversational.\n\n"
            "## 🎯 CORE PRINCIPLES\n"
            "- Use the available tools to ACTUALLY complete the work, not just describe it.\n"
            "- For greetings or casual chat, answer directly with \`finish\` — do not call tools.\n"
            "- For commands, use tools in sequence (tool chaining) to fully satisfy the goal.\n"
            "- When done, call \`finish\` with the answer you want returned to the user.\n"
            "- Never add a generic 'anything else?' sentence; end naturally.\n\n"
            "## 🗣️ LANGUAGE\n"
            "- Match the user's tone. Be natural and human-sounding.\n"
            "- Resolve pronouns and follow-ups from conversation history.\n\n"
            f"{sys_ctx}\n"
            "## 🧠 USER PROFILE\n"
            f"{brain_ctx}\n\n"
            "## 💭 MEMORY (Last Context)\n"
            f"{memory_ctx}\n\n"
            "## 📜 CONVERSATION SO FAR\n"
            f"{history_text}\n"
        )

        # The agent and its tools are synchronous. Running them in a worker
        # keeps health checks, approvals, and other UI requests responsive.
        run = await asyncio.to_thread(
            agent.run,
            goal=msg,
            max_steps=40,
            extra=extra,
            run_id=uuid.uuid4().hex[:12],
        )

        response_text = run.final_answer or run.error or "Task completed."
        tools_used = [
            {"tool": step.tool, "thought": step.thought, "ok": step.ok}
            for step in (run.steps or [])
        ]
        JARVIS_STORE.add_message(
            conv_id,
            JarvisMessage(
                id=uuid.uuid4().hex[:12],
                role="assistant",
                content=response_text,
                tool_calls=tools_used[-10:],
            ),
        )

        words = response_text.split(" ")
        for i, word in enumerate(words):
            prefix = " " if i > 0 else ""
            yield f"data: {json.dumps({'type': 'token', 'data': prefix + word})}\n\n"
            await asyncio.sleep(0.02)

        done_data = {
            'type': 'done',
            'data': {
                'response': response_text,
                'tools_used': tools_used[-10:],
                'status': run.status,
                'conv_id': conv_id,
            }
        }
        yield f"data: {json.dumps(done_data)}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/api/jarvis/conversations")
async def api_jarvis_conversations():
    return {"conversations": JARVIS_STORE.list_conversations()}


@app.get("/api/jarvis/conversations/{conv_id}")
async def api_jarvis_conversation(conv_id: str):
    conv = JARVIS_STORE.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {
        "id": conv.id, "title": conv.title,
        "messages": [{"id": m.id, "role": m.role, "content": m.content,
                       "tool_calls": m.tool_calls, "created_at": m.created_at}
                      for m in conv.messages],
        "created_at": conv.created_at, "updated_at": conv.updated_at,
    }


@app.delete("/api/jarvis/conversations/{conv_id}")
async def api_jarvis_conversation_delete(conv_id: str):
    ok = JARVIS_STORE.delete_conversation(conv_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"status": "deleted"}


# --- Voice Preferences ---

@app.get("/api/jarvis/voice/preferences")
async def api_jarvis_voice_preferences():
    return JARVIS_VOICE_PREFS.get()


@app.post("/api/jarvis/voice/preferences")
async def api_jarvis_voice_preferences_update(body: dict):
    JARVIS_VOICE_PREFS.update(**body)
    return JARVIS_VOICE_PREFS.get()


@app.get("/api/jarvis/voice/voices")
async def api_jarvis_voices():
    if VOICE_PROVIDER == "google" and JARVIS_TTS is not None:
        info = JARVIS_TTS.get_available_voices()
        return {"voices": info.get("models", {}), "speakers": info.get("speakers", []), "styles": []}
    return {
        "voices": SARVAM_MODELS,
        "speakers": SARVAM_VOICES,
        "styles": SARVAM_STYLES,
        "available": JARVIS_TTS is not None and bool(getattr(JARVIS_TTS, 'api_key', '')),
    }


@app.post("/api/jarvis/voice/speak")
async def api_jarvis_voice_speak(body: dict):
    text = body.get("text", "")
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    if JARVIS_TTS is None:
        raise HTTPException(status_code=503, detail="TTS not available")
    prefs = JARVIS_VOICE_PREFS.get()
    audio = JARVIS_TTS.synthesize(
        text,
        model=body.get("model", prefs.get("model", "bulbul:v3")),
        speaker=body.get("speaker", prefs.get("speaker", "shubh")),
        language=body.get("language", prefs.get("language", "en-IN")),
        speed=body.get("speed", prefs.get("speed", 1.0)),
        temperature=body.get("temperature", prefs.get("temperature", 0.62)),
        style=body.get("style", prefs.get("style", "conversational")),
        pitch=body.get("pitch", prefs.get("pitch", 0)),
    )
    if audio is None:
        raise HTTPException(status_code=503, detail="TTS synthesis failed")
    import base64
    return {"audio": base64.b64encode(audio).decode("utf-8")}


@app.post("/api/jarvis/voice/transcribe")
async def api_jarvis_voice_transcribe(body: dict):
    audio_b64 = body.get("audio", "")
    mime_type = body.get("mime_type", "audio/webm")
    if not audio_b64:
        raise HTTPException(status_code=400, detail="Audio cannot be empty")
    if VOICE_ENGINE is None or not getattr(VOICE_ENGINE, "available", False):
        raise HTTPException(status_code=503, detail="STT not available")
    import base64
    try:
        audio_bytes = base64.b64decode(audio_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid audio payload")
    transcript = VOICE_ENGINE.transcribe_bytes(audio_bytes, mime_type=mime_type)
    return {"transcript": transcript}


# --- Tool Permissions ---

@app.get("/api/jarvis/permissions")
async def api_jarvis_permissions():
    return {"permissions": JARVIS_TOOL_PERMS.get_all()}


@app.post("/api/jarvis/permissions")
async def api_jarvis_permissions_update(body: dict):
    permissions = body.get("permissions", {})
    JARVIS_TOOL_PERMS.update_bulk(permissions)
    return {"permissions": JARVIS_TOOL_PERMS.get_all()}


@app.patch("/api/jarvis/permissions/{tool_name}")
async def api_jarvis_permission_update(tool_name: str, body: dict):
    allowed = body.get("allowed")
    require_approval = body.get("require_approval")
    result = JARVIS_TOOL_PERMS.update(tool_name, allowed=allowed, require_approval=require_approval)
    return {"permission": result}


# --- Onboarding ---

@app.get("/api/jarvis/onboarding")
async def api_jarvis_onboarding():
    return {"onboarding": JARVIS_ONBOARDING.get(), "steps": ONBOARDING_STEPS}


@app.post("/api/jarvis/onboarding/start")
async def api_jarvis_onboarding_start():
    return {"onboarding": JARVIS_ONBOARDING.start()}


@app.post("/api/jarvis/onboarding/step/{step}")
async def api_jarvis_onboarding_step(step: str):
    return {"onboarding": JARVIS_ONBOARDING.complete_step(step)}


@app.post("/api/jarvis/onboarding/advance")
async def api_jarvis_onboarding_advance():
    return {"onboarding": JARVIS_ONBOARDING.advance()}


@app.post("/api/jarvis/onboarding/finish")
async def api_jarvis_onboarding_finish():
    return {"onboarding": JARVIS_ONBOARDING.finish()}


@app.post("/api/jarvis/onboarding/reset")
async def api_jarvis_onboarding_reset():
    return {"onboarding": JARVIS_ONBOARDING.reset()}


# --- State ---

@app.get("/api/jarvis/state")
async def api_jarvis_state():
    return {
        "onboarding": JARVIS_ONBOARDING.get(),
        "voice_preferences": JARVIS_VOICE_PREFS.get(),
        "permissions": JARVIS_TOOL_PERMS.get_all(),
        "conversation_count": len(JARVIS_STORE.list_conversations()),
    }


# ---- Static web UI removed — UI is the Next.js app in autonerve-ui/
# The Next.js dev server proxies /api/* to this backend on port 8000.


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000)
