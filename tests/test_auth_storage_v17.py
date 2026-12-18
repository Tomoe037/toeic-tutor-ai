"""V1.7 unit & security tests: Auth, SessionStorage, SupabaseStorage (RLS headers, dedup, error handling) & V1.6 backlog fix."""
from __future__ import annotations

from pathlib import Path
import time
import unittest

import requests

from auth import AuthConfig, AuthUser, build_google_oauth_url, refresh_session, sign_in_with_password, sign_out
from rag import task_kind
from storage import SessionStorage, SupabaseStorage

ROOT = Path(__file__).resolve().parent.parent


class TestV17AuthAndStorage(unittest.TestCase):
    def test_v16_backlog_general_writing_after_doc_comparison(self):
        hist = [("So sánh hai tài liệu về quy định nghỉ phép.", "Policy v1 là 3 ngày, v2 là 7 ngày.")]
        q = "Viết giúp mình một email xin nghỉ phép ngắn gọn bằng tiếng Anh."
        self.assertEqual(task_kind(q, hist), "exercise")

    def test_auth_google_oauth_url_and_password_flow(self):
        cfg_off = AuthConfig("", "")
        self.assertFalse(cfg_off.is_configured)
        self.assertEqual(build_google_oauth_url(cfg_off), "")

        cfg = AuthConfig("https://demo.supabase.co", "anon-public-key", "http://localhost:8517")
        self.assertTrue(cfg.is_configured)
        url = build_google_oauth_url(cfg)
        self.assertIn("provider=google", url)
        self.assertIn("https://demo.supabase.co/auth/v1/authorize", url)

        def fake_post(endpoint, headers=None, json=None, timeout=None):
            r = requests.Response()
            r.status_code = 200
            r._content = b'{"access_token":"tok-1","refresh_token":"ref-1","expires_in":3600,"user":{"id":"u-1","email":"a@b.com","user_metadata":{"full_name":"Hoc Vien"}}}'
            return r

        user, err = sign_in_with_password(cfg, "a@b.com", "secret", post_fn=fake_post)
        self.assertEqual(err, "")
        self.assertEqual(user.user_id, "u-1")
        self.assertFalse(user.is_expired())
        user.expires_at = time.time() - 10
        self.assertTrue(user.is_expired())

        refreshed, err2 = refresh_session(cfg, "ref-1", post_fn=fake_post)
        self.assertEqual(err2, "")
        self.assertEqual(refreshed.access_token, "tok-1")
        self.assertTrue(sign_out(cfg, "tok-1", post_fn=fake_post))

    def test_session_storage_crud_unicode_and_rerun_deduplication(self):
        st = SessionStorage()
        c, err = st.create_conversation("Học tiếng Anh mỗi ngày")
        self.assertEqual(err, "")
        ok, _ = st.save_turn(c.id, "turn-1", "Phân biệt tính từ và trạng từ", "Tính từ bổ nghĩa danh từ.", seq_base=0)
        self.assertTrue(ok)
        # Simulate Streamlit rerun saving the exact same client_turn_id -> must NOT duplicate
        st.save_turn(c.id, "turn-1", "Phân biệt tính từ và trạng từ", "Tính từ bổ nghĩa danh từ.", seq_base=0)
        msgs, _ = st.load_messages(c.id)
        self.assertEqual(len(msgs), 2)
        self.assertTrue(st.rename_conversation(c.id, "Ôn tập ngữ pháp")[0])
        self.assertEqual(st.list_conversations()[0][0].title, "Ôn tập ngữ pháp")
        self.assertTrue(st.delete_conversation(c.id)[0])
        self.assertEqual(st.list_conversations()[0], [])

    def test_supabase_storage_uses_user_bearer_token_and_reports_errors(self):
        cfg = AuthConfig("https://demo.supabase.co", "anon-key")
        user = AuthUser("u-123", "a@b.com", access_token="user-jwt-token")
        captured = []

        def fake_req(method, url, headers=None, params=None, json=None, timeout=None):
            captured.append((method, url, headers))
            r = requests.Response()
            r.status_code = 500 if "fail" in str(json) else 201
            r._content = b'[{"id":"conv-1","title":"Test"}]'
            return r

        sb = SupabaseStorage(cfg, user, request_fn=fake_req)
        ok, err = sb.save_turn("conv-1", "t-1", "Hi", "Hello")
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(captured[-1][2]["Authorization"], "Bearer user-jwt-token")
        self.assertEqual(captured[-1][2]["Prefer"], "resolution=ignore-duplicates")

        # Never silently claim saved on DB error
        ok_fail, err_fail = sb.save_turn("conv-1", "t-2", "fail", "fail")
        self.assertFalse(ok_fail)
        self.assertIn("500", err_fail)

    def test_regenerate_uses_atomic_rpc_and_keeps_old_on_failure(self):
        cfg = AuthConfig("https://demo.supabase.co", "sb_publishable_demo")
        user = AuthUser("u-123", "a@b.com", access_token="user-jwt-token")
        called = []

        def fake_rpc_ok(method, url, headers=None, params=None, json=None, timeout=None):
            called.append((method, url))
            r = requests.Response()
            r.status_code = 200
            r._content = b"true"
            return r

        sb = SupabaseStorage(cfg, user, request_fn=fake_rpc_ok)
        ok, err = sb.replace_assistant_message("conv-1", "turn-1", "New regenerated answer", seq_num=1)
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(len(called), 1)
        self.assertIn("/rest/v1/rpc/replace_assistant_message_atomic", called[0][1])

        # T13: If atomic RPC returns 500, no separate DELETE is issued -> old answer stays intact!
        def fake_rpc_fail(method, url, headers=None, params=None, json=None, timeout=None):
            r = requests.Response()
            r.status_code = 500
            r._content = b'{"error":"db error"}'
            return r

        sb_fail = SupabaseStorage(cfg, user, request_fn=fake_rpc_fail)
        ok_f, err_f = sb_fail.replace_assistant_message("conv-1", "turn-1", "New", seq_num=1)
        self.assertFalse(ok_f)
        self.assertIn("500", err_f)

    def test_encrypted_session_store_no_plaintext_ttl_and_revoke(self):
        import tempfile
        from session_store import EncryptedSessionStore
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sessions.db"
            store = EncryptedSessionStore(db_path=db_path)
            u = AuthUser("u-99", "test@example.com", "Test User", "", "jwt-secret-xyz", "refresh-secret-abc", time.time() + 3600)
            sid = store.create_session(u, ttl_seconds=60)
            # Verify raw DB bytes do NOT contain plaintext JWT or refresh token
            raw_db = db_path.read_bytes()
            self.assertNotIn(b"jwt-secret-xyz", raw_db)
            self.assertNotIn(b"refresh-secret-abc", raw_db)

            loaded = store.load_session(sid)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.user_id, "u-99")
            self.assertEqual(loaded.refresh_token, "refresh-secret-abc")

            # Legacy / corrupt ciphertext safely returns None instead of crashing
            from session_store import decrypt_payload
            self.assertIsNone(decrypt_payload("legacy-non-gcm-token", store._key))

            store.revoke_session(sid)
            self.assertIsNone(store.load_session(sid))

    def test_google_oauth_pkce_url_one_time_verifier_and_exchange(self):
        import tempfile
        from auth import build_google_oauth_pkce_url, exchange_pkce_code, generate_pkce_pair
        from session_store import EncryptedSessionStore

        cfg = AuthConfig("https://demo.supabase.co", "sb_publishable_demo", "http://localhost:8517")
        ver, chal = generate_pkce_pair()
        self.assertTrue(len(ver) >= 43)
        self.assertNotEqual(ver, chal)
        url = build_google_oauth_pkce_url(cfg, oauth_state="st-abc", code_challenge=chal)
        self.assertIn("provider=google", url)
        self.assertIn("code_challenge_method=s256", url)
        self.assertIn("oauth_state%3Dst-abc", url)

        with tempfile.TemporaryDirectory() as tmp:
            store = EncryptedSessionStore(db_path=Path(tmp) / "s.db")
            store.store_oauth_verifier("st-abc", ver, ttl_seconds=60)
            # First consume succeeds; second consume (replay attack) returns None!
            self.assertEqual(store.consume_oauth_verifier("st-abc"), ver)
            self.assertIsNone(store.consume_oauth_verifier("st-abc"))

        def fake_pkce_post(endpoint, headers=None, json=None, timeout=None):
            r = requests.Response()
            r.status_code = 200
            r._content = b'{"access_token":"g-tok","refresh_token":"g-ref","expires_in":3600,"user":{"id":"u-g1","email":"g@example.com","user_metadata":{"full_name":"Google User"}}}'
            return r

        u, err = exchange_pkce_code(cfg, "auth-code-123", ver, post_fn=fake_pkce_post)
        self.assertEqual(err, "")
        self.assertEqual(u.user_id, "u-g1")
        self.assertEqual(u.display_name, "Google User")

    def test_migrations_002_and_003_security_invariants_and_hashed_sid_and_tamper(self):
        import tempfile
        from session_store import EncryptedSessionStore, decrypt_payload, encrypt_payload, hash_session_id

        sql2 = (ROOT / "supabase" / "migrations" / "002_v17_session_and_messages.sql").read_text(encoding="utf-8")
        self.assertIn("SECURITY INVOKER", sql2)
        self.assertIn("GRANT UPDATE (content, status, citations_meta)", sql2)
        self.assertIn("role = 'assistant'", sql2)
        self.assertIn("ROW_COUNT", sql2)
        self.assertNotIn("DELETE FROM public.messages", sql2)

        sql3 = (ROOT / "supabase" / "migrations" / "003_v17_server_sessions.sql").read_text(encoding="utf-8")
        self.assertIn("app_private.server_sessions", sql3)
        self.assertIn("session_id_hash TEXT PRIMARY KEY", sql3)
        self.assertIn("toeic_session_store", sql3)
        self.assertIn("NOBYPASSRLS", sql3)
        self.assertIn("REVOKE ALL ON TABLE app_private.server_sessions FROM authenticated", sql3)

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "h.db"
            store = EncryptedSessionStore(db_path=db)
            u = AuthUser("u-1", "a@b.com", "A", "", "tok", "ref", time.time() + 3600)
            sid = store.create_session(u, ttl_seconds=60)
            raw_db = db.read_bytes()
            # Raw bearer session_id must NEVER appear in DB; its SHA-256 hash MUST!
            self.assertNotIn(sid.encode("utf-8"), raw_db)
            self.assertIn(hash_session_id(sid).encode("utf-8"), raw_db)

            # Expired session returns None
            sid_exp = store.create_session(u, ttl_seconds=-1)
            self.assertIsNone(store.load_session(sid_exp))

            # AES-GCM tamper detection
            ct = encrypt_payload(b"secret-data", store._key)
            tampered = ct[:-2] + ("A" if ct[-2] != "A" else "B") + ct[-1]
            self.assertIsNone(decrypt_payload(tampered, store._key))

    def test_signup_and_password_reset_helpers(self):
        from auth import send_password_reset, sign_up_with_password
        cfg = AuthConfig("https://demo.supabase.co", "sb_publishable_demo")

        def fake_post(url, headers=None, json=None, timeout=None):
            r = requests.Response()
            r.status_code = 200
            r._content = b'{"id":"u-new"}'
            return r

        u, msg = sign_up_with_password(cfg, "new@example.com", "strongpw", post_fn=fake_post)
        self.assertIsNone(u)
        self.assertIn("xác nhận email", msg)
        ok_fp, msg_fp = send_password_reset(cfg, "new@example.com", post_fn=fake_post)
        self.assertTrue(ok_fp)
        self.assertIn("đặt lại mật khẩu", msg_fp)

    def test_sql_migration_enables_rls_on_all_user_tables(self):
        sql = (ROOT / "supabase" / "migrations" / "001_v17_auth_and_history.sql").read_text(encoding="utf-8")
        for tbl in ("profiles", "conversations", "messages", "user_preferences"):
            self.assertIn(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;", sql)
        self.assertIn("auth.uid() = user_id", sql)
        self.assertIn("uq_messages_conv_turn_role", sql)


if __name__ == "__main__":
    unittest.main()
