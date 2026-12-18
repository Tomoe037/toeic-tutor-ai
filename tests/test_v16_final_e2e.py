"""V1.6 Final end-to-end regression tests: doc-grounded exercise generation & mistake-targeted practice."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from exercise_session import (
    GeneratedExerciseItem,
    create_exercise_set,
    generate_chat_exercise_set,
    is_create_exercise_request,
)
from llm import LLMConfig


class TestV16FinalE2E(unittest.TestCase):
    def test_create_exercise_intent_matches_doc_and_mistake_prompts(self):
        self.assertEqual(
            is_create_exercise_request("Dựa vào chương 2 của tài liệu mình vừa gửi, tạo 5 câu trắc nghiệm từ dễ đến khó. Không đưa đáp án trước."),
            5,
        )
        self.assertEqual(
            is_create_exercise_request("Tạo thêm 3 câu tập trung vào những lỗi mình vừa mắc."),
            3,
        )

    def test_wrong_topics_and_stems_and_doc_grounded_prompt(self):
        items = [
            GeneratedExerciseItem(1, "She looked ______ today.", {"A": "happy", "B": "happily", "C": "happiness", "D": "happen"}, topic="Linking verbs"),
            GeneratedExerciseItem(2, "He worked ______.", {"A": "hardly", "B": "hard", "C": "hardness", "D": "harden"}, topic="Hard vs hardly"),
        ]
        ex = create_exercise_set("conv-1", items, {1: "A", 2: "B"})
        ex.submit_answers("1B 2B")
        w_topics, stems = ex.wrong_topics_and_stems()
        self.assertEqual(w_topics, ["Linking verbs"])
        self.assertEqual(len(stems), 2)

        captured_msgs = []
        mock_json = json.dumps({
            "title": "3 câu ôn tập Linking verbs",
            "questions": [
                {"id": i, "difficulty": "Dễ", "topic": "Linking verbs", "question": f"New Q{i} ____.", "options": {"A": "good", "B": "well", "C": "badly", "D": "quickly"}, "correct_answer": "A", "explanation": "ok"}
                for i in range(1, 4)
            ],
        })

        def fake_chat(msgs, cfg, **kwargs):
            captured_msgs.extend(msgs)
            return mock_json

        with patch("exercise_session.chat", side_effect=fake_chat):
            new_ex = generate_chat_exercise_set(
                "Tạo thêm 3 câu tập trung vào những lỗi mình vừa mắc.",
                "conv-1",
                LLMConfig("vilao", "http://mock", "gpt-6.1-sol", "mock"),
                source_context="[chapter2.md] Linking verbs take adjectives.",
                wrong_topics=w_topics,
                avoid_stems=stems,
            )
        self.assertIsNotNone(new_ex)
        self.assertEqual(len(new_ex.items), 3)
        user_prompt = captured_msgs[-1]["content"]
        self.assertIn("Linking verbs", user_prompt)
        self.assertIn("chapter2.md", user_prompt)
        self.assertIn("She looked ______ today.", user_prompt)


if __name__ == "__main__":
    unittest.main()
