"""
core/memory_planner.py
===============================================================================
Memory → Planning Integration (Phase 3).

When a memory item is created, this engine checks if it describes a project,
task, or calendar event, and auto-creates the linked item in the planning system.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from core.models import MemoryItem

logger = logging.getLogger(__name__)

# Deadline patterns
_MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"

_DEADLINE_PATTERNS = [
    re.compile(r"(?:deadline|due|target)\s*(?:date|day)?\s*[:is]+\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", re.I),
    re.compile(r"(?:by|before|on)\s+(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", re.I),
    re.compile(r"(?:deadline|due|target)\s*(?:date|day)?\s*[:is]+\s*(\w+\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*,?\s*\d{4})?)", re.I),
    re.compile(r"(?:by|before|on)\s+(\w+\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*,?\s*\d{4})?)", re.I),
]

_DATE_ONLY_PATTERNS = [
    re.compile(r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", re.I),
    re.compile(r"(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(?:" + _MONTHS + r")[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?" + r"(?:\s*,?\s*\d{4})?", re.I),
    re.compile(r"\d{1,2}\s+(?:" + _MONTHS + r")[a-z]*(?:\s*,?\s*\d{4})?", re.I),
    re.compile(r"(?:" + _MONTHS + r")[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?(?:\s*,?\s*\d{4})?", re.I),
]

_DEADLINE_EXTRACT_PATTERNS = _DEADLINE_PATTERNS + _DATE_ONLY_PATTERNS

_MILESTONE_PATTERNS = [
    re.compile(r"(?:milestone|phase|sprint|stage)\s*\d*", re.I),
    re.compile(r"(?:launch|release|ship|deliver|complete)\s+\w+", re.I),
]


class MemoryPlanner:
    """Scans memory items and auto-creates linked planning items.

    Uses a lightweight heuristic approach (no LLM) to keep costs at zero.
    """

    def __init__(self, store: Any, task_store: Any, project_store: Any,
                 calendar_store: Any, notification_store: Any) -> None:
        self._store = store
        self._tasks = task_store
        self._projects = project_store
        self._calendar = calendar_store
        self._notifications = notification_store

    def process(self, item: MemoryItem) -> dict[str, Any]:
        """Run all checks and create linked items where applicable.

        Returns a report of what was created.
        """
        report: dict[str, Any] = {"projects": [], "tasks": [], "events": []}

        # 1. Project detection
        if self._looks_like_project(item):
            proj = self._create_project(item)
            if proj:
                self._store.link_to_ref(item.id, "project", proj.id)
                report["projects"].append({"id": proj.id, "name": proj.name})
                # Create tasks from milestones
                tasks = self._create_tasks_from_milestones(item, proj.id)
                for t in tasks:
                    self._store.link_to_ref(item.id, "task", t.id)
                    report["tasks"].append({"id": t.id, "title": t.title})

        # 2. Standalone deadline → task
        if not report["projects"] and self._has_deadline(item):
            task = self._create_task_from_deadline(item)
            if task:
                self._store.link_to_ref(item.id, "task", task.id)
                report["tasks"].append({"id": task.id, "title": task.title})

        # 3. Date mention → calendar event (if no project/task already created)
        if not report["projects"] and not report["tasks"] and self._has_date(item.content):
            event = self._create_event_if_date(item)
            if event:
                self._store.link_to_ref(item.id, "calendar_event", event.id)
                report["events"].append({"id": event.id, "title": event.title})

        # 4. Notify if anything was created
        if report["projects"] or report["tasks"] or report["events"]:
            self._notify(item, report)

        return report

    def process_batch(self, items: list[MemoryItem]) -> list[dict[str, Any]]:
        """Process multiple items (e.g. during migration or periodic scan)."""
        return [self.process(item) for item in items]

    # ------------------------------------------------------------------
    # Heuristic checks
    # ------------------------------------------------------------------

    def _looks_like_project(self, item: MemoryItem) -> bool:
        """Heuristic: category is project/goal, or mentions milestones."""
        if item.category in ("project", "goal"):
            return True
        text = item.content.lower()
        for pat in _MILESTONE_PATTERNS:
            if pat.search(text):
                return True
        project_keywords = (
            "startup", "project", "venture", "business", "company",
            "initiative", "product", "platform", "app called", "working on",
        )
        return any(kw in text for kw in project_keywords)

    def _has_deadline(self, item: MemoryItem) -> bool:
        if item.category == "deadline":
            return True
        text = item.content.lower()
        has_keyword = any(kw in text for kw in ("deadline", " due ", "due:", "due to", "by ", "before ", "target "))
        if not has_keyword:
            return False
        # Additionally, try to extract a concrete date
        return bool(self._extract_date(text))


    def _has_date(self, text: str) -> bool:
        """Check if text contains any date-like pattern (for event detection)."""
        return any(pat.search(text) for pat in _DATE_ONLY_PATTERNS)

    def _extract_date(self, text: str) -> Optional[str]:
        """Try to extract the first valid date from text.
        Returns ISO date string (YYYY-MM-DD) or None.
        Tries all patterns and returns the first date that normalizes successfully."""
        for pat in _DEADLINE_EXTRACT_PATTERNS:
            for m in pat.finditer(text):
                raw = m.group(0).strip()
                # If the match has a capture group, try it first
                for g in m.groups():
                    if g:
                        raw = g
                        break
                norm = self._normalize_date(raw)
                if norm:
                    return norm
        return None

    def _normalize_date(self, raw: str) -> Optional[str]:
        """Convert various date formats to YYYY-MM-DD."""
        from datetime import datetime
        raw = raw.strip()
        # Add the current year if not present
        has_year = bool(re.search(r"\d{4}", raw))
        if not has_year:
            raw = f"{raw} {datetime.now().year}"
        raw = raw.lstrip(": ")
        for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%m/%d/%Y", "%m-%d-%Y",
                     "%Y/%m/%d", "%Y-%m-%d",
                     "%d %b %Y", "%d %B %Y",
                     "%b %d %Y", "%B %d %Y",
                     "%b %d, %Y", "%B %d, %Y",
                     "%d %b, %Y", "%d %B, %Y"):
            try:
                return datetime.strptime(raw.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return None

    # ------------------------------------------------------------------
    # Item creation
    # ------------------------------------------------------------------

    def _create_project(self, item: MemoryItem) -> Any:
        """Create a project from a memory item."""
        name = self._extract_project_name(item)
        if not name:
            name = item.short_summary or item.content[:50]
        # Use content as goal
        existing = self._projects.list()
        for p in existing:
            if p.name.lower() == name.lower():
                logger.info("Project '%s' already exists, skipping", name)
                return None
        goal = item.content
        deadline = self._extract_date(item.content)
        milestones = self._extract_milestones(item.content)
        proj = self._projects.add(name=name, goal=goal, milestones=milestones)
        # If deadline is present, add a calendar event too
        if deadline:
            ev = self._calendar.add(
                title=f"{name} deadline",
                start=deadline,
                source="memory",
                notes=item.content,
            )
            self._store.link_to_ref(item.id, "calendar_event", ev.id)
        logger.info("Created project '%s' (id=%s) from memory '%s'", name, proj.id, item.id)
        return proj

    def _create_tasks_from_milestones(self, item: MemoryItem, project_id: str) -> list[Any]:
        """Parse milestones from content and create tasks."""
        milestones = self._extract_milestones(item.content)
        tasks = []
        for ms in milestones:
            t = self._tasks.add(
                title=ms,
                status="todo",
                priority="medium",
                project_id=project_id,
                notes=f"Auto-created from memory: {item.id}",
            )
            tasks.append(t)
        return tasks

    def _create_task_from_deadline(self, item: MemoryItem) -> Optional[Any]:
        """Create a task with a due date from a deadline memory."""
        deadline = self._extract_date(item.content)
        title = item.short_summary or item.content[:80]
        t = self._tasks.add(
            title=title,
            due_date=deadline or "",
            priority="high" if item.importance >= 4 else "medium",
            notes=item.content,
        )
        logger.info("Created task '%s' from memory '%s'", t.id, item.id)
        return t

    def _create_event_if_date(self, item: MemoryItem) -> Optional[Any]:
        """If content mentions a specific date and is meeting/event-like, create a calendar event."""
        if item.category not in ("meeting", "event", "deadline", "general"):
            return None
        date_str = self._extract_date(item.content)
        if not date_str:
            return None
        title = item.short_summary or item.content[:60]
        ev = self._calendar.add(
            title=title,
            start=date_str,
            source="memory",
            notes=item.content,
        )
        logger.info("Created calendar event '%s' from memory '%s'", ev.id, item.id)
        return ev

    # ------------------------------------------------------------------
    # Text extraction helpers
    # ------------------------------------------------------------------

    def _extract_project_name(self, item: MemoryItem) -> Optional[str]:
        """Try to extract a project/business name from the content."""
        text = item.content
        # "working on|building|creating X"
        m = re.search(r"(?:working on|building|creating|launching)\s+[\"']?([A-Z][A-Za-z0-9_]+)", text, re.I)
        if m:
            return m.group(1).rstrip(".,")
        # "startup|project X is|will|has"  (X before verb)
        m = re.search(r"(?:startup|project|company|business|venture|product|platform)\s+([A-Z][A-Za-z0-9_]+)\s+(?:is|will|has|aims)", text, re.I)
        if m:
            return m.group(1).rstrip(".,")
        # "(my|our|the|a) X (is|called|named) Y"
        m = re.search(r"(?:my|our|the|a)\s+(?:startup|project|company|business|product|platform)\s+(?:is|called|named)\s+[\"']?([A-Z][A-Za-z0-9_]+)", text, re.I)
        if m:
            return m.group(1).rstrip(".,")
        # "called|named X" standalone
        m = re.search(r"(?:called|named)\s+[\"']?([A-Z][A-Za-z0-9_]+)", text, re.I)
        if m:
            return m.group(1).rstrip(".,")
        return item.short_summary[:40] if item.short_summary else None

    def _extract_milestones(self, text: str) -> list[str]:
        """Extract milestone-like phrases."""
        milestones = []
        # Split on newlines or bullet points
        lines = re.split(r'\n|•|\*|- ', text)
        for line in lines:
            line = line.strip()
            if not line:
                continue
            if any(pat.search(line) for pat in _MILESTONE_PATTERNS):
                milestones.append(line[:100])
        return milestones[:5]  # cap at 5

    # ------------------------------------------------------------------
    # Notification
    # ------------------------------------------------------------------

    def _notify(self, item: MemoryItem, report: dict[str, Any]) -> None:
        """Send a notification about what was created."""
        parts = []
        if report["projects"]:
            names = ", ".join(p["name"] for p in report["projects"])
            parts.append(f"Project: {names}")
        if report["tasks"]:
            parts.append(f"{len(report['tasks'])} task(s)")
        if report["events"]:
            parts.append(f"{len(report['events'])} event(s)")

        title = f"Created from memory: {', '.join(parts)}"
        body_parts = []
        for p in report["projects"]:
            body_parts.append(f"Project: {p['name']} (id: {p['id']})")
        for t in report["tasks"]:
            body_parts.append(f"Task: {t['title'][:60]}")
        for e in report["events"]:
            body_parts.append(f"Event: {e['title'][:60]}")

        dedup_key = f"memory_plan_{item.id}"
        if not self._notifications.exists_key(dedup_key):
            self._notifications.add(
                title=title,
                kind="memory_plan",
                body="\n".join(body_parts),
                ref_type="memory_item",
                ref_id=item.id,
                dedup_key=dedup_key,
                priority="medium",
            )
            logger.info("Notification sent for memory '%s' planning integration", item.id)
