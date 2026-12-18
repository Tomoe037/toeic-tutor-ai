"""Regression tests for V1.4 D.2 JSON extraction, leak-proof submission guide & no duplicate POST."""
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from exercise_session import GeneratedExerciseItem, create_exercise_set, extract_json_object

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


class TestExerciseV14D2(unittest.TestCase):
    def test_extract_json_object_handles_fences_prefix_suffix_and_malformed(self):
        self.assertEqual(extract_json_object('{"a": 1}'), {"a": 1})
        self.assertEqual(extract_json_object('```json\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(extract_json_object('Here is your JSON:\n{"a": 3}\nHope this helps!'), {"a": 3})
        self.assertIsNone(extract_json_object("not json at all"))
        self.assertIsNone(extract_json_object('{"a": [1, 2'))

    def test_visible_markdown_has_separate_option_lines_and_leak_proof_guide(self):
        items = [
            GeneratedExerciseItem(1, "The company needs a ___ assistant.", {"A": "reliable", "B": "reliably", "C": "reliability", "D": "rely"}, difficulty="Dễ"),
            GeneratedExerciseItem(2, "Please read ___.", {"A": "careful", "B": "carefully", "C": "care", "D": "careless"}, difficulty="Trung bình"),
        ]
        ex = create_exercise_set("c1", items, {1: "A", 2: "B"}, title="Tính từ và trạng từ")
        md = ex.visible_markdown()
        self.assertIn("- **A.** reliable", md)
        self.assertIn("- **B.** reliably", md)
        self.assertIn("`1?, 2?`", md)
        self.assertNotIn("1A, 2B", md)

    def test_failed_generation_does_not_fire_second_llm_post(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20)
        with patch("exercise_session.chat", return_value="invalid non-json") as mock_chat:
            at.run()
            at.chat_input[0].set_value("Cho mình 5 câu trắc nghiệm về tính từ và trạng từ. Không đưa đáp án trước.").run()
            # Must be called ONCE — never silently fall back to a 2nd LLM POST
            self.assertEqual(mock_chat.call_count, 1)
            conv_id = at.session_state["active_conversation"]
            last_turn = at.session_state["conversations"][conv_id][-1]
            self.assertTrue(last_turn.error)
            self.assertIn("Chưa tạo được bộ câu hỏi", last_turn.error)


if __name__ == "__main__":
    unittest.main()
