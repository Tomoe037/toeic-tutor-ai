"""Real Streamlit AppTest integration tests for V1.4 D.1 production call path (0 network)."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")

MOCK_3Q_JSON = json.dumps(
    {
        "questions": [
            {
                "number": 1,
                "topic": "Tính từ",
                "question": "The schedule looks very ___.",
                "options": {"A": "tight", "B": "tightly", "C": "tighten", "D": "tightness"},
                "answer": "A",
                "explanation": "Sau linking verb 'looks' dùng tính từ 'tight'.",
            },
            {
                "number": 2,
                "topic": "Trạng từ",
                "question": "The team worked ___ to finish the report.",
                "options": {"A": "efficient", "B": "efficiency", "C": "efficiencies", "D": "efficiently"},
                "answer": "D",
                "explanation": "Bổ nghĩa cho động từ 'worked' cần trạng từ 'efficiently'.",
            },
            {
                "number": 3,
                "topic": "Tính từ phân từ",
                "question": "I am very ___ in this position.",
                "options": {"A": "interesting", "B": "interest", "C": "interested", "D": "interestingly"},
                "answer": "C",
                "explanation": "Chỉ cảm xúc của người dùng tính từ đuôi '-ed' ('interested').",
            },
        ]
    },
    ensure_ascii=False,
)


class TestAppV14D1Integration(unittest.TestCase):
    def test_chat_exercise_create_grade_edit_and_feedback_through_app_py(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20)
        with patch("exercise_session.chat", return_value=MOCK_3Q_JSON) as mock_chat:
            at.run()
            # T1: Create 3 MCQs without revealing answers
            at.chat_input[0].set_value("Cho mình 3 câu trắc nghiệm về tính từ và trạng từ. Đừng đưa đáp án trước.").run()
            mock_chat.assert_called_once()
            conv_id = at.session_state["active_conversation"]
            self.assertIn(conv_id, at.session_state["active_exercises"])
            t1_text = at.session_state["conversations"][conv_id][-1].answer.text
            self.assertIn("**Câu 1", t1_text)
            self.assertIn("**Câu 3", t1_text)
            self.assertNotIn("Đáp án:", t1_text)
            self.assertNotIn("Tham khảo AI", t1_text)

            # T2: Submit 1A 2B 3C -> graded in pure Python (still 1 LLM call total!)
            at.chat_input[0].set_value("Mình chọn 1A 2B 3C. Hãy chấm bài.").run()
            self.assertEqual(mock_chat.call_count, 1)
            t2_text = at.session_state["conversations"][conv_id][-1].answer.text
            self.assertIn("Kết quả chấm tham khảo bằng AI", t2_text)
            self.assertIn("2/3", t2_text)

            # T4: Edit answer 2 -> D and re-grade in pure Python (still 1 LLM call total!)
            at.chat_input[0].set_value("Em đổi đáp án câu 2 thành D. Chấm lại giúp em.").run()
            self.assertEqual(mock_chat.call_count, 1)
            t4_text = at.session_state["conversations"][conv_id][-1].answer.text
            self.assertIn("3/3", t4_text)
            self.assertIn("100.0%", t4_text)


if __name__ == "__main__":
    unittest.main()
