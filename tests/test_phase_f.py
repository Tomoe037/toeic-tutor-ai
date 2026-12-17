import os
import unittest
from unittest.mock import patch, Mock

import requests
import llm
import rag


class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.config = llm.LLMConfig("vilao", "https://example.invalid", "test", "fixture")

    @patch("llm.load_dotenv")
    def test_model_switch(self, dotenv):
        for model in ("gpt-6.1-sol", "gpt-4o-mini"):
            with patch.dict(os.environ, {"VILAO_MODEL": model}, clear=True):
                self.assertEqual(llm.get_config().model, model)

    @patch("llm.requests.post")
    def test_unsafe_to_repeat(self, post):
        for code in (400, 401, 402, 403, 423, 429, 500, 502, 503, 504):
            with self.subTest(code=code):
                post.reset_mock()
                post.return_value = Mock(status_code=code, headers={}, text="private")
                with self.assertRaisesRegex(RuntimeError, f"HTTP {code}") as error:
                    llm.chat([], self.config)
                self.assertNotIn("private", str(error.exception))
                post.assert_called_once()

    @patch("llm.requests.post")
    def test_billing_and_partial_generation_override_retry_after(self, post):
        for text in ("billing", "authentication", "usage", "choices"):
            post.reset_mock()
            post.return_value = Mock(status_code=503, headers={"Retry-After": "1"}, text=text)
            with self.assertRaises(RuntimeError):
                llm.chat([], self.config)
            post.assert_called_once()

    @patch("llm.requests.post")
    def test_ambiguous_delivery(self, post):
        for exc in (requests.ConnectionError, requests.ReadTimeout):
            post.reset_mock()
            post.side_effect = exc
            with self.assertRaises(RuntimeError):
                llm.chat([], self.config)
            post.assert_called_once()

    @patch("llm.requests.post")
    def test_invalid_or_partial_answer(self, post):
        for choice in (None, {}, {"message": {"content": ""}},
                       {"message": {"content": "partial"}, "finish_reason": "length"}):
            post.reset_mock()
            post.return_value = Mock(status_code=200, json=lambda: {"choices": [choice]})
            with self.assertRaises(RuntimeError):
                llm.chat([], self.config)
            post.assert_called_once()

    def test_previous_citation_stays_in_previous_turn(self):
        old = rag.Answer("A sharp rise [S1]", [], [1], True)
        msgs = rag.build_messages("Vậy nếu đổi thành rose thì sao?", [], [("Which?", old)])
        self.assertIn("sharp", msgs[2]["content"])
        self.assertNotIn("[S1]", msgs[2]["content"])

    def test_stream_replay_defers_source_labels(self):
        from evaluation.phase_f_preview import preview
        import json
        from pathlib import Path

        path = Path(__file__).resolve().parents[1] / "evaluation/tutor-phase-f-stream.json"
        raw = json.loads(path.read_text(encoding="utf8"))["raw"]
        previews = {preview(raw[:i]) for i in range(len(raw))}
        self.assertGreater(len(previews), 2)
        self.assertTrue(all("S1" not in text for text in previews))
        self.assertIn("[S1]", raw)
        self.assertEqual(preview("Rule [S1|cut off"), "")
        self.assertEqual(preview("**Rule** [S1|the exact source words]\n\nMore"), "**Rule**")
