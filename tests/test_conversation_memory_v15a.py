"""Unit & AppTest integration tests for V1.5 Phase A Conversation Memory (0 network)."""
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from conversation_memory import ConversationMemory, trim_history
from rag import Answer, build_messages

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


class TestConversationMemoryV15A(unittest.TestCase):
    def test_preferences_temporary_override_and_removal(self):
        mem = ConversationMemory("c1")
        mem.extract_turn_override_and_update("Mình là người mất gốc. Từ giờ trả lời ngắn gọn. Luôn dịch nghĩa ví dụ.")
        self.assertEqual(mem.preferences.explanation_level, "beginner")
        self.assertEqual(mem.preferences.response_length, "short")
        self.assertTrue(mem.preferences.include_translation)

        # Temporary override for 1 turn only must NOT mutate persistent preference
        ov = mem.extract_turn_override_and_update("Riêng câu này giải thích chi tiết giúp mình.")
        self.assertEqual(ov.get("response_length"), "detailed")
        self.assertEqual(mem.preferences.response_length, "short")
        summary_temp = mem.build_compact_summary(ov)
        self.assertIn("Chi tiết", summary_temp)

        # Removal clears persistent preference
        mem.extract_turn_override_and_update("Không cần dịch nghĩa nữa.")
        self.assertFalse(mem.preferences.include_translation)

    def test_quoted_text_does_not_mutate_preferences(self):
        mem = ConversationMemory("c2")
        mem.extract_turn_override_and_update("Dịch câu: 'I am a beginner và mất gốc.'")
        self.assertEqual(mem.preferences.explanation_level, "")

    def test_document_invalidation_and_conversation_isolation(self):
        m1 = ConversationMemory("conv-1")
        m1.set_document("exam-1148.pdf")
        m1.extract_turn_override_and_update("Giải câu 15 trong tài liệu.")
        self.assertEqual(m1.active_question_id, 15)
        m1.clear_document()
        self.assertIsNone(m1.active_document_id)
        self.assertIsNone(m1.active_question_id)

        m2 = ConversationMemory("conv-2")
        self.assertEqual(m2.active_topic, "")
        self.assertEqual(m2.preferences.explanation_level, "")

    def test_trim_history_excludes_cancelled_and_enforces_char_budget(self):
        hist = [
            ("Q1", Answer("A1 " * 100, [], [], True)),
            ("Q2", Answer("Partial\n\n*Đã dừng tạo câu trả lời.*", [], [], True)),
            ("Q3", Answer("A3 " * 100, [], [], True)),
            ("Q4", Answer("A4 " * 100, [], [], True)),
        ]
        trimmed = trim_history(hist, max_turns=3, max_chars=700)
        qs = [q for q, _ in trimmed]
        self.assertNotIn("Q2", qs)
        self.assertIn("Q4", qs)

        msgs = build_messages("Câu mới", [], hist, memory_context="Chủ đề đang trao đổi: Mệnh đề quan hệ.")
        self.assertIn("Mệnh đề quan hệ", msgs[0]["content"])

    def test_app_py_persists_conversation_memory_per_conversation(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20)
        with patch("rag.chat", return_value="Giải thích ngắn gọn về mệnh đề quan hệ."):
            at.run()
            at.chat_input[0].set_value("Mình là người mất gốc. Giải thích mệnh đề quan hệ.").run()
            conv_id = at.session_state["active_conversation"]
            self.assertIn("conversation_memories", at.session_state)
            mem = at.session_state["conversation_memories"][conv_id]
            self.assertEqual(mem.preferences.explanation_level, "beginner")
            self.assertEqual(mem.active_topic, "Mệnh đề quan hệ")


if __name__ == "__main__":
    unittest.main()
