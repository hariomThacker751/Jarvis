"""
core/jarvis.py
===============================================================================
Jarvis — AI Chief of Staff orchestration layer.

Provides:
1. JarvisConversation — stateful conversation with memory, streaming, tool execution
2. ToolPermissions   — configurable policy for which tools Jarvis can use
3. VoicePreferences  — personalization settings for voice I/O
4. OnboardingState   — tracks which setup steps the user has completed
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# Tool Permissions
# ===========================================================================

DEFAULT_TOOL_PERMISSIONS: dict[str, dict] = {
    # tool_name: {allowed: bool, require_approval: bool, category: str}
    "play_media": {"allowed": True, "require_approval": False, "category": "media"},
    "open_browser": {"allowed": True, "require_approval": False, "category": "browser"},
    "automate_browser": {"allowed": True, "require_approval": True, "category": "browser"},
    "browser_navigate": {"allowed": True, "require_approval": False, "category": "browser"},
    "browser_click": {"allowed": True, "require_approval": False, "category": "browser"},
    "browser_type": {"allowed": True, "require_approval": True, "category": "browser"},
    "browser_extract": {"allowed": True, "require_approval": False, "category": "browser"},
    "browser_screenshot": {"allowed": True, "require_approval": False, "category": "browser"},
    "launch_app": {"allowed": True, "require_approval": False, "category": "system"},
    "run_python": {"allowed": True, "require_approval": False, "category": "code"},
    "write_file": {"allowed": True, "require_approval": False, "category": "code"},
    "read_file": {"allowed": True, "require_approval": False, "category": "code"},
    "list_dir": {"allowed": True, "require_approval": False, "category": "code"},
    "http_get": {"allowed": True, "require_approval": False, "category": "web"},
    "web_search": {"allowed": True, "require_approval": False, "category": "web"},
    "shell": {"allowed": True, "require_approval": True, "category": "system"},
    "ask_human": {"allowed": True, "require_approval": False, "category": "communication"},
    "send_whatsapp": {"allowed": True, "require_approval": True, "category": "communication"},
    "post_linkedin": {"allowed": True, "require_approval": True, "category": "communication"},
    "research_person": {"allowed": True, "require_approval": False, "category": "research"},
    "find_founders": {"allowed": True, "require_approval": False, "category": "research"},
    "extract_data": {"allowed": True, "require_approval": False, "category": "research"},
    "finish": {"allowed": True, "require_approval": False, "category": "system"},
}


@dataclass
class PermissionDecision:
    allowed: bool
    require_approval: bool
    reason: str = ""


class ToolPermissions:
    """Configurable policy for Jarvis tool access."""

    def __init__(self, db=None):
        self._db = db
        self._permissions: dict[str, dict] = {}
        self._load()

    def _load(self):
        if self._db:
            try:
                rows = self._db.query(
                    "SELECT tool_name, allowed, require_approval, category FROM tool_permissions"
                )
                for r in rows:
                    self._permissions[r["tool_name"]] = {
                        "allowed": bool(r["allowed"]),
                        "require_approval": bool(r["require_approval"]),
                        "category": r["category"],
                    }
            except Exception:
                pass
        if not self._permissions:
            self._permissions = {k: dict(v) for k, v in DEFAULT_TOOL_PERMISSIONS.items()}

    def decide(self, tool_name: str) -> PermissionDecision:
        """Evaluate whether a tool call is allowed and if it needs approval."""
        perm = self._permissions.get(tool_name)
        if perm is None:
            return PermissionDecision(allowed=False, require_approval=True, reason=f"Unknown tool: {tool_name}")
        if not perm["allowed"]:
            return PermissionDecision(allowed=False, require_approval=False, reason=f"Tool {tool_name} is disabled")
        if perm["require_approval"]:
            return PermissionDecision(allowed=True, require_approval=True, reason=f"{tool_name} requires approval")
        return PermissionDecision(allowed=True, require_approval=False, reason="")

    def get_all(self) -> dict[str, dict]:
        return {k: dict(v) for k, v in self._permissions.items()}

    def update(self, tool_name: str, allowed: bool | None = None, require_approval: bool | None = None) -> dict:
        if tool_name not in self._permissions:
            self._permissions[tool_name] = {"allowed": True, "require_approval": True, "category": "custom"}
        if allowed is not None:
            self._permissions[tool_name]["allowed"] = allowed
        if require_approval is not None:
            self._permissions[tool_name]["require_approval"] = require_approval
        self._save()
        return self._permissions[tool_name]

    def update_bulk(self, permissions: dict[str, dict]) -> None:
        for tool_name, opts in permissions.items():
            self._permissions.setdefault(tool_name, {"allowed": True, "require_approval": True, "category": "custom"})
            if "allowed" in opts:
                self._permissions[tool_name]["allowed"] = bool(opts["allowed"])
            if "require_approval" in opts:
                self._permissions[tool_name]["require_approval"] = bool(opts["require_approval"])
        self._save()

    def _save(self):
        if not self._db:
            return
        try:
            self._db.execute("DELETE FROM tool_permissions")
            for name, perm in self._permissions.items():
                self._db.execute(
                    "INSERT INTO tool_permissions (tool_name, allowed, require_approval, category) VALUES (?, ?, ?, ?)",
                    (name, int(perm["allowed"]), int(perm["require_approval"]), perm.get("category", "custom")),
                )
        except Exception as e:
            logger.error(f"Failed to save permissions: {e}")


# ===========================================================================
# Voice Preferences
# ===========================================================================

DEFAULT_VOICE_PREFERENCES = {
    "model": "bulbul:v3",
    "speaker": "shubh",
    "language": "en-IN",
    "speed": 1.0,
    "temperature": 0.62,
    "style": "conversational",
    "tone": "professional",
    "pitch": 0,
    "response_length": "balanced",
    "auto_confirm": False,
    "interrupt_enabled": False,
    "wake_phrase_enabled": False,
    "wake_phrase": "",
    "voice_input_mode": "push_to_talk",
    "voice_output_enabled": True,
}


class VoicePreferences:
    """Persisted voice personalization settings."""

    def __init__(self, db=None):
        self._db = db
        self._prefs: dict = {}
        self._load()

    def _load(self):
        if self._db:
            try:
                row = self._db.query_one(
                    "SELECT value FROM settings WHERE key='jarvis_voice_preferences'"
                )
                if row:
                    self._prefs = json.loads(row["value"])
            except Exception:
                pass
        # Merge defaults so newly introduced preferences appear for existing
        # installations without discarding the user's saved choices.
        self._prefs = {**DEFAULT_VOICE_PREFERENCES, **self._prefs}

    def get(self) -> dict:
        return dict(self._prefs)

    def update(self, **kwargs) -> dict:
        for k, v in kwargs.items():
            if k in self._prefs or k in DEFAULT_VOICE_PREFERENCES:
                self._prefs[k] = v
        self._save()
        return dict(self._prefs)

    def _save(self):
        if not self._db:
            return
        try:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES ('jarvis_voice_preferences', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(self._prefs),),
            )
        except Exception as e:
            logger.error(f"Failed to save voice preferences: {e}")


# ===========================================================================
# Onboarding State
# ===========================================================================

ONBOARDING_STEPS = [
    "welcome",
    "voice_selection",
    "voice_style",
    "tool_permissions",
    "review",
]

ONBOARDING_DEFAULT = {
    "completed": False,
    "current_step": "welcome",
    "steps_completed": [],
    "started_at": None,
    "completed_at": None,
}


class OnboardingState:
    """Tracks Jarvis onboarding progress."""

    def __init__(self, db=None):
        self._db = db
        self._state: dict = {}
        self._load()

    def _load(self):
        if self._db:
            try:
                row = self._db.query_one(
                    "SELECT value FROM settings WHERE key='jarvis_onboarding'"
                )
                if row:
                    self._state = json.loads(row["value"])
            except Exception:
                pass
        if not self._state:
            self._state = dict(ONBOARDING_DEFAULT)

    def get(self) -> dict:
        return dict(self._state)

    def is_complete(self) -> bool:
        return self._state.get("completed", False)

    def start(self) -> dict:
        self._state = {
            "completed": False,
            "current_step": "welcome",
            "steps_completed": [],
            "started_at": _now_iso(),
            "completed_at": None,
        }
        self._save()
        return dict(self._state)

    def complete_step(self, step: str) -> dict:
        if step not in ONBOARDING_STEPS:
            return self.get()
        self._state["current_step"] = step
        completed = self._state.get("steps_completed", [])
        if step not in completed:
            completed.append(step)
        self._state["steps_completed"] = completed
        self._save()
        return dict(self._state)

    def advance(self) -> dict:
        steps = ONBOARDING_STEPS
        current = self._state.get("current_step", "welcome")
        completed = self._state.get("steps_completed", [])
        if current in steps:
            idx = steps.index(current)
            if current not in completed:
                completed.append(current)
            if idx + 1 < len(steps):
                self._state["current_step"] = steps[idx + 1]
            else:
                self._state["current_step"] = "review"
        self._state["steps_completed"] = completed
        self._save()
        return dict(self._state)

    def finish(self) -> dict:
        self._state["completed"] = True
        self._state["current_step"] = "done"
        self._state["completed_at"] = _now_iso()
        self._state["steps_completed"] = list(ONBOARDING_STEPS)
        self._save()
        return dict(self._state)

    def reset(self) -> dict:
        self._state = dict(ONBOARDING_DEFAULT)
        self._save()
        return dict(self._state)

    def _save(self):
        if not self._db:
            return
        try:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES ('jarvis_onboarding', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (json.dumps(self._state),),
            )
        except Exception as e:
            logger.error(f"Failed to save onboarding state: {e}")


# ===========================================================================
# Jarvis Conversation
# ===========================================================================

@dataclass
class JarvisMessage:
    id: str
    role: str  # user | assistant | system | tool
    content: str
    tool_calls: list[dict] = field(default_factory=list)
    tool_results: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)


@dataclass
class JarvisConversation:
    id: str
    title: str = "New conversation"
    messages: list[JarvisMessage] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)


class JarvisStore:
    """Persists Jarvis conversations, tool permissions, and preferences."""

    def __init__(self, db=None):
        self._db = db
        self._conversations: dict[str, JarvisConversation] = {}
        self._load_conversations()

    def _load_conversations(self):
        if not self._db:
            return
        try:
            rows = self._db.query(
                "SELECT id, title, messages_json, created_at, updated_at FROM jarvis_conversations "
                "ORDER BY updated_at DESC LIMIT 50"
            )
            for r in rows:
                msgs = []
                try:
                    raw = json.loads(r["messages_json"] or "[]")
                    for m in raw:
                        msgs.append(JarvisMessage(**m))
                except Exception:
                    msgs = []
                self._conversations[r["id"]] = JarvisConversation(
                    id=r["id"],
                    title=r["title"] or "New conversation",
                    messages=msgs,
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
        except Exception:
            pass

    def create_conversation(self, conv_id: str | None = None, title: str = "New conversation") -> JarvisConversation:
        cid = conv_id or uuid.uuid4().hex[:12]
        conv = JarvisConversation(id=cid, title=title)
        self._conversations[cid] = conv
        self._persist_conversation(conv)
        return conv

    def get_conversation(self, conv_id: str) -> JarvisConversation | None:
        return self._conversations.get(conv_id)

    def list_conversations(self) -> list[dict]:
        convs = []
        for c in sorted(self._conversations.values(), key=lambda x: x.updated_at, reverse=True):
            convs.append({
                "id": c.id,
                "title": c.title,
                "message_count": len(c.messages),
                "created_at": c.created_at,
                "updated_at": c.updated_at,
            })
        return convs

    def add_message(self, conv_id: str, message: JarvisMessage) -> JarvisConversation | None:
        conv = self._conversations.get(conv_id)
        if not conv:
            return None
        conv.messages.append(message)
        conv.updated_at = _now_iso()
        self._persist_conversation(conv)
        return conv

    def delete_conversation(self, conv_id: str) -> bool:
        if conv_id in self._conversations:
            del self._conversations[conv_id]
            if self._db:
                try:
                    self._db.execute("DELETE FROM jarvis_conversations WHERE id=?", (conv_id,))
                except Exception:
                    pass
            return True
        return False

    def _persist_conversation(self, conv: JarvisConversation):
        if not self._db:
            return
        try:
            msgs_json = json.dumps([
                asdict(m) for m in conv.messages
            ], default=str)
            self._db.execute(
                "INSERT INTO jarvis_conversations (id, title, messages_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title, messages_json=excluded.messages_json, "
                "updated_at=excluded.updated_at",
                (conv.id, conv.title, msgs_json, conv.created_at, conv.updated_at),
            )
        except Exception as e:
            logger.error(f"Failed to persist conversation: {e}")


# ===========================================================================
# Streaming Agent Bridge
# ===========================================================================

class JarvisAgentBridge:
    """Bridges between the user-facing Jarvis chat and the agent_core Agent.

    Provides streaming events via callback for real-time UI updates:
    - thinking: Jarvis is reasoning
    - tool_start: tool execution beginning
    - tool_end: tool execution complete
    - tool_approval_needed: waiting for human approval
    - speaking: response being generated
    - done: final response ready
    - error: something went wrong
    """

    def __init__(self, agent_factory: Callable, permissions: ToolPermissions):
        self._agent_factory = agent_factory
        self._permissions = permissions
        self._active_runs: dict[str, dict] = {}

    async def stream_chat(
        self,
        message: str,
        conversation_id: str,
        on_event: Callable[[str, dict], None],
        memory_context: str = "",
    ) -> dict:
        """Process a chat message and stream events.

        Returns the final result dict with response, tools_used, etc.
        """
        run_id = uuid.uuid4().hex[:12]

        on_event("thinking", {"run_id": run_id, "message": "Analyzing your request..."})

        loop = asyncio.get_running_loop()
        result = {"response": "", "tools_used": [], "status": "done"}

        def agent_emit(channel: str, payload: dict):
            try:
                loop.call_soon_threadsafe(on_event, channel, payload)
            except Exception:
                pass

        def policy_gate(tool_name: str, args: dict) -> str | None:
            decision = self._permissions.decide(tool_name)
            if not decision.allowed:
                return f"Policy forbids {tool_name}: {decision.reason}"
            if decision.require_approval:
                on_event("tool_approval_needed", {
                    "run_id": run_id,
                    "tool": tool_name,
                    "args": args,
                    "reason": decision.reason,
                    "conversation_id": conversation_id,
                })
                return f"Tool {tool_name} requires approval. Use ask_human to request permission."
            return None

        agent = self._agent_factory(
            loop=loop,
            emit=agent_emit,
            gate=policy_gate,
        )

        extra = memory_context
        run = agent.run(goal=message, max_steps=40, extra=extra, run_id=run_id)

        tools_used = []
        for step in run.steps or []:
            tools_used.append({
                "tool": step.tool,
                "thought": step.thought,
                "ok": step.ok,
            })

        on_event("speaking", {"run_id": run_id})

        result["response"] = run.final_answer or run.error or "I completed the task."
        result["tools_used"] = tools_used
        result["status"] = run.status
        result["run_id"] = run_id

        on_event("done", {"run_id": run_id, "response": result["response"]})

        return result
