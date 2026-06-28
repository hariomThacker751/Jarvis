"""
memory.py
===============================================================================
The user's living knowledge base — the agent's understanding of YOU.

Unlike personal_brain.yaml (static, manually edited), this module:
1. Learns from conversations — extracts facts about you automatically
2. Has a structured onboarding flow — asks targeted questions to build a profile
3. Persists everything to disk as JSON (survives restarts)
4. Provides a single get_context() call that returns everything the agent knows
   about you, ready to inject into any system prompt

This is what makes the agent actually "know you."
===============================================================================
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_DATA_DIR = Path(__file__).resolve().parent / "data"
_MEMORY_FILE = _DATA_DIR / "user_memory.json"
_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# Memory schema — everything the agent knows about you
# ===========================================================================
_DEFAULT_MEMORY = {
    "profile": {
        "name": "",
        "nickname": "",
        "age": "",
        "location": "",
        "occupation": "",
        "company": "",
        "education": "",
        "languages_spoken": [],
        "relationship_status": "",
    },
    "preferences": {
        "music": [],
        "movies": [],
        "food": [],
        "hobbies": [],
        "communication_style": "",
        "wake_time": "",
        "sleep_time": "",
        "browser": "brave",
    },
    "contacts": {},  # name -> { relation, notes }
    "skills_and_work": {
        "programming_languages": [],
        "frameworks": [],
        "domain_expertise": [],
        "current_projects": [],
        "achievements": [],
    },
    "daily_life": {
        "routine": [],
        "frequent_apps": [],
        "goals": [],
    },
    "facts": [],  # freeform list of {"fact": "...", "source": "...", "ts": "..."}
    "conversations_summary": [],  # last N conversation summaries
    "onboarding_complete": False,
    "last_updated": "",
}

# ===========================================================================
# Onboarding questions — asked one at a time to build initial profile
# ===========================================================================
ONBOARDING_QUESTIONS = [
    ("name", "What's your full name?"),
    ("nickname", "What should I call you? (nickname or first name)"),
    ("age", "How old are you?"),
    ("location", "Where are you based? (city, country)"),
    ("occupation", "What do you do? (job title / student / etc.)"),
    ("company", "What company or institution are you with?"),
    ("education", "What's your educational background? (degree, college)"),
    ("languages_spoken", "What languages do you speak?"),
    ("music", "What kind of music do you like? (genres, artists)"),
    ("hobbies", "What are your hobbies or interests?"),
    ("goals", "What are your current goals? (career, personal, anything)"),
    ("communication_style", "How do you prefer I communicate? (casual, formal, brief, detailed)"),
    ("frequent_apps", "What apps/websites do you use daily?"),
    ("contacts_close", "Who are the people closest to you? (name and relation, e.g. 'Hetvi - girlfriend', 'Mom - Sunita')"),
]


# ===========================================================================
# Load / save
# ===========================================================================
def _load() -> dict:
    if _MEMORY_FILE.exists():
        try:
            data = json.loads(_MEMORY_FILE.read_text(encoding="utf-8"))
            # Merge with defaults for any new keys added in updates
            merged = json.loads(json.dumps(_DEFAULT_MEMORY))
            for k, v in data.items():
                if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
                    merged[k].update(v)
                else:
                    merged[k] = v
            return merged
        except Exception:
            return json.loads(json.dumps(_DEFAULT_MEMORY))
    return json.loads(json.dumps(_DEFAULT_MEMORY))


def _save(mem: dict) -> None:
    mem["last_updated"] = _now_iso()
    _MEMORY_FILE.write_text(json.dumps(mem, indent=2, ensure_ascii=False), encoding="utf-8")


# ===========================================================================
# Public API
# ===========================================================================
def get_memory() -> dict:
    """Return the full memory dict."""
    return _load()


def update_field(path: str, value: Any) -> dict:
    """
    Update a field by dot-path. e.g. update_field("profile.name", "Divya")
    For list fields, value is appended if not already present.
    """
    mem = _load()
    keys = path.split(".")
    obj = mem
    for k in keys[:-1]:
        obj = obj.setdefault(k, {})
    last = keys[-1]
    existing = obj.get(last)
    if isinstance(existing, list):
        if isinstance(value, list):
            for v in value:
                if v not in existing:
                    existing.append(v)
        elif value not in existing:
            existing.append(value)
    else:
        obj[last] = value
    _save(mem)
    return mem


def add_contact(name: str, relation: str = "", notes: str = "") -> dict:
    mem = _load()
    mem["contacts"][name.strip().title()] = {
        "relation": relation,
        "notes": notes,
        "added": _now_iso(),
    }
    _save(mem)
    return mem


def add_fact(fact: str, source: str = "conversation") -> dict:
    mem = _load()
    mem["facts"].append({"fact": fact, "source": source, "ts": _now_iso()})
    # Keep last 200 facts
    mem["facts"] = mem["facts"][-200:]
    _save(mem)
    return mem


def set_onboarding_complete() -> dict:
    mem = _load()
    mem["onboarding_complete"] = True
    _save(mem)
    return mem


def get_next_onboarding_question() -> Optional[tuple[str, str]]:
    """Return (field_key, question) for the next unanswered onboarding question, or None."""
    mem = _load()
    if mem.get("onboarding_complete"):
        return None
    for key, question in ONBOARDING_QUESTIONS:
        # Check if this field is already filled
        if key == "contacts_close":
            if mem.get("contacts"):
                continue
        elif key in ("music", "hobbies", "goals", "frequent_apps", "languages_spoken"):
            parent = "preferences" if key in ("music", "hobbies") else "daily_life"
            if key == "languages_spoken":
                parent = "profile"
            val = mem.get(parent, {}).get(key, [])
            if val:
                continue
        elif key == "communication_style":
            if mem.get("preferences", {}).get(key):
                continue
        else:
            if mem.get("profile", {}).get(key):
                continue
        return (key, question)
    # All answered
    set_onboarding_complete()
    return None


def process_onboarding_answer(key: str, answer: str) -> dict:
    """Store an onboarding answer in the right place."""
    mem = _load()
    answer = answer.strip()

    if key == "contacts_close":
        # Parse "Hetvi - girlfriend, Mom - Sunita" style
        for part in re.split(r"[,;\n]", answer):
            part = part.strip()
            if not part:
                continue
            if " - " in part:
                name, rel = part.split(" - ", 1)
                add_contact(name.strip(), rel.strip())
            else:
                add_contact(part)
        return _load()

    list_fields = {"music", "hobbies", "goals", "frequent_apps", "languages_spoken"}
    if key in list_fields:
        items = [x.strip() for x in re.split(r"[,;\n]", answer) if x.strip()]
        if key in ("music", "hobbies"):
            update_field(f"preferences.{key}", items)
        elif key == "languages_spoken":
            update_field(f"profile.{key}", items)
        else:
            update_field(f"daily_life.{key}", items)
    elif key == "communication_style":
        update_field("preferences.communication_style", answer)
    else:
        update_field(f"profile.{key}", answer)

    return _load()


def extract_facts_from_text(text: str, llm_extract=None) -> list[str]:
    """
    Extract personal facts from a user message. If llm_extract is provided,
    uses the LLM; otherwise does basic regex extraction.
    """
    facts = []
    # Basic extraction patterns
    patterns = [
        (r"(?:my name is|i am|i'm|call me)\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)", "name"),
        (r"(?:i live in|i'm from|based in|i'm in)\s+(.+?)(?:\.|$)", "location"),
        (r"(?:i work at|i'm at|working at)\s+(.+?)(?:\.|$)", "work"),
        (r"(?:i like|i love|i enjoy|my favorite)\s+(.+?)(?:\.|$)", "preference"),
        (r"(?:i'm a|i am a|my job is)\s+(.+?)(?:\.|$)", "occupation"),
    ]
    for pattern, category in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            facts.append(f"[{category}] {m.group(1).strip()}")
    return facts


def get_context_block() -> str:
    """
    Return a formatted text block of everything known about the user,
    suitable for injection into an agent system prompt.
    """
    mem = _load()
    lines = ["# What I Know About You\n"]

    # Profile
    p = mem.get("profile", {})
    if p.get("name"):
        lines.append(f"Name: {p['name']}")
    if p.get("nickname"):
        lines.append(f"Call you: {p['nickname']}")
    if p.get("age"):
        lines.append(f"Age: {p['age']}")
    if p.get("location"):
        lines.append(f"Location: {p['location']}")
    if p.get("occupation"):
        lines.append(f"Occupation: {p['occupation']}")
    if p.get("company"):
        lines.append(f"Company/Institution: {p['company']}")
    if p.get("education"):
        lines.append(f"Education: {p['education']}")
    if p.get("languages_spoken"):
        lines.append(f"Languages: {', '.join(p['languages_spoken'])}")

    # Preferences
    pr = mem.get("preferences", {})
    if pr.get("music"):
        lines.append(f"Music taste: {', '.join(pr['music'])}")
    if pr.get("hobbies"):
        lines.append(f"Hobbies: {', '.join(pr['hobbies'])}")
    if pr.get("communication_style"):
        lines.append(f"Preferred communication: {pr['communication_style']}")

    # Contacts
    contacts = mem.get("contacts", {})
    if contacts:
        lines.append("\nPeople you know:")
        for name, info in contacts.items():
            rel = info.get("relation", "")
            lines.append(f"  - {name}" + (f" ({rel})" if rel else ""))

    # Skills
    sw = mem.get("skills_and_work", {})
    if sw.get("domain_expertise"):
        lines.append(f"\nExpertise: {', '.join(sw['domain_expertise'])}")
    if sw.get("current_projects"):
        lines.append(f"Current projects: {', '.join(sw['current_projects'])}")

    # Goals
    dl = mem.get("daily_life", {})
    if dl.get("goals"):
        lines.append(f"\nGoals: {', '.join(dl['goals'])}")
    if dl.get("frequent_apps"):
        lines.append(f"Frequent apps: {', '.join(dl['frequent_apps'])}")

    # Recent facts
    facts = mem.get("facts", [])[-10:]
    if facts:
        lines.append("\nRecent things I learned about you:")
        for f in facts:
            lines.append(f"  - {f['fact']}")

    return "\n".join(lines)


# ===========================================================================
# CLI test
# ===========================================================================
if __name__ == "__main__":
    print("=== MEMORY STATE ===")
    print(get_context_block())
    print("\n=== NEXT ONBOARDING QUESTION ===")
    q = get_next_onboarding_question()
    print(q[1] if q else "Onboarding complete!")
