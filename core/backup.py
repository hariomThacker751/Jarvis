"""
core/backup.py
===============================================================================
Encrypted backup / restore — the foundation for cross-device sync (Phase 4).

Exports the whole workspace (tasks, calendar, memory, projects, automations,
settings, delegations) to a single JSON document, then encrypts it under a key
derived from YOUR passphrase. Only you hold the key — the blueprint's
"encrypted, your key" requirement.

Crypto: uses `cryptography`'s Fernet (AES-128-CBC + HMAC) when available; falls
back to a stdlib-only authenticated scheme (PBKDF2-SHA256 key derivation, a
SHA-256 counter-mode keystream, encrypt-then-HMAC-SHA256). Either way the format
is self-describing and a wrong passphrase fails loudly on the MAC check.
===============================================================================
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from typing import Any

from . import models
from .store import Store

_ITERATIONS = 200_000


# ---------------------------------------------------------------------------
# Crypto
# ---------------------------------------------------------------------------
def _derive(passphrase: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, _ITERATIONS, dklen=32)


def _keystream(key: bytes, nonce: bytes, n: int) -> bytes:
    out = bytearray()
    i = 0
    while len(out) < n:
        out += hashlib.sha256(key + nonce + i.to_bytes(8, "big")).digest()
        i += 1
    return bytes(out[:n])


def encrypt(plaintext: bytes, passphrase: str) -> str:
    salt = os.urandom(16)
    try:
        from cryptography.fernet import Fernet  # type: ignore
        key = base64.urlsafe_b64encode(_derive(passphrase, salt))
        token = Fernet(key).encrypt(plaintext)
        return "F1:" + base64.b64encode(salt).decode() + ":" + token.decode()
    except Exception:
        nonce = os.urandom(16)
        key = _derive(passphrase, salt)
        ks = _keystream(key, nonce, len(plaintext))
        cipher = bytes(a ^ b for a, b in zip(plaintext, ks))
        mac = hmac.new(key, salt + nonce + cipher, hashlib.sha256).digest()
        return "S1:" + base64.b64encode(salt + nonce + mac + cipher).decode()


def decrypt(token: str, passphrase: str) -> bytes:
    if token.startswith("F1:"):
        from cryptography.fernet import Fernet  # type: ignore
        _, salt_b64, ftoken = token.split(":", 2)
        salt = base64.b64decode(salt_b64)
        key = base64.urlsafe_b64encode(_derive(passphrase, salt))
        return Fernet(key).decrypt(ftoken.encode())
    if token.startswith("S1:"):
        blob = base64.b64decode(token[3:])
        salt, nonce, mac, cipher = blob[:16], blob[16:32], blob[32:64], blob[64:]
        key = _derive(passphrase, salt)
        expected = hmac.new(key, salt + nonce + cipher, hashlib.sha256).digest()
        if not hmac.compare_digest(mac, expected):
            raise ValueError("Wrong passphrase or corrupt backup.")
        ks = _keystream(key, nonce, len(cipher))
        return bytes(a ^ b for a, b in zip(cipher, ks))
    raise ValueError("Unrecognized backup format.")


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------
def export_state(store: Store) -> dict[str, Any]:
    return {
        "version": 2,
        "tasks": [t.to_dict() for t in store.tasks.list()],
        "notes": [n.to_dict() for n in store.notes.list()],
        "calendar": [e.to_dict() for e in store.calendar.list()],
        "projects": [p.to_dict() for p in store.projects.list()],
        "automations": [a.to_dict() for a in store.automations.list()],
        "facts": [f.to_dict() for f in store.memory.facts(limit=100000)],
        "entities": [e.to_dict() for e in store.memory.entities()],
        "settings_plan": store.settings.get_json("plan"),
        "tone_samples": store.settings.get_tone_samples(),
    }


def import_state(store: Store, data: dict[str, Any]) -> dict[str, int]:
    report = {"tasks": 0, "calendar": 0, "projects": 0, "automations": 0,
              "facts": 0, "entities": 0, "notes": 0}

    for t in data.get("tasks", []):
        store.tasks.upsert(models.Task(
            id=t.get("id") or "", title=t.get("task") or t.get("title") or "(untitled)",
            status=t.get("status", "todo"), priority=t.get("priority", "medium"),
            due_date=t.get("due_date"), notes=t.get("notes", "") or "",
            created_at=t.get("created_at") or "", completed_at=t.get("completed_at"),
            meta=t.get("meta") or {}))
        report["tasks"] += 1

    for e in data.get("calendar", []):
        store.calendar.upsert(models.CalendarEvent(
            id=e.get("id") or "", title=e.get("title", "(untitled)"),
            start=e.get("start", ""), end=e.get("end"),
            source=e.get("source", "local"), location=e.get("location", "") or "",
            notes=e.get("notes", "") or "", created_at=e.get("created_at") or "",
            meta=e.get("meta") or {}))
        report["calendar"] += 1

    existing_proj = {p.id for p in store.projects.list()}
    for p in data.get("projects", []):
        if p.get("id") in existing_proj:
            continue
        pr = store.projects.add(p.get("name", "(project)"), goal=p.get("goal", ""),
                                milestones=(p.get("meta") or {}).get("milestones", []))
        report["projects"] += 1

    existing_autom = {a.id for a in store.automations.list()}
    for a in data.get("automations", []):
        if a.get("id") in existing_autom:
            continue
        store.automations.add(a.get("name", "(automation)"), a.get("trigger", "manual"),
                              a.get("action", "notify"), params=a.get("params") or {})
        report["automations"] += 1

    for ent in data.get("entities", []):
        store.memory.upsert_entity(ent.get("name", ""), kind=ent.get("kind", "person"),
                                   relations=ent.get("relations"),
                                   attributes=ent.get("attributes"))
        report["entities"] += 1

    existing_facts = {f.fact for f in store.memory.facts(limit=100000)}
    for f in data.get("facts", []):
        if f.get("fact") and f["fact"] not in existing_facts:
            store.memory.add_fact(f["fact"], category=f.get("category", "general"),
                                  source=f.get("source", "backup"),
                                  confidence=float(f.get("confidence", 0.8)))
            report["facts"] += 1

    existing_notes = {n.body for n in store.notes.list()}
    for n in data.get("notes", []):
        if n.get("idea") or n.get("body"):
            body = n.get("body") or n.get("idea")
            if body not in existing_notes:
                store.notes.add(body, kind=n.get("kind", "idea"), tags=n.get("tags", "") or "")
                report["notes"] += 1

    if data.get("settings_plan") is not None:
        store.settings.set_json("plan", data["settings_plan"])
    if data.get("tone_samples"):
        store.settings.add_tone_samples(data["tone_samples"])

    return report


def export_encrypted(store: Store, passphrase: str) -> str:
    raw = json.dumps(export_state(store), ensure_ascii=False, default=str).encode("utf-8")
    return encrypt(raw, passphrase)


def import_encrypted(store: Store, token: str, passphrase: str) -> dict[str, int]:
    raw = decrypt(token, passphrase)
    data = json.loads(raw.decode("utf-8"))
    return import_state(store, data)
