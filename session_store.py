"""Production-ready encrypted server-side persistent session store (AES-256-GCM + SHA-256 session ID hash).

Security invariants:
- Stores ONLY SHA-256 hex digest (`session_id_hash`) in DB — never stores raw bearer session_id.
- Encrypts payload with standard AES-256-GCM (`cryptography`) + fresh 12-byte random nonce per write.
- Key comes from SESSION_SECRET env var (required when SESSION_DATABASE_URL is set).
- Storage backend:
  - Production (Render Free): PostgreSQL `app_private.server_sessions` via SESSION_DATABASE_URL (psycopg).
  - Local development: SQLite `.cache/auth_sessions.db`.
"""
from __future__ import annotations

import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from auth import AuthUser

COOKIE_NAME = "toeic_sid"
DEFAULT_SESSION_TTL_S = 7 * 24 * 3600  # 7 days
_CIPHER_PREFIX = "v2gcm:"
_LOCK = threading.Lock()


def _default_cache_dir() -> Path:
    d = Path(__file__).resolve().parent / ".cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get_aes_key(cache_dir: Path, *, require_env: bool = False) -> bytes:
    env_secret = os.getenv("SESSION_SECRET", "").strip()
    if env_secret:
        return hashlib.sha256(env_secret.encode("utf-8")).digest()
    if require_env:
        raise RuntimeError("Thiếu biến môi trường SESSION_SECRET cho production session encryption.")
    key_file = cache_dir / ".session_key"
    if key_file.exists():
        raw = key_file.read_bytes().strip()
        if len(raw) >= 32:
            return hashlib.sha256(raw).digest()
    new_key = secrets.token_bytes(32)
    key_file.write_bytes(new_key)
    return hashlib.sha256(new_key).digest()


def hash_session_id(session_id: str) -> str:
    """Hash opaque session_id with SHA-256 before DB storage (never store raw bearer session_id)."""
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def encrypt_payload(plaintext: bytes, key: bytes) -> str:
    """Encrypt bytes with AES-256-GCM and a fresh 12-byte random nonce."""
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key).encrypt(nonce, plaintext, None)
    return _CIPHER_PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_payload(token: str, key: bytes) -> bytes | None:
    """Decrypt AES-256-GCM token; safely returns None for legacy, tampered, or mismatched-key payloads."""
    if not token or not token.startswith(_CIPHER_PREFIX):
        return None
    try:
        raw = base64.urlsafe_b64decode(token[len(_CIPHER_PREFIX) :].encode("ascii"))
        if len(raw) < 12 + 16:
            return None
        nonce, ct = raw[:12], raw[12:]
        return AESGCM(key).decrypt(nonce, ct, None)
    except Exception:
        return None


class EncryptedSessionStore:
    """Encrypted server-side session store (SQLite for local dev; Postgres app_private for production)."""

    def __init__(self, db_path: Path | None = None, *, database_url: str | None = None) -> None:
        self.database_url = (database_url if database_url is not None else os.getenv("SESSION_DATABASE_URL", "")).strip()
        cache_dir = db_path.parent if db_path else _default_cache_dir()
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path or (cache_dir / "auth_sessions.db")
        self._key = _get_aes_key(cache_dir, require_env=bool(self.database_url))
        if not self.database_url:
            self._init_sqlite()

    def _init_sqlite(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_sessions_v2 (
                    session_id_hash TEXT PRIMARY KEY,
                    payload_enc TEXT NOT NULL,
                    expires_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def create_session(self, user: AuthUser, *, ttl_seconds: int = DEFAULT_SESSION_TTL_S) -> str:
        sid = secrets.token_urlsafe(32)
        self.save_session(sid, user, ttl_seconds=ttl_seconds)
        return sid

    def save_session(self, session_id: str, user: AuthUser, *, ttl_seconds: int = DEFAULT_SESSION_TTL_S) -> None:
        now = time.time()
        payload = json.dumps(
            {
                "user_id": user.user_id,
                "email": user.email,
                "display_name": user.display_name,
                "avatar_url": user.avatar_url,
                "access_token": user.access_token,
                "refresh_token": user.refresh_token,
                "expires_at": user.expires_at,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        enc = encrypt_payload(payload, self._key)
        sid_hash = hash_session_id(session_id)
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app_private.server_sessions (session_id_hash, payload_enc, expires_at, updated_at)
                        VALUES (%s, %s, to_timestamp(%s), NOW())
                        ON CONFLICT (session_id_hash) DO UPDATE
                        SET payload_enc = EXCLUDED.payload_enc, expires_at = EXCLUDED.expires_at, updated_at = NOW()
                        """,
                        (sid_hash, enc, now + ttl_seconds),
                    )
                conn.commit()
            return
        with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO auth_sessions_v2 (session_id_hash, payload_enc, expires_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid_hash, enc, now + ttl_seconds, now),
            )
            conn.commit()

    def load_session(self, session_id: str) -> AuthUser | None:
        if not session_id:
            return None
        now = time.time()
        sid_hash = hash_session_id(session_id)
        enc = None
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT payload_enc, EXTRACT(EPOCH FROM expires_at) FROM app_private.server_sessions WHERE session_id_hash = %s",
                        (sid_hash,),
                    )
                    row = cur.fetchone()
                    if not row:
                        return None
                    enc, exp = row
                    if now >= float(exp):
                        cur.execute("DELETE FROM app_private.server_sessions WHERE session_id_hash = %s", (sid_hash,))
                        conn.commit()
                        return None
        else:
            with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT payload_enc, expires_at FROM auth_sessions_v2 WHERE session_id_hash = ?",
                    (sid_hash,),
                ).fetchone()
                if not row:
                    return None
                enc, exp = row
                if now >= float(exp):
                    conn.execute("DELETE FROM auth_sessions_v2 WHERE session_id_hash = ?", (sid_hash,))
                    conn.commit()
                    return None
        raw = decrypt_payload(enc, self._key)
        if not raw:
            return None
        data = json.loads(raw.decode("utf-8"))
        return AuthUser(
            user_id=str(data["user_id"]),
            email=str(data.get("email") or ""),
            display_name=str(data.get("display_name") or ""),
            avatar_url=str(data.get("avatar_url") or ""),
            access_token=str(data.get("access_token") or ""),
            refresh_token=str(data.get("refresh_token") or ""),
            expires_at=float(data.get("expires_at") or 0.0),
        )

    def revoke_session(self, session_id: str) -> None:
        if not session_id:
            return
        sid_hash = hash_session_id(session_id)
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM app_private.server_sessions WHERE session_id_hash = %s", (sid_hash,))
                conn.commit()
            return
        with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute("DELETE FROM auth_sessions_v2 WHERE session_id_hash = ?", (sid_hash,))
            conn.commit()

    def cleanup_expired_sessions(self) -> int:
        now = time.time()
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM app_private.server_sessions WHERE expires_at <= NOW()")
                    count = cur.rowcount or 0
                conn.commit()
            return count
        with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
            cur = conn.execute("DELETE FROM auth_sessions_v2 WHERE expires_at <= ?", (now,))
            conn.commit()
            return cur.rowcount or 0

    def store_oauth_verifier(self, oauth_state: str, code_verifier: str, *, ttl_seconds: int = 600) -> None:
        enc = encrypt_payload(code_verifier.encode("utf-8"), self._key)
        key_hash = hash_session_id(f"pkce:{oauth_state}")
        now = time.time()
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO app_private.server_sessions (session_id_hash, payload_enc, expires_at, updated_at)
                        VALUES (%s, %s, to_timestamp(%s), NOW())
                        ON CONFLICT (session_id_hash) DO UPDATE
                        SET payload_enc = EXCLUDED.payload_enc, expires_at = EXCLUDED.expires_at, updated_at = NOW()
                        """,
                        (key_hash, enc, now + ttl_seconds),
                    )
                conn.commit()
            return
        with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO auth_sessions_v2 (session_id_hash, payload_enc, expires_at, updated_at) VALUES (?, ?, ?, ?)",
                (key_hash, enc, now + ttl_seconds, now),
            )
            conn.commit()

    def consume_oauth_verifier(self, oauth_state: str) -> str | None:
        if not oauth_state:
            return None
        key_hash = hash_session_id(f"pkce:{oauth_state}")
        now = time.time()
        enc = None
        if self.database_url:
            import psycopg
            with _LOCK, psycopg.connect(self.database_url) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM app_private.server_sessions WHERE session_id_hash = %s RETURNING payload_enc, EXTRACT(EPOCH FROM expires_at)",
                        (key_hash,),
                    )
                    row = cur.fetchone()
                conn.commit()
                if not row:
                    return None
                enc, exp = row
                if now >= float(exp):
                    return None
        else:
            with _LOCK, closing(sqlite3.connect(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT payload_enc, expires_at FROM auth_sessions_v2 WHERE session_id_hash = ?",
                    (key_hash,),
                ).fetchone()
                conn.execute("DELETE FROM auth_sessions_v2 WHERE session_id_hash = ?", (key_hash,))
                conn.commit()
                if not row:
                    return None
                enc, exp = row
                if now >= float(exp):
                    return None
        raw = decrypt_payload(enc, self._key)
        return raw.decode("utf-8") if raw else None
