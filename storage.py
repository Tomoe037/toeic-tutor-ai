"""Lightweight Conversation Storage Abstraction: SessionStorage (Guest) & SupabaseStorage (RLS).

Design invariants:
- No overengineering: simple duck-typed interface for conversations, messages, and preferences.
- SupabaseStorage ALWAYS authenticates with user-scoped Bearer access_token (RLS enforced).
- Deduplicates messages on Streamlit rerun via (conversation_id, client_turn_id, role).
- Never writes per streaming token; writes only on completed/cancelled/interrupted/error turns.
- Never silently pretends a failed DB write succeeded; never mixes Guest and signed-in accounts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import uuid

import requests

from auth import AuthConfig, AuthUser


@dataclass
class StoredConversation:
    id: str
    title: str
    active_topic: str = ""
    updated_at: str = ""


@dataclass
class StoredMessage:
    role: str  # "user" | "assistant"
    content: str
    status: str = "completed"
    seq_num: int = 0
    client_turn_id: str = ""
    citations_meta: list[dict] = field(default_factory=list)


class SessionStorage:
    """In-memory session-local storage for Guest mode and offline unit tests (0 network calls)."""

    def __init__(self) -> None:
        self._convs: dict[str, StoredConversation] = {}
        self._msgs: dict[str, list[StoredMessage]] = {}
        self._seen_keys: set[tuple[str, str, str]] = set()
        self._prefs: dict = {}

    def list_conversations(self) -> tuple[list[StoredConversation], str]:
        items = sorted(self._convs.values(), key=lambda c: c.updated_at, reverse=True)
        return items, ""

    def create_conversation(self, title: str = "Hội thoại mới") -> tuple[StoredConversation | None, str]:
        cid = f"local-{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conv = StoredConversation(id=cid, title=title, updated_at=now)
        self._convs[cid] = conv
        self._msgs[cid] = []
        return conv, ""

    def rename_conversation(self, conv_id: str, new_title: str) -> tuple[bool, str]:
        conv = self._convs.get(conv_id)
        if not conv:
            return False, "Không tìm thấy hội thoại."
        conv.title = new_title.strip() or conv.title
        conv.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return True, ""

    def delete_conversation(self, conv_id: str) -> tuple[bool, str]:
        self._convs.pop(conv_id, None)
        self._msgs.pop(conv_id, None)
        return True, ""

    def load_messages(self, conv_id: str) -> tuple[list[StoredMessage], str]:
        msgs = sorted(self._msgs.get(conv_id, []), key=lambda m: m.seq_num)
        return msgs, ""

    def save_turn(
        self,
        conv_id: str,
        client_turn_id: str,
        user_text: str,
        assistant_text: str,
        *,
        status: str = "completed",
        seq_base: int = 0,
        citations_meta: list[dict] | None = None,
    ) -> tuple[bool, str]:
        if conv_id not in self._convs:
            return False, "Hội thoại không tồn tại."
        bucket = self._msgs.setdefault(conv_id, [])
        for role, text, offset, cites in (
            ("user", user_text, 0, []),
            ("assistant", assistant_text, 1, citations_meta or []),
        ):
            key = (conv_id, client_turn_id, role)
            if key in self._seen_keys:
                continue
            self._seen_keys.add(key)
            bucket.append(
                StoredMessage(
                    role=role,
                    content=text,
                    status=status if role == "assistant" else "completed",
                    seq_num=seq_base + offset,
                    client_turn_id=client_turn_id,
                    citations_meta=cites,
                )
            )
        self._convs[conv_id].updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return True, ""

    def load_preferences(self) -> tuple[dict, str]:
        return dict(self._prefs), ""

    def save_preferences(self, prefs: dict) -> tuple[bool, str]:
        self._prefs = dict(prefs)
        return True, ""


class SupabaseStorage:
    """User-scoped Supabase PostgREST storage (RLS enforced via Bearer access_token)."""

    def __init__(self, config: AuthConfig, user: AuthUser, *, request_fn=requests.request) -> None:
        self.config = config
        self.user = user
        self._req = request_fn

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "apikey": self.config.anon_key,
            "Authorization": f"Bearer {self.user.access_token}",
            "Content-Type": "application/json",
        }
        if extra:
            h.update(extra)
        return h

    def _url(self, table: str) -> str:
        return f"{self.config.supabase_url}/rest/v1/{table}"

    def list_conversations(self) -> tuple[list[StoredConversation], str]:
        try:
            r = self._req(
                "GET",
                self._url("conversations"),
                headers=self._headers(),
                params={"select": "id,title,active_topic,updated_at", "order": "updated_at.desc"},
                timeout=(5, 15),
            )
            if r.status_code != 200:
                return [], f"Không tải được danh sách hội thoại (HTTP {r.status_code})."
            return [
                StoredConversation(
                    id=str(row["id"]),
                    title=str(row.get("title") or "Hội thoại mới"),
                    active_topic=str(row.get("active_topic") or ""),
                    updated_at=str(row.get("updated_at") or ""),
                )
                for row in (r.json() or [])
            ], ""
        except Exception:
            return [], "Lỗi kết nối khi tải danh sách hội thoại."

    def create_conversation(self, title: str = "Hội thoại mới") -> tuple[StoredConversation | None, str]:
        try:
            r = self._req(
                "POST",
                self._url("conversations"),
                headers=self._headers({"Prefer": "return=representation"}),
                json={"user_id": self.user.user_id, "title": title},
                timeout=(5, 15),
            )
            if r.status_code not in (200, 201):
                return None, f"Không tạo được hội thoại (HTTP {r.status_code})."
            row = (r.json() or [{}])[0]
            return StoredConversation(
                id=str(row["id"]),
                title=str(row.get("title") or title),
                updated_at=str(row.get("updated_at") or ""),
            ), ""
        except Exception:
            return None, "Lỗi kết nối khi tạo hội thoại mới."

    def rename_conversation(self, conv_id: str, new_title: str) -> tuple[bool, str]:
        try:
            r = self._req(
                "PATCH",
                self._url("conversations"),
                headers=self._headers(),
                params={"id": f"eq.{conv_id}"},
                json={"title": new_title.strip(), "updated_at": datetime.now(timezone.utc).isoformat()},
                timeout=(5, 15),
            )
            return (True, "") if r.status_code in (200, 204) else (False, f"Không đổi tên được (HTTP {r.status_code}).")
        except Exception:
            return False, "Lỗi kết nối khi đổi tên hội thoại."

    def delete_conversation(self, conv_id: str) -> tuple[bool, str]:
        try:
            r = self._req(
                "DELETE",
                self._url("conversations"),
                headers=self._headers(),
                params={"id": f"eq.{conv_id}"},
                timeout=(5, 15),
            )
            return (True, "") if r.status_code in (200, 204) else (False, f"Không xóa được hội thoại (HTTP {r.status_code}).")
        except Exception:
            return False, "Lỗi kết nối khi xóa hội thoại."

    def load_messages(self, conv_id: str) -> tuple[list[StoredMessage], str]:
        try:
            r = self._req(
                "GET",
                self._url("messages"),
                headers=self._headers(),
                params={
                    "conversation_id": f"eq.{conv_id}",
                    "select": "role,content,status,seq_num,client_turn_id,citations_meta",
                    "order": "seq_num.asc",
                },
                timeout=(5, 15),
            )
            if r.status_code != 200:
                return [], f"Không tải được tin nhắn (HTTP {r.status_code})."
            return [
                StoredMessage(
                    role=str(row["role"]),
                    content=str(row.get("content") or ""),
                    status=str(row.get("status") or "completed"),
                    seq_num=int(row.get("seq_num") or 0),
                    client_turn_id=str(row.get("client_turn_id") or ""),
                    citations_meta=list(row.get("citations_meta") or []),
                )
                for row in (r.json() or [])
            ], ""
        except Exception:
            return [], "Lỗi kết nối khi tải lịch sử tin nhắn."

    def save_turn(
        self,
        conv_id: str,
        client_turn_id: str,
        user_text: str,
        assistant_text: str,
        *,
        status: str = "completed",
        seq_base: int = 0,
        citations_meta: list[dict] | None = None,
    ) -> tuple[bool, str]:
        rows = [
            {
                "conversation_id": conv_id,
                "user_id": self.user.user_id,
                "role": "user",
                "content": user_text,
                "status": "completed",
                "seq_num": seq_base,
                "client_turn_id": client_turn_id,
                "citations_meta": [],
            },
            {
                "conversation_id": conv_id,
                "user_id": self.user.user_id,
                "role": "assistant",
                "content": assistant_text,
                "status": status,
                "seq_num": seq_base + 1,
                "client_turn_id": client_turn_id,
                "citations_meta": citations_meta or [],
            },
        ]
        try:
            r = self._req(
                "POST",
                self._url("messages"),
                headers=self._headers({"Prefer": "resolution=ignore-duplicates"}),
                json=rows,
                timeout=(5, 15),
            )
            if r.status_code not in (200, 201):
                return False, f"Không lưu được tin nhắn (HTTP {r.status_code})."
            return True, ""
        except Exception:
            return False, "Lỗi kết nối khi lưu tin nhắn lên Supabase."

    def load_preferences(self) -> tuple[dict, str]:
        try:
            r = self._req(
                "GET",
                self._url("user_preferences"),
                headers=self._headers(),
                params={"user_id": f"eq.{self.user.user_id}"},
                timeout=(5, 15),
            )
            if r.status_code != 200:
                return {}, f"Không tải được sở thích học tập (HTTP {r.status_code})."
            rows = r.json() or []
            return (dict(rows[0]), "") if rows else ({}, "")
        except Exception:
            return {}, "Lỗi kết nối khi tải sở thích học tập."

    def save_preferences(self, prefs: dict) -> tuple[bool, str]:
        payload = {"user_id": self.user.user_id, **prefs, "updated_at": datetime.now(timezone.utc).isoformat()}
        try:
            r = self._req(
                "POST",
                self._url("user_preferences"),
                headers=self._headers({"Prefer": "resolution=merge-duplicates"}),
                json=payload,
                timeout=(5, 15),
            )
            return (True, "") if r.status_code in (200, 201) else (False, f"Không lưu được sở thích (HTTP {r.status_code}).")
        except Exception:
            return False, "Lỗi kết nối khi lưu sở thích học tập."


    def replace_assistant_message(
        self,
        conv_id: str,
        client_turn_id: str,
        new_content: str,
        *,
        status: str = "completed",
        seq_num: int = 1,
        citations_meta: list[dict] | None = None,
    ) -> tuple[bool, str]:
        """Atomically regenerate assistant message via PostgreSQL RPC only (never separate DELETE + INSERT)."""
        try:
            r_rpc = self._req(
                "POST",
                f"{self.config.supabase_url}/rest/v1/rpc/replace_assistant_message_atomic",
                headers=self._headers(),
                json={
                    "p_conversation_id": conv_id,
                    "p_client_turn_id": client_turn_id,
                    "p_content": new_content,
                    "p_status": status,
                    "p_citations_meta": citations_meta or [],
                },
                timeout=(5, 15),
            )
            if r_rpc.status_code in (200, 204):
                return True, ""
            if r_rpc.status_code == 404:
                return False, "Chức năng tạo lại nguyên tử chưa được kích hoạt trên database (cần chạy migration 002)."
            # Atomic RPC failed -> old assistant message remains untouched in DB!
            return False, f"Không cập nhật được câu trả lời tạo lại (HTTP {r_rpc.status_code})."
        except Exception:
            return False, "Lỗi kết nối khi cập nhật câu trả lời tạo lại."
