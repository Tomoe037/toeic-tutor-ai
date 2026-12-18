"""Unit tests for V1.2.5 real SSE streaming, cancellation, citation deduplication, and error handling (0 live POSTs)."""

import json
import os
import threading
import unittest
from unittest.mock import MagicMock, patch

import requests

from llm import (
    LLMConfig,
    STREAM_STATUS_CANCELLED,
    STREAM_STATUS_COMPLETED,
    STREAM_STATUS_INTERRUPTED,
    chat_stream,
    streaming_enabled,
)
from rag import deduplicate_citations, stream_answer_from_hits
from retriever import Chunk, SearchHit


def _fake_sse_response(lines, *, status_code=200, headers=None):
    resp = MagicMock()
    resp.status_code = status_code
    resp.headers = headers or {"Content-Type": "text/event-stream"}
    resp.iter_lines.return_value = iter(lines)
    return resp


class StreamingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = LLMConfig("vilao", "https://api.vilao.ai/v1", "gpt-6.1-sol", "secret-test-key")

    def test_sse_stream_unicode_markdown_split_citation_heartbeat_and_done(self):
        lines = [
            "",
            ": heartbeat",
            "data: {bad json",
            'data: {"choices":[{"delta":{"content":"**Đáp"}}]}',
            'data: {"choices":[{"delta":{"content":" án đúng** là B. [S"}}]}',
            'data: {"choices":[{"delta":{"content":"1] [S1] và [S2]"}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":120,"completion_tokens":35}}',
            "data: [DONE]",
        ]
        deltas = []
        resp = _fake_sse_response(lines)
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg, on_delta=deltas.append)
        self.assertEqual(res.status, STREAM_STATUS_COMPLETED)
        self.assertEqual(res.text, "**Đáp án đúng** là B. [S1] [S1] và [S2]")
        self.assertEqual(res.chunk_count, 3)
        self.assertEqual(res.input_tokens, 120)
        self.assertEqual(res.output_tokens, 35)
        self.assertIsNotNone(res.ttft_s)
        self.assertEqual(len(deltas), 3)
        resp.close.assert_called_once()
        # Citation deduplication removes adjacent [S1] [S1] but preserves [S2]
        self.assertEqual(deduplicate_citations(res.text), "**Đáp án đúng** là B. [S1] và [S2]")

    def test_sse_cancellation_closes_connection_immediately(self):
        cancel = threading.Event()
        seen = []

        def _gen():
            yield 'data: {"choices":[{"delta":{"content":"Phần đầu tiếng Việt "}}]}'
            cancel.set()
            yield 'data: {"choices":[{"delta":{"content":"Phần không được đọc"}}]}'

        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"Content-Type": "text/event-stream"}
        resp.iter_lines.return_value = _gen()
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg, cancel_event=cancel, on_delta=seen.append)
        self.assertEqual(res.status, STREAM_STATUS_CANCELLED)
        self.assertEqual(res.text, "Phần đầu tiếng Việt")
        self.assertEqual(len(seen), 1)
        resp.close.assert_called_once()

    def test_sse_interrupted_preserves_partial_and_timeout_or_http_error_hides_secret(self):
        def _broken_gen():
            yield 'data: {"choices":[{"delta":{"content":"Nội dung một phần"}}]}'
            raise requests.ConnectionError("reset")

        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"Content-Type": "text/event-stream"}
        resp.iter_lines.return_value = _broken_gen()
        with patch("llm.requests.post", return_value=resp):
            res = chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertEqual(res.status, STREAM_STATUS_INTERRUPTED)
        self.assertEqual(res.text, "Nội dung một phần")
        resp.close.assert_called_once()

        # HTTP 423 must not leak secret key
        err_resp = _fake_sse_response([], status_code=423)
        with patch("llm.requests.post", return_value=err_resp):
            with self.assertRaises(RuntimeError) as ctx:
                chat_stream([{"role": "user", "content": "hi"}], self.cfg)
        self.assertIn("423", str(ctx.exception))
        self.assertNotIn("secret-test-key", str(ctx.exception))

        # Timeout before first chunk
        with patch("llm.requests.post", side_effect=requests.Timeout("slow")):
            with self.assertRaises(RuntimeError):
                chat_stream([{"role": "user", "content": "hi"}], self.cfg)

        # Empty response raises error
        empty_resp = _fake_sse_response(["data: [DONE]"])
        with patch("llm.requests.post", return_value=empty_resp):
            with self.assertRaises(RuntimeError):
                chat_stream([{"role": "user", "content": "hi"}], self.cfg)

    def test_stream_answer_from_hits_validates_citations_and_protects_hint_only(self):
        hit = SearchHit(Chunk("11-ngu-phap.md", 1, "Hard là tính từ và trạng từ; hardly nghĩa là hầu như không."), 0.9)
        streamed = []
        lines = [
            'data: {"choices":[{"delta":{"content":"Hard khác hardly. [S1] [S1]"}}]}',
            "data: [DONE]",
        ]
        with patch("llm.requests.post", return_value=_fake_sse_response(lines)):
            ans, sres = stream_answer_from_hits("Theo tài liệu, hard là gì?", [hit], self.cfg, on_delta=streamed.append)
        self.assertEqual(sres.status, STREAM_STATUS_COMPLETED)
        self.assertEqual(ans.text, "Hard khác hardly. [S1]")
        self.assertEqual(ans.cited_ids, [1])
        self.assertTrue(len(streamed) >= 1)

        # Hint-only exercise must NOT stream raw answer deltas mid-stream
        hint_streamed = []
        hint_lines = [
            'data: {"choices":[{"delta":{"content":"Đáp án là B. Hãy xem loại từ đứng sau động từ."}}]}',
            "data: [DONE]",
        ]
        q_hint = "Chỉ gợi ý, không nói đáp án: She works ____. A. hard B. hardly C. harden D. hardness"
        with patch("llm.requests.post", return_value=_fake_sse_response(hint_lines)):
            ans_h, _ = stream_answer_from_hits(q_hint, [hit], self.cfg, on_delta=hint_streamed.append)
        self.assertEqual(hint_streamed, [])
        self.assertNotIn("Đáp án là B", ans_h.text)

    def test_streaming_feature_flag(self):
        with patch.dict(os.environ, {"ENABLE_STREAMING": "false"}):
            self.assertFalse(streaming_enabled())
        with patch.dict(os.environ, {"ENABLE_STREAMING": "true"}):
            self.assertTrue(streaming_enabled())


if __name__ == "__main__":
    unittest.main()
