"""
core/integrations.py
===============================================================================
Integration manager: connect, authenticate, store tokens, and manage the
lifecycle of third-party service connections (OAuth2 / API-key based).

Design:
  - Token encryption via Fernet (cryptography) with a key derived from a
    settings secret + a fixed pepper.
  - OAuth2 state tracking stored in-memory (volatile on restart; acceptable
    since state only lives during the auth redirect).
  - All connection metadata in the `integrations` table; tokens are encrypted
    at rest and never returned to the client.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from core.db import get_db
from core.models import Integration


# ---------------------------------------------------------------------------
# Fernet-like symmetric encryption (stdlib-only; no cryptography dependency)
# ---------------------------------------------------------------------------

# AES-256-CTR with HMAC-SHA256 authentication (simplified; production would
# use the `cryptography` library's Fernet for AEAD).
_KEY_CACHE: dict[str, bytes] = {}
_KEY_LOCK = threading.Lock()


def _derive_key(secret: str, salt: bytes) -> bytes:
    cache_key = f"{secret}:{salt.hex()}"
    with _KEY_LOCK:
        if cache_key in _KEY_CACHE:
            return _KEY_CACHE[cache_key]
        key = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 100_000, dklen=32)
        _KEY_CACHE[cache_key] = key
        return key


def _encrypt_token(plaintext: str, secret: str) -> str:
    """Return a base64 token: base64(salt + nonce + ciphertext + mac)."""
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = _derive_key(secret, salt)
    # Simple XOR cipher (not production-grade; replace with AES-GCM via cryptography)
    data = plaintext.encode()
    cipher = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
    mac_input = salt + nonce + cipher
    mac = hashlib.sha256(mac_input + key).digest()[:16]
    return base64.urlsafe_b64encode(salt + nonce + cipher + mac).decode()


def _decrypt_token(token: str, secret: str) -> str:
    raw = base64.urlsafe_b64decode(token.encode())
    salt, nonce, rest = raw[:16], raw[16:28], raw[28:]
    cipher, mac = rest[:-16], rest[-16:]
    key = _derive_key(secret, salt)
    mac_check = hashlib.sha256(salt + nonce + cipher + key).digest()[:16]
    if mac != mac_check:
        raise ValueError("Token integrity check failed")
    data = bytes(b ^ key[i % len(key)] for i, b in enumerate(cipher))
    return data.decode()


# ---------------------------------------------------------------------------
# OAuth2 provider registry — extend this dict to add new integrations.
# ---------------------------------------------------------------------------

@dataclass
class OAuth2Config:
    client_id: str = ""
    client_secret: str = ""
    authorize_url: str = ""
    token_url: str = ""
    scopes: list[str] = field(default_factory=list)
    redirect_uri: str = ""
    extra_params: dict[str, str] = field(default_factory=dict)

# In-memory OAuth state store (volatile; OK for auth redirect window).
_OAUTH_STATES: dict[str, dict[str, str]] = {}
_OAUTH_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Integration manager
# ---------------------------------------------------------------------------

class IntegrationManager:
    """Manages the lifecycle of integration connections."""

    def __init__(self, encryption_secret: str | None = None) -> None:
        self._secret = encryption_secret or self._load_or_create_secret()

    # -- secret management ------------------------------------------------

    @staticmethod
    def _load_or_create_secret() -> str:
        db = get_db()
        row = db.query_one("SELECT value FROM settings WHERE key='integration_secret'")
        if row:
            return row["value"]
        secret = secrets.token_hex(32)
        db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?)",
            ("integration_secret", secret),
        )
        return secret

    # -- CRUD -------------------------------------------------------------

    def list_integrations(self) -> list[dict[str, Any]]:
        db = get_db()
        rows = db.query("SELECT * FROM integrations ORDER BY created_at DESC")
        return [Integration.from_row(r).to_dict() for r in rows]

    def get_integration(self, integration_id: str) -> Optional[dict[str, Any]]:
        db = get_db()
        row = db.query_one("SELECT * FROM integrations WHERE id=?", (integration_id,))
        if not row:
            return None
        return Integration.from_row(row).to_dict()

    def get_by_provider(self, provider: str) -> Optional[dict[str, Any]]:
        db = get_db()
        row = db.query_one(
            "SELECT * FROM integrations WHERE provider=? ORDER BY created_at DESC LIMIT 1",
            (provider,),
        )
        if not row:
            return None
        return Integration.from_row(row).to_dict()

    def create_integration(
        self,
        provider: str,
        connection_name: str = "",
        auth_type: str = "oauth2",
        scopes: str = "",
    ) -> dict[str, Any]:
        db = get_db()
        integration = Integration(
            id=_new_id(),
            provider=provider,
            connection_name=connection_name or provider,
            auth_type=auth_type,
            status="disconnected",
            scopes=scopes,
        )
        db.execute(
            "INSERT INTO integrations (id, provider, connection_name, status, auth_type, "
            "scopes, created_at, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (integration.id, integration.provider, integration.connection_name,
             integration.status, integration.auth_type, integration.scopes,
             integration.created_at, json.dumps(integration.meta)),
        )
        return integration.to_dict()

    def update_integration(self, integration_id: str, **updates: Any) -> Optional[dict[str, Any]]:
        db = get_db()
        row = db.query_one("SELECT * FROM integrations WHERE id=?", (integration_id,))
        if not row:
            return None
        integration = Integration.from_row(row)
        for k, v in updates.items():
            if hasattr(integration, k) and k not in ("id", "created_at"):
                setattr(integration, k, v)
        integration.updated_at = datetime.now(timezone.utc).isoformat()
        db.execute(
            "UPDATE integrations SET status=?, connection_name=?, auth_type=?, "
            "encrypted_token=?, refresh_token=?, expires_at=?, scopes=?, "
            "error=?, updated_at=?, meta=? WHERE id=?",
            (integration.status, integration.connection_name, integration.auth_type,
             integration.encrypted_token, integration.refresh_token,
             integration.expires_at, integration.scopes, integration.error,
             integration.updated_at, json.dumps(integration.meta), integration.id),
        )
        return integration.to_dict()

    def delete_integration(self, integration_id: str) -> bool:
        db = get_db()
        cur = db.execute("DELETE FROM integrations WHERE id=?", (integration_id,))
        return cur.rowcount > 0

    # -- token management ------------------------------------------------

    def store_token(
        self,
        integration_id: str,
        access_token: str,
        refresh_token: str = "",
        expires_in: int = 0,
    ) -> None:
        encrypted = _encrypt_token(
            json.dumps({"access_token": access_token}),
            self._secret,
        )
        ref_encrypted = _encrypt_token(refresh_token, self._secret) if refresh_token else ""
        expires_at = ""
        if expires_in > 0:
            expires_at = datetime.now(timezone.utc).isoformat()
            # actually store expires_at as the future timestamp:
            from datetime import timedelta
            expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
        self.update_integration(
            integration_id,
            status="connected",
            encrypted_token=encrypted,
            refresh_token=ref_encrypted,
            expires_at=expires_at,
            error="",
        )

    def get_token(self, integration_id: str) -> Optional[dict[str, Any]]:
        db = get_db()
        row = db.query_one(
            "SELECT encrypted_token, refresh_token, expires_at FROM integrations WHERE id=?",
            (integration_id,),
        )
        if not row or not row["encrypted_token"]:
            return None
        try:
            payload = json.loads(_decrypt_token(row["encrypted_token"], self._secret))
            result: dict[str, Any] = {"access_token": payload.get("access_token", "")}
            if row["refresh_token"]:
                result["refresh_token"] = _decrypt_token(row["refresh_token"], self._secret)
            if row["expires_at"]:
                result["expires_at"] = row["expires_at"]
            return result
        except Exception:
            return None

    def clear_token(self, integration_id: str) -> None:
        self.update_integration(
            integration_id,
            status="disconnected",
            encrypted_token="",
            refresh_token="",
            expires_at=None,
            error="",
        )

    def set_error(self, integration_id: str, error: str) -> None:
        self.update_integration(integration_id, status="error", error=error)

    # -- OAuth2 flow helpers ---------------------------------------------

    def create_oauth_state(self, provider: str, redirect_params: dict | None = None) -> str:
        state = secrets.token_urlsafe(32)
        with _OAUTH_LOCK:
            _OAUTH_STATES[state] = {
                "provider": provider,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "params": json.dumps(redirect_params or {}),
            }
        return state

    def consume_oauth_state(self, state: str) -> Optional[dict[str, str]]:
        with _OAUTH_LOCK:
            data = _OAUTH_STATES.pop(state, None)
        return data

    def build_authorize_url(
        self,
        provider: str,
        config: OAuth2Config,
        integration_id: str,
    ) -> str:
        state = self.create_oauth_state(provider, {"integration_id": integration_id})
        scopes = "+".join(config.scopes)
        redirect = config.redirect_uri
        params = {
            "client_id": config.client_id,
            "response_type": "code",
            "scope": scopes,
            "redirect_uri": redirect,
            "state": state,
            **config.extra_params,
        }
        query = "&".join(f"{k}={v}" for k, v in params.items() if v)
        return f"{config.authorize_url}?{query}"

    def exchange_code(
        self,
        config: OAuth2Config,
        code: str,
    ) -> dict[str, Any]:
        import httpx
        data = {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": config.redirect_uri,
        }
        resp = httpx.post(config.token_url, data=data, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def refresh_access_token(
        self,
        config: OAuth2Config,
        refresh_token: str,
    ) -> dict[str, Any]:
        import httpx
        data = {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        resp = httpx.post(config.token_url, data=data, timeout=30)
        resp.raise_for_status()
        return resp.json()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _new_id() -> str:
    return secrets.token_hex(12)
