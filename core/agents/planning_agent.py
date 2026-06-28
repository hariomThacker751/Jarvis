"""
core/agents/planning_agent.py
===============================================================================
Planning Agent — converts natural language into structured plans, tasks,
milestones, dependencies, and schedules.

Responsibilities:
  - Parse natural language into structured tasks and projects
  - Generate task dependencies and milestone timelines
  - Reschedule and re-prioritize based on deadlines
  - Maintain workload balance
  - No LLM needed for basic operations; LLM used only for complex planning

Communication: via structured queries from the orchestrator.
Failure handling: return partial plan with error annotation.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from core.agents.base import BaseAgent, AgentContext, AgentResult
from core.model_router import ModelTier, resolve_model, route_for_message, is_indic_language
from core.orchestrator import _call_llm

logger = logging.getLogger(__name__)


class PlanningAgent(BaseAgent):
    """Manages tasks, projects, and schedules."""

    name = "planning"

    def run(self, context: AgentContext) -> AgentResult:
        message = context.user_message.lower()

        if self._is_add_task(message):
            return self._handle_add_task(context)
        elif self._is_list_tasks(message):
            return self._handle_list_tasks(context)
        elif self._is_complete_task(message):
            return self._handle_complete_task(context)
        elif self._is_plan_request(message):
            return self._handle_complex_plan(context)
        else:
            return self._handle_general(context)

    # -- Intent detection ------------------------------------------------

    def _is_add_task(self, message: str) -> bool:
        patterns = [
            r"\b(add|create|new|make)\s+(a\s+)?(task|item)\b",
            r"\b(todo|to.?do)\b",
            r"\b(remind me|set reminder)\b",
            r"\b(add|schedule)\s+(a\s+)?(meeting|event|appointment)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    def _is_list_tasks(self, message: str) -> bool:
        patterns = [
            r"\b(show|list|get|what|view)\s+(my\s+)?tasks?\b",
            r"\b(what.*(due|overdue|pending|active))\b",
            r"\btasks?\s+(due|for|today|this week)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    def _is_complete_task(self, message: str) -> bool:
        patterns = [
            r"\b(mark|set|complete|done|finish)\s+(task|as)\b",
            r"\b(task\s+\d+.*(done|complete))\b",
        ]
        return any(re.search(p, message) for p in patterns)

    def _is_plan_request(self, message: str) -> bool:
        patterns = [
            r"\b(plan|project|milestone|roadmap|sprint|timeline)\b",
            r"\b(organize|structure|break down)\b",
        ]
        return any(re.search(p, message) for p in patterns)

    # -- Handlers --------------------------------------------------------

    def _handle_add_task(self, context: AgentContext) -> AgentResult:
        from core.db import get_db
        import uuid

        message = context.user_message
        task_info = self._parse_task_info(message)
        task_id = str(uuid.uuid4())[:8]

        try:
            db = get_db()
            db.execute(
                "INSERT INTO tasks (id, title, status, priority, due_date, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, datetime('now'))",
                (task_id, task_info["title"], "todo", task_info["priority"],
                 task_info["due_date"], ""),
            )
            due_str = f" due {task_info['due_date']}" if task_info["due_date"] else ""
            return AgentResult(
                success=True,
                data=f"Task added: \"{task_info['title']}\" ({task_info['priority']} priority{due_str})",
                model_used="deterministic",
            )
        except Exception as e:
            logger.error(f"Task add failed: {e}")
            return AgentResult(success=False, error=str(e))

    def _handle_list_tasks(self, context: AgentContext) -> AgentResult:
        from core.db import get_db
        try:
            db = get_db()
            rows = db.query(
                "SELECT id, title, status, priority, due_date FROM tasks "
                "WHERE status != 'done' ORDER BY "
                "CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, "
                "due_date ASC LIMIT 20"
            )
            if not rows:
                return AgentResult(
                    success=True,
                    data="No active tasks. Everything is up to date!",
                    model_used="deterministic",
                )
            lines = []
            for r in rows:
                due = f" (due {r['due_date']})" if r['due_date'] else ""
                priority_badge = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(r['priority'], "⚪")
                lines.append(f"  {priority_badge} [{r['status']}] {r['title']}{due}")
            response = f"You have {len(rows)} active tasks:\n" + "\n".join(lines)
            return AgentResult(success=True, data=response, model_used="deterministic")
        except Exception as e:
            logger.error(f"Task list failed: {e}")
            return AgentResult(success=False, error=str(e))

    def _handle_complete_task(self, context: AgentContext) -> AgentResult:
        from core.db import get_db
        message = context.user_message.lower()
        # Try to extract task id or name
        id_match = re.search(r"task\s+([a-z0-9_-]+)", message)
        try:
            db = get_db()
            if id_match:
                task_id = id_match.group(1)
                db.execute(
                    "UPDATE tasks SET status='done', completed_at=datetime('now') WHERE id=?",
                    (task_id,),
                )
                return AgentResult(success=True, data=f"Task {task_id} marked as done.", model_used="deterministic")
            # Otherwise mark the first active task as done
            row = db.query_one(
                "SELECT id, title FROM tasks WHERE status != 'done' ORDER BY created_at ASC LIMIT 1"
            )
            if row:
                db.execute(
                    "UPDATE tasks SET status='done', completed_at=datetime('now') WHERE id=?",
                    (row["id"],),
                )
                return AgentResult(success=True, data=f"Marked \"{row['title']}\" as done.", model_used="deterministic")
            return AgentResult(success=True, data="No active tasks to complete.", model_used="deterministic")
        except Exception as e:
            return AgentResult(success=False, error=str(e))

    def _handle_general(self, context: AgentContext) -> AgentResult:
        from core.orchestrator import _call_llm
        message = context.user_message
        system = (
            "You are a task management assistant. The user's request doesn't match "
            "specific task commands (add, list, complete) or a complex plan. "
            "Respond helpfully about what you can do: add tasks, list tasks, mark complete, "
            "or create structured project plans with milestones."
        )
        tier, provider, model_id = route_for_message(message)
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ]
        text, call = _call_llm(model_id, messages, tier, max_tokens=1024)
        return AgentResult(
            success=True if text else False,
            data=text or "I can help you manage tasks and create plans. Try asking me to add a task, list your tasks, or create a project roadmap.",
            model_used=model_id,
        )

    def _handle_complex_plan(self, context: AgentContext) -> AgentResult:
        message = context.user_message
        system = (
            "You are a professional project planner. Convert the user's request into "
            "a structured plan with: goals, milestones (with dates), tasks, dependencies. "
            "Return the plan as plain text with clear sections. Be realistic about timelines."
        )
        tier, provider, model_id = route_for_message(message)
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": message},
        ]
        text, call = _call_llm(model_id, messages, tier, max_tokens=2048)

        # If LLM succeeded, try to persist tasks
        if text:
            self._persist_plan_tasks(text)

        return AgentResult(
            success=True if text else False,
            data=text or "I couldn't generate a plan right now.",
            model_used=model_id,
            tokens_used=call.input_tokens + call.output_tokens,
        )

    # -- Helpers ---------------------------------------------------------

    def _parse_task_info(self, message: str) -> dict[str, Any]:
        title = message
        priority = "medium"
        due_date = None

        # Extract priority
        priority_match = re.search(r"\b(high|medium|low)\s+priority\b", message, re.IGNORECASE)
        if priority_match:
            priority = priority_match.group(1).lower()

        # Extract due date
        due_match = re.search(r"(?:due|by|before)\s+(.+?)(?:$|\.)", message, re.IGNORECASE)
        if due_match:
            due_str = due_match.group(1).strip()
            due_date = due_str

        # Extract title (remove keywords)
        title_clean = re.sub(
            r"(add|create|new|make|a\s+task|task|remind me|to\s+do|todo|priority|high|medium|low|due\s+.*)"
            r"",
            "", message, flags=re.IGNORECASE
        ).strip()
        title_clean = re.sub(r"\s+", " ", title_clean).strip(" ,.!?;:")
        if title_clean:
            title = title_clean

        return {"title": title, "priority": priority, "due_date": due_date}

    def _persist_plan_tasks(self, plan_text: str) -> None:
        from core.db import get_db
        import uuid
        try:
            db = get_db()
            lines = plan_text.split("\n")
            for line in lines:
                line = line.strip()
                if line.startswith("- ") or line.startswith("* "):
                    task_text = line[2:].strip()
                    if len(task_text) > 5 and len(task_text) < 200:
                        db.execute(
                            "INSERT INTO tasks (id, title, status, priority, created_at) "
                            "VALUES (?, ?, 'todo', 'medium', datetime('now'))",
                            (str(uuid.uuid4())[:8], task_text[:200]),
                        )
        except Exception:
            pass
