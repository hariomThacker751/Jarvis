"""
core/ics.py
===============================================================================
Minimal, dependency-free iCalendar (.ics) parser + importer.

Feeds the unified Plan surface from a real calendar export (Google/Apple/Outlook
all emit standard VEVENTs). Handles RFC 5545 line folding, escaped text, and the
two common DTSTART forms (DATE and DATE-TIME). Stdlib only — fully offline.
===============================================================================
"""
from __future__ import annotations

import hashlib
from typing import Any

from . import models
from .store import Store


def _unfold(text: str) -> list[str]:
    """RFC 5545: a line beginning with a space/tab continues the previous one."""
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        else:
            out.append(raw)
    return out


def _unescape(v: str) -> str:
    return (v.replace("\\n", "\n").replace("\\N", "\n")
             .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")).strip()


def _to_iso(val: str) -> str:
    """Convert an ICS date/date-time value to an ISO string. Best-effort."""
    v = val.strip()
    if "T" in v:
        # YYYYMMDDTHHMMSS(Z)
        date_part, _, time_part = v.partition("T")
        z = time_part.endswith("Z")
        time_part = time_part.rstrip("Z")
        if len(date_part) == 8 and len(time_part) >= 6:
            iso = (f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:8]}"
                   f"T{time_part[:2]}:{time_part[2:4]}:{time_part[4:6]}")
            return iso + ("Z" if z else "")
    if len(v) == 8 and v.isdigit():
        return f"{v[:4]}-{v[4:6]}-{v[6:8]}"
    return v


def parse_ics(text: str) -> list[dict[str, Any]]:
    """Return a list of event dicts: {title, start, end?, location, notes, uid}."""
    events: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in _unfold(text or ""):
        s = line.strip()
        if s == "BEGIN:VEVENT":
            cur = {}
            continue
        if s == "END:VEVENT":
            if cur and cur.get("start") and cur.get("title"):
                events.append(cur)
            cur = None
            continue
        if cur is None or ":" not in line:
            continue
        key, _, val = line.partition(":")
        name = key.split(";", 1)[0].upper()
        if name == "SUMMARY":
            cur["title"] = _unescape(val)
        elif name == "DTSTART":
            cur["start"] = _to_iso(val)
        elif name == "DTEND":
            cur["end"] = _to_iso(val)
        elif name == "LOCATION":
            cur["location"] = _unescape(val)
        elif name == "DESCRIPTION":
            cur["notes"] = _unescape(val)
        elif name == "UID":
            cur["uid"] = val.strip()
    return events


def _stable_id(ev: dict[str, Any]) -> str:
    """Deterministic id from the UID (or title+start) so re-imports dedupe."""
    seed = ev.get("uid") or f"{ev.get('title','')}|{ev.get('start','')}"
    return "ics_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def import_ics(store: Store, text: str) -> dict[str, int]:
    """Parse + upsert ICS events into the calendar store. Idempotent per UID."""
    parsed = parse_ics(text)
    added = 0
    updated = 0
    for ev in parsed:
        eid = _stable_id(ev)
        existed = store.calendar.get(eid) is not None
        store.calendar.upsert(models.CalendarEvent(
            id=eid,
            title=ev.get("title", "(untitled)"),
            start=ev["start"],
            end=ev.get("end"),
            source="ics",
            location=ev.get("location", "") or "",
            notes=ev.get("notes", "") or "",
            meta={"uid": ev.get("uid", "")},
        ))
        if existed:
            updated += 1
        else:
            added += 1
    return {"parsed": len(parsed), "added": added, "updated": updated}
