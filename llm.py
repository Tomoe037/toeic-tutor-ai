"""Call the OpenAI-compatible model using the user's local configuration."""

import json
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

STREAM_STATUS_COMPLETED = "COMPLETED"
STREAM_STATUS_CANCELLED = "CANCELLED"
STREAM_STATUS_INTERRUPTED = "INTERRUPTED"
STREAM_STATUS_ERROR = "ERROR"


@dataclass
class StreamResult:
    text: str
    status: str = STREAM_STATUS_COMPLETED
    finish_reason: str | None = None
    ttft_s: float | None = None
    total_s: float = 0.0
    chunk_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    error: str = ""


def streaming_enabled() -> bool:
    load_dotenv()
    raw = os.getenv("ENABLE_STREAMING", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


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


def _http_error_message(status_code: int) -> str:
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
    default_hint = "Dịch vụ API gặp lỗi máy chủ. Thử lại sau." if 500 <= status_code <= 599 else "Kiểm tra dịch vụ API."
    return f"HTTP {status_code}. {hints.get(status_code, default_hint)}"


def chat_stream(
    messages: list[dict],
    config: LLMConfig,
    *,
    max_tokens: int = 1024,
    cancel_event=None,
    on_delta=None,
) -> StreamResult:
    """Real OpenAI-compatible SSE streaming with 0 automatic retries and explicit cancellation."""
    if config.provider in {"vilao", "openprovider"} and not config.api_key:
        key_name = f"{config.provider.upper()}_API_KEY"
        raise ValueError(f"Chưa có {key_name}. Điền key vào .env rồi chạy lại.")

    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    if config.provider == "openprovider":
        headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

    payload = {
        "model": config.model,
        "messages": messages,
        "max_tokens": max_tokens,
        "stream": True,
    }
    started = time.perf_counter()
    try:
        response = requests.post(
            f"{config.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
            stream=True,
        )
    except requests.Timeout:
        raise RuntimeError(f"Hết thời gian chờ {config.provider} phản hồi. Thử lại sau.") from None
    except requests.RequestException as exc:
        raise RuntimeError(f"Không kết nối được {config.provider}: {type(exc).__name__}") from None

    parts: list[str] = []
    ttft_s: float | None = None
    finish_reason: str | None = None
    chunk_count = 0
    input_tokens = 0
    output_tokens = 0
    status = STREAM_STATUS_COMPLETED
    error_msg = ""

    try:
        if response.status_code != 200:
            raise RuntimeError(_http_error_message(response.status_code))

        # Handle providers that ignore stream=true and return a plain JSON body
        ctype = (response.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype and "text/event-stream" not in ctype:
            if not response.encoding or response.encoding.lower() in {"iso-8859-1", "latin-1", "latin1"}:
                response.encoding = "utf-8"
            body = response.json()
            choice = (body.get("choices") or [{}])[0]
            content = ((choice.get("message") or {}).get("content") or "")
            if content:
                ttft_s = round(time.perf_counter() - started, 3)
                parts.append(content)
                chunk_count = 1
                if on_delta:
                    on_delta(content)
            finish_reason = choice.get("finish_reason")
            usage = body.get("usage") or {}
            input_tokens = int(usage.get("prompt_tokens") or 0)
            output_tokens = int(usage.get("completion_tokens") or 0)
        else:
            # Always decode SSE as UTF-8 explicitly (RFC 8895 / WHATWG SSE spec).
            # requests defaults text/* without charset to ISO-8859-1, which corrupts UTF-8.
            for raw_line in response.iter_lines(decode_unicode=False):
                if cancel_event is not None and cancel_event.is_set():
                    status = STREAM_STATUS_CANCELLED
                    break
                if raw_line is None:
                    continue
                if isinstance(raw_line, bytes):
                    try:
                        decoded_line = raw_line.decode("utf-8")
                    except UnicodeDecodeError:
                        # If a data event has corrupted UTF-8 bytes, do not silently mark COMPLETED
                        if raw_line.lstrip().startswith(b"data:"):
                            status = STREAM_STATUS_INTERRUPTED
                            error_msg = "Dữ liệu luồng UTF-8 bị lỗi hoặc gián đoạn."
                            break
                        continue
                else:
                    decoded_line = str(raw_line)
                line = decoded_line.strip()
                if not line or line.startswith(":"):
                    # Empty line or SSE heartbeat comment
                    continue
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except ValueError:
                    continue
                if not isinstance(event, dict):
                    continue
                usage = event.get("usage")
                if isinstance(usage, dict):
                    input_tokens = int(usage.get("prompt_tokens") or input_tokens)
                    output_tokens = int(usage.get("completion_tokens") or output_tokens)
                choices = event.get("choices") or []
                if not choices or not isinstance(choices[0], dict):
                    continue
                choice = choices[0]
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
                delta = choice.get("delta")
                if not isinstance(delta, dict):
                    continue
                content = delta.get("content")
                if isinstance(content, str) and content != "":
                    if ttft_s is None:
                        ttft_s = round(time.perf_counter() - started, 3)
                    parts.append(content)
                    chunk_count += 1
                    if on_delta:
                        on_delta(content)
    except requests.Timeout:
        status = STREAM_STATUS_INTERRUPTED if parts else STREAM_STATUS_ERROR
        error_msg = f"Hết thời gian chờ {config.provider} phản hồi. Thử lại sau."
        if not parts:
            raise RuntimeError(error_msg) from None
    except requests.RequestException as exc:
        status = STREAM_STATUS_INTERRUPTED if parts else STREAM_STATUS_ERROR
        error_msg = f"Kết nối bị gián đoạn: {type(exc).__name__}"
        if not parts:
            raise RuntimeError(error_msg) from None
    finally:
        response.close()

    total_s = round(time.perf_counter() - started, 3)
    full_text = "".join(parts)
    if status == STREAM_STATUS_COMPLETED:
        if finish_reason in ("length", "content_filter"):
            status = STREAM_STATUS_INTERRUPTED
            error_msg = "Phản hồi chưa hoàn tất."
        elif not full_text.strip():
            raise RuntimeError("Model chưa trả lời bằng văn bản.")

    return StreamResult(
        text=full_text.strip(),
        status=status,
        finish_reason=finish_reason,
        ttft_s=ttft_s,
        total_s=total_s,
        chunk_count=chunk_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        error=error_msg,
    )
