"""Session-local Supabase Authentication helper (V1.7).

Security invariants:
- Uses ONLY the public SUPABASE_ANON_KEY + user-scoped access_token (never service_role).
- Never stores tokens in URLs, logs, transcripts, or global mutable state.
- Supports Google OAuth URL generation and Email/Password via Supabase GoTrue REST API.
- Falls back cleanly to local Guest mode when SUPABASE_URL / SUPABASE_ANON_KEY are unset.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import time
from urllib.parse import urlencode

from dotenv import load_dotenv
import requests


@dataclass(frozen=True)
class AuthConfig:
    supabase_url: str
    anon_key: str = field(repr=False)
    redirect_url: str = "http://localhost:8517"

    @property
    def is_configured(self) -> bool:
        return bool(self.supabase_url and self.anon_key)


@dataclass
class AuthUser:
    user_id: str
    email: str
    display_name: str = ""
    avatar_url: str = ""
    access_token: str = field(default="", repr=False)
    refresh_token: str = field(default="", repr=False)
    expires_at: float = 0.0

    def is_expired(self, skew_seconds: int = 60) -> bool:
        return bool(self.expires_at and time.time() >= self.expires_at - skew_seconds)


def get_auth_config() -> AuthConfig:
    load_dotenv()
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    anon = os.getenv("SUPABASE_ANON_KEY", "").strip()
    redir = os.getenv("SUPABASE_REDIRECT_URL", "http://localhost:8517").strip()
    return AuthConfig(supabase_url=url, anon_key=anon, redirect_url=redir)


def build_google_oauth_url(config: AuthConfig) -> str:
    """Return Supabase GoTrue Google OAuth authorization URL."""
    if not config.is_configured:
        return ""
    qs = urlencode({"provider": "google", "redirect_to": config.redirect_url})
    return f"{config.supabase_url}/auth/v1/authorize?{qs}"


def _parse_user_response(data: dict) -> AuthUser | None:
    user_obj = data.get("user") or {}
    uid = str(user_obj.get("id") or "").strip()
    if not uid:
        return None
    meta = user_obj.get("user_metadata") or {}
    email = str(user_obj.get("email") or "").strip()
    name = str(meta.get("full_name") or meta.get("name") or email.split("@")[0] or "Học viên").strip()
    avatar = str(meta.get("avatar_url") or meta.get("picture") or "").strip()
    expires_in = float(data.get("expires_in") or 3600)
    return AuthUser(
        user_id=uid,
        email=email,
        display_name=name,
        avatar_url=avatar,
        access_token=str(data.get("access_token") or ""),
        refresh_token=str(data.get("refresh_token") or ""),
        expires_at=time.time() + expires_in,
    )


def sign_in_with_password(
    config: AuthConfig,
    email: str,
    password: str,
    *,
    post_fn=requests.post,
) -> tuple[AuthUser | None, str]:
    if not config.is_configured:
        return None, "Supabase chưa được cấu hình."
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/token?grant_type=password",
            headers={"apikey": config.anon_key, "Content-Type": "application/json"},
            json={"email": email.strip(), "password": password},
            timeout=(5, 15),
        )
        if resp.status_code != 200:
            return None, "Email hoặc mật khẩu chưa đúng, hoặc tài khoản chưa xác thực."
        user = _parse_user_response(resp.json())
        return (user, "") if user else (None, "Phản hồi đăng nhập không hợp lệ.")
    except Exception:
        return None, "Không thể kết nối máy chủ xác thực Supabase."


def refresh_session(
    config: AuthConfig,
    refresh_token: str,
    *,
    post_fn=requests.post,
) -> tuple[AuthUser | None, str]:
    if not config.is_configured or not refresh_token:
        return None, "Thiếu refresh token."
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/token?grant_type=refresh_token",
            headers={"apikey": config.anon_key, "Content-Type": "application/json"},
            json={"refresh_token": refresh_token},
            timeout=(5, 15),
        )
        if resp.status_code != 200:
            return None, "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."
        user = _parse_user_response(resp.json())
        return (user, "") if user else (None, "Không thể làm mới phiên đăng nhập.")
    except Exception:
        return None, "Không thể làm mới phiên do lỗi kết nối."


def sign_out(config: AuthConfig, access_token: str, *, post_fn=requests.post) -> bool:
    if not config.is_configured or not access_token:
        return True
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/logout",
            headers={"apikey": config.anon_key, "Authorization": f"Bearer {access_token}"},
            timeout=(5, 10),
        )
        return resp.status_code in (200, 204)
    except Exception:
        return False


def sign_up_with_password(
    config: AuthConfig,
    email: str,
    password: str,
    *,
    post_fn=requests.post,
) -> tuple[AuthUser | None, str]:
    """Register a new account via Supabase Auth. Returns (user_or_none, status_or_error_msg)."""
    if not config.is_configured:
        return None, "Supabase chưa được cấu hình."
    if len(password or "") < 6:
        return None, "Mật khẩu cần tối thiểu 6 ký tự."
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/signup",
            headers={"apikey": config.anon_key, "Content-Type": "application/json"},
            json={"email": email.strip(), "password": password, "email_redirect_to": config.redirect_url},
            timeout=(5, 15),
        )
        if resp.status_code not in (200, 201):
            return None, "Không thể đăng ký. Email có thể đã tồn tại hoặc không hợp lệ."
        data = resp.json() or {}
        if data.get("access_token"):
            user = _parse_user_response(data)
            return (user, "") if user else (None, "Đăng ký thành công, vui lòng đăng nhập.")
        return None, "Đăng ký thành công! Vui lòng kiểm tra hộp thư để xác nhận email trước khi đăng nhập."
    except Exception:
        return None, "Không thể kết nối máy chủ đăng ký Supabase."


def send_password_reset(
    config: AuthConfig,
    email: str,
    *,
    post_fn=requests.post,
) -> tuple[bool, str]:
    """Trigger Supabase password recovery email."""
    if not config.is_configured:
        return False, "Supabase chưa được cấu hình."
    if not (email or "").strip():
        return False, "Vui lòng nhập email để khôi phục mật khẩu."
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/recover",
            headers={"apikey": config.anon_key, "Content-Type": "application/json"},
            json={"email": email.strip(), "redirect_to": config.redirect_url},
            timeout=(5, 15),
        )
        if resp.status_code in (200, 204):
            return True, "Đã gửi liên kết đặt lại mật khẩu. Vui lòng kiểm tra email."
        return False, "Không gửi được yêu cầu đặt lại mật khẩu."
    except Exception:
        return False, "Lỗi kết nối khi gửi yêu cầu quên mật khẩu."


def fetch_user_from_access_token(
    config: AuthConfig,
    access_token: str,
    refresh_token: str = "",
    *,
    get_fn=requests.get,
) -> tuple[AuthUser | None, str]:
    """Validate an access_token (e.g. from OAuth callback) and load user identity."""
    if not config.is_configured or not access_token:
        return None, "Thiếu thông tin xác thực."
    try:
        resp = get_fn(
            f"{config.supabase_url}/auth/v1/user",
            headers={"apikey": config.anon_key, "Authorization": f"Bearer {access_token}"},
            timeout=(5, 10),
        )
        if resp.status_code != 200:
            return None, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."
        u = resp.json() or {}
        uid = str(u.get("id") or "").strip()
        if not uid:
            return None, "Không đọc được danh tính người dùng."
        meta = u.get("user_metadata") or {}
        email = str(u.get("email") or "").strip()
        name = str(meta.get("full_name") or meta.get("name") or email.split("@")[0] or "Học viên").strip()
        avatar = str(meta.get("avatar_url") or meta.get("picture") or "").strip()
        return AuthUser(
            user_id=uid,
            email=email,
            display_name=name,
            avatar_url=avatar,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=time.time() + 3600,
        ), ""
    except Exception:
        return None, "Lỗi kết nối khi xác thực phiên đăng nhập."


def ensure_fresh_user(config: AuthConfig, user: AuthUser | None) -> tuple[AuthUser | None, str]:
    """Refresh access_token automatically if expired; never silently reuse an expired session."""
    if user is None:
        return None, ""
    if not user.is_expired():
        return user, ""
    if not user.refresh_token:
        return None, "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại."
    return refresh_session(config, user.refresh_token)


# --- V1.7 Google OAuth PKCE (S256) & Callback Exchange ---

import base64
import hashlib
import secrets


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_google_oauth_pkce_url(config: AuthConfig, *, oauth_state: str, code_challenge: str) -> str:
    """Return Supabase GoTrue Google OAuth PKCE authorization URL."""
    if not config.is_configured:
        return ""
    sep = "&" if "?" in config.redirect_url else "?"
    redir_with_state = f"{config.redirect_url}{sep}oauth_state={oauth_state}"
    qs = urlencode(
        {
            "provider": "google",
            "redirect_to": redir_with_state,
            "code_challenge": code_challenge,
            "code_challenge_method": "s256",
        }
    )
    return f"{config.supabase_url}/auth/v1/authorize?{qs}"


def exchange_pkce_code(
    config: AuthConfig,
    auth_code: str,
    code_verifier: str,
    *,
    post_fn=requests.post,
) -> tuple[AuthUser | None, str]:
    """Exchange Supabase PKCE authorization code + verifier for a verified AuthUser session."""
    if not config.is_configured:
        return None, "Supabase chưa được cấu hình."
    if not auth_code or not code_verifier:
        return None, "Thiếu mã xác thực Google OAuth hoặc phiên đã hết hạn."
    try:
        resp = post_fn(
            f"{config.supabase_url}/auth/v1/token?grant_type=pkce",
            headers={"apikey": config.anon_key, "Content-Type": "application/json"},
            json={"auth_code": auth_code, "code_verifier": code_verifier},
            timeout=(5, 15),
        )
        if resp.status_code != 200:
            return None, "Đăng nhập Google thất bại hoặc mã xác thực đã hết hạn. Vui lòng thử lại."
        user = _parse_user_response(resp.json())
        return (user, "") if user else (None, "Không đọc được thông tin tài khoản Google.")
    except Exception:
        return None, "Lỗi kết nối khi hoàn tất đăng nhập Google."
