"""Call the OpenAI-compatible model using the user's local configuration."""

import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from dotenv import load_dotenv


REQUEST_TIMEOUT = (10, 45)  # Connect and read timeouts, in seconds.
RETRYABLE_STATUS_CODES = {502, 503, 504}
MAX_RETRIES = 2
MAX_RETRY_DELAY = 60


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str = field(repr=False)


def get_config() -> LLMConfig:
    load_dotenv()
    provider = os.getenv("LLM_PROVIDER", "vilao").lower().strip()
    if provider == "vilao":
        return LLMConfig(
            provider,
            os.getenv("VILAO_BASE_URL", "https://api.vilao.ai/v1").strip().rstrip("/"),
            os.getenv("VILAO_MODEL", "gpt-4o-mini").strip(),
            os.getenv("VILAO_API_KEY", "").strip(),
        )
    if provider == "ollama":
        return LLMConfig(
            provider,
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").strip().rstrip("/"),
            os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b").strip(),
            "",
        )
    if provider == "openprovider":
        return LLMConfig(
            provider,
            os.getenv("OPENPROVIDER_BASE_URL", "https://openprovider.tuanpq.com/v1").strip().rstrip("/"),
            os.getenv("OPENPROVIDER_MODEL", "gemini-4-hydrogen-medium").strip(),
            os.getenv("OPENPROVIDER_API_KEY", "").strip(),
        )
    raise ValueError("LLM_PROVIDER cần là vilao, openprovider hoặc ollama.")


def _retry_delay(response: requests.Response, fallback: int) -> float:
    retry_after = response.headers.get("Retry-After", "").strip()
    if retry_after:
        try:
            return max(0, int(retry_after))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(0, (retry_at - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                pass

    # Cloudflare can include a retry delay in its JSON error body.
    try:
        details = response.json()
    except ValueError:
        return fallback
    if isinstance(details, dict) and details.get("cloudflare_error") is True:
        delay = details.get("retry_after")
        if type(delay) is int and delay >= 0:
            return delay
    return fallback


def chat(messages: list[dict], config: LLMConfig, *, max_tokens: int = 1024) -> str:
    if config.provider in {"vilao", "openprovider"} and not config.api_key:
        key_name = f"{config.provider.upper()}_API_KEY"
        raise ValueError(f"Chưa có {key_name}. Điền key vào .env rồi chạy lại.")

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"

    # OpenProvider's public gateway documents a browser-style User-Agent.
    if config.provider == "openprovider":
        headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

    payload = {
        "model": config.model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": False,
    }
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = requests.post(
                f"{config.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            )
        except requests.Timeout:
            raise RuntimeError(f"Hết thời gian chờ {config.provider} phản hồi. Thử lại sau.") from None
        except requests.RequestException as exc:
            raise RuntimeError(f"Không kết nối được {config.provider}: {type(exc).__name__}") from None

        if response.status_code not in RETRYABLE_STATUS_CODES or attempt == MAX_RETRIES:
            break

        # A gateway timeout can follow a paid generation. Only retry Vilao
        # when the server explicitly indicates temporary unavailability.
        if config.provider == "vilao":
            if response.status_code != 503 or not response.headers.get("Retry-After"):
                break
            reason = str(response.text).casefold()
            if any(term in reason for term in ("billing", "balance", "credit", "payment",
                                               "auth", "api key", "api_key", "quota", "forbidden",
                                               "choices", "usage", "unauthorized", "insufficient")):
                break
            delay = _retry_delay(response, fallback=MAX_RETRY_DELAY + 1)
        else:
            delay = _retry_delay(response, fallback=2 ** attempt)
        if delay > MAX_RETRY_DELAY:
            raise RuntimeError(f"HTTP {response.status_code}. Gateway yêu cầu chờ lâu hơn giới hạn của ứng dụng. Thử lại sau.")
        time.sleep(delay)

    if response.status_code != 200:
        hints = {
            400: "Yêu cầu không hợp lệ.",
            423: "Dịch vụ đang bị khóa.",
            401: "Xác thực API thất bại. Kiểm tra API key của nhà cung cấp.",
            402: "Kiểm tra số dư hoặc trạng thái thanh toán của tài khoản API.",
            403: "Tài khoản API không có quyền truy cập. Kiểm tra quyền sử dụng model.",
            404: "Kiểm tra ID model và base URL.",
            429: "Hết hạn mức hoặc giới hạn tốc độ. Thử lại sau.",
            502: "Gateway gặp lỗi upstream. Thử lại sau.",
            503: "Gateway tạm thời không sẵn sàng.",
            504: "Gateway quá thời gian chờ.",
        }
        default_hint = "Kiểm tra dịch vụ API."
        if 500 <= response.status_code <= 599:
            default_hint = "Dịch vụ API gặp lỗi máy chủ. Thử lại sau."
        raise RuntimeError(f"HTTP {response.status_code}. {hints.get(response.status_code, default_hint)}")

    try:
        choice = response.json()["choices"][0]
        if not isinstance(choice, dict) or choice.get("finish_reason") in ("length", "content_filter"):
            raise RuntimeError("Phản hồi chưa hoàn tất.")
        answer = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError("API trả về dữ liệu ngoài định dạng Chat Completions.") from None
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError("Model chưa trả lời bằng văn bản.")
    return answer.strip()
