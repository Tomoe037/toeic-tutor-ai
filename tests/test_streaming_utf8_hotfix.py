"""Raw HTTP bytes UTF-8 SSE & Streaming Citation Regression Tests (V1.2.5.1 Hotfix).

Tests real requests.Response objects backed by raw UTF-8 bytes (including Content-Type:
text/event-stream WITHOUT charset, where requests defaults response.encoding to ISO-8859-1).
"""
import io
import json
import unittest
from unittest.mock import patch

import requests

from llm import LLMConfig, STREAM_STATUS_COMPLETED, STREAM_STATUS_INTERRUPTED, chat_stream
from rag import sanitize_streaming_display, stream_answer_from_hits
from retriever import Chunk, SearchHit


def _make_raw_sse_response(
    byte_chunks: list[bytes],
    content_type: str = "text/event-stream",
    status_code: int = 200,
) -> requests.Response:
    """Build a real requests.Response streaming raw bytes with exact HTTP headers."""
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers["Content-Type"] = content_type
    # Replicate requests' real header-based encoding inference (ISO-8859-1 for text/* without charset!)
    resp.encoding = requests.utils.get_encoding_from_headers(resp.headers)

    class _ChunkedRaw(io.RawIOBase):
        def __init__(self, chunks):
            self._it = iter(chunks)
            self._buf = b""

        def readable(self):
            return True

        def read(self, size=-1):
            while not self._buf:
                try:
                    self._buf = next(self._it)
                except StopIteration:
                    return b""
            if size is None or size < 0:
                out, self._buf = self._buf, b""
                return out
            out, self._buf = self._buf[:size], self._buf[size:]
            return out

        def readinto(self, b):
            data = self.read(len(b))
            n = len(data)
            b[:n] = data
            return n

    resp.raw = _ChunkedRaw(byte_chunks)
    return resp


def _sse_event_bytes(content: str, *, ensure_ascii: bool = False, crlf: bool = False) -> bytes:
    payload = {"choices": [{"delta": {"content": content}, "finish_reason": None}]}
    sep = "\r\n" if crlf else "\n"
    return f"data: {json.dumps(payload, ensure_ascii=ensure_ascii)}{sep}{sep}".encode("utf-8")


TEST_STRINGS = [
    "Em cần phân biệt hai cách dùng của to.",
    "Động từ nguyên mẫu và danh động từ.",
    "Tôi mong được gặp bạn.",
    "Giới từ có thể đi kèm danh từ hoặc V-ing.",
    "Đáp án đúng là B. arriving.",
    "Đây là câu hỏi tiếng Việt có đầy đủ dấu.",
    "Tiếng Anh – Tiếng Việt – 日本語 – 🎓",
    "“Smart quotes” và ‘nháy đơn’ — dấu gạch dài.",
    "## Tiêu đề tiếng Việt\n| Cột 1 | Cột 2 |\n| --- | --- |\n| Đúng | Đầy đủ dấu |",
]


class TestStreamingUTF8Hotfix(unittest.TestCase):
    def setUp(self):
        self.cfg = LLMConfig(provider="vilao", base_url="http://mock.local", model="gpt-6.1-sol", api_key="test-key")

    def test_requests_default_encoding_reproduces_root_cause(self):
        """Verify that requests indeed defaults text/event-stream without charset to ISO-8859-1."""
        resp = _make_raw_sse_response([_sse_event_bytes("Tiếng Việt")], content_type="text/event-stream")
        self.assertEqual(resp.encoding, "ISO-8859-1")

    def test_utf8_without_charset_all_test_strings(self):
        """Content-Type: text/event-stream (no charset) must decode all Vietnamese/Unicode cleanly."""
        chunks = [_sse_event_bytes(s + "\n", ensure_ascii=False) for s in TEST_STRINGS]
        chunks.append(b"data: [DONE]\n\n")
        resp = _make_raw_sse_response(chunks, content_type="text/event-stream")
        partials = []
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg, on_delta=partials.append)
        self.assertEqual(res.status, STREAM_STATUS_COMPLETED)
        expected = "\n".join(TEST_STRINGS)
        self.assertEqual(res.text, expected)
        for bad in ("Ã", "áº", "á»", "â€", "\ufffd"):
            self.assertNotIn(bad, res.text)

    def test_utf8_with_charset_and_json_escaped_unicode(self):
        chunks = [
            _sse_event_bytes("Tiếng Việt ", ensure_ascii=True),
            _sse_event_bytes("đầy đủ dấu 🎓", ensure_ascii=False),
            b"data: [DONE]\n\n",
        ]
        resp = _make_raw_sse_response(chunks, content_type="text/event-stream; charset=utf-8")
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertEqual(res.text, "Tiếng Việt đầy đủ dấu 🎓")

    def test_multibyte_utf8_split_across_network_chunks(self):
        """A single 3-byte Vietnamese char ('ệ' = E1 BB 87) split across 3 network chunks must survive."""
        raw = _sse_event_bytes("Tiếng Việt – 日本語 – 🎓") + b"data: [DONE]\n\n"
        # Slice into tiny 2-byte chunks so every multibyte char and SSE line is split mid-character
        tiny_chunks = [raw[i : i + 2] for i in range(0, len(raw), 2)]
        resp = _make_raw_sse_response(tiny_chunks, content_type="text/event-stream")
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertEqual(res.text, "Tiếng Việt – 日本語 – 🎓")

    def test_crlf_heartbeat_empty_chunks_and_multiple_events_per_chunk(self):
        combined = (
            b": keep-alive\r\n\r\n"
            + _sse_event_bytes("", crlf=True)
            + _sse_event_bytes("Em cần ", crlf=True)
            + _sse_event_bytes("phân biệt.", crlf=True)
            + b"data: [DONE]\r\n\r\n"
        )
        resp = _make_raw_sse_response([combined], content_type="text/event-stream")
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertEqual(res.text, "Em cần phân biệt.")

    def test_invalid_utf8_bytes_marks_interrupted_without_corrupting_valid_prefix(self):
        chunks = [
            _sse_event_bytes("Đúng "),
            b"data: \xff\xfe\xfd\n\n",  # invalid UTF-8 data event
            _sse_event_bytes("hoàn toàn."),
            b"data: [DONE]\n\n",
        ]
        resp = _make_raw_sse_response(chunks, content_type="text/event-stream")
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertEqual(res.status, STREAM_STATUS_INTERRUPTED)
        self.assertEqual(res.text, "Đúng")

    def test_streaming_citation_sanitization(self):
        """Internal '[S1|quote]' and incomplete '[S1|...' must never leak during streaming."""
        self.assertEqual(sanitize_streaming_display("To là giới từ. [S"), "To là giới từ. ")
        self.assertEqual(sanitize_streaming_display("To là giới từ. [S1|To là giới"), "To là giới từ. ")
        self.assertEqual(
            sanitize_streaming_display("To là giới từ. [S1|To là giới từ trong cụm này.] Tiếp theo."),
            "To là giới từ.  Tiếp theo.",
        )
        # Preserve normal Markdown links and ordinary brackets
        self.assertEqual(
            sanitize_streaming_display("Xem [tài liệu](https://example.com) và [V-ing]."),
            "Xem [tài liệu](https://example.com) và [V-ing].",
        )
        # Deduplicate adjacent [S1] [S1]
        self.assertEqual(sanitize_streaming_display("Đúng [S1] [S1]."), "Đúng [S1].")

    def test_stream_answer_from_hits_hides_internal_citation_during_stream(self):
        hits = [
            SearchHit(
                Chunk("16-mau-dong-tu.md", None, "Look forward to đi với V-ing vì to là giới từ trong cụm này."),
                0.9,
            )
        ]
        raw_sse = [
            _sse_event_bytes("Trong cụm này, to là giới từ. [S"),
            _sse_event_bytes("1|to là giới từ trong cụm này.]"),
            _sse_event_bytes(" Vì vậy dùng meeting."),
            b"data: [DONE]\n\n",
        ]
        resp = _make_raw_sse_response(raw_sse, content_type="text/event-stream")
        seen_partials = []
        with patch("llm.requests.post", return_value=resp):
            ans, sres = stream_answer_from_hits(
                "Tại sao nói I look forward to meeting you?",
                hits,
                self.cfg,
                on_delta=seen_partials.append,
            )
        self.assertEqual(sres.status, STREAM_STATUS_COMPLETED)
        for p in seen_partials:
            self.assertNotIn("|", p)
            self.assertNotIn("[S1|", p)
        self.assertIn("to là giới từ", ans.text)
        self.assertNotIn("[S1|", ans.text)


if __name__ == "__main__":
    unittest.main()
