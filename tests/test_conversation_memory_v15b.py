"""V1.5 Phase B regression tests: topic continuity, reference resolution, preferences, exercise feedback & follow-ups."""
from __future__ import annotations

import unittest

from conversation_memory import ConversationMemory, trim_history
from exercise_session import (
    GeneratedExerciseItem,
    create_exercise_set,
    format_grade_markdown,
    try_handle_exercise_chat_turn,
)


class TestConversationMemoryV15B(unittest.TestCase):
    def test_vietnamese_particle_thi_does_not_corrupt_topic(self):
        # Regression for S03, S06, S12 where "Còn X thì sao?" overwrote active_topic to tenses
        m = ConversationMemory("c1")
        m.extract_turn_override_and_update("Mạo từ a/an dùng sao?")
        self.assertEqual(m.active_topic, "Mạo từ (Articles)")
        m.extract_turn_override_and_update("Còn an hour thì sao?")
        self.assertEqual(m.active_topic, "Mạo từ (Articles)")

        m2 = ConversationMemory("c2")
        m2.extract_turn_override_and_update("Giải thích mệnh đề quan hệ.")
        m2.extract_turn_override_and_update("Còn V3 thì sao?")
        self.assertEqual(m2.active_topic, "Mệnh đề quan hệ")

    def test_return_to_initial_topic(self):
        m = ConversationMemory("c3")
        m.extract_turn_override_and_update("Phân biệt hard và hardly.")
        self.assertEqual(m.active_topic, "Tính từ và trạng từ")
        m.extract_turn_override_and_update("Viết giúp mình một email xin nghỉ phép.")
        self.assertEqual(m.active_topic, "Viết & sửa email tiếng Anh")
        m.extract_turn_override_and_update("Quay lại hai từ lúc đầu, cho mình thêm ví dụ.")
        self.assertEqual(m.active_topic, "Tính từ và trạng từ")

    def test_reported_speech_and_negation_preferences(self):
        m = ConversationMemory("c4")
        m.extract_turn_override_and_update("Bạn tôi nói rằng tôi là người mới bắt đầu.")
        self.assertEqual(m.preferences.explanation_level, "")
        m.extract_turn_override_and_update("Trong tài liệu có câu hãy trả lời bằng tiếng Anh.")
        self.assertEqual(m.preferences.preferred_language, "vi")
        m.extract_turn_override_and_update("Đừng hiểu nhầm, mình không phải người mới.")
        self.assertEqual(m.preferences.explanation_level, "intermediate")

    def test_temporary_override_reverts_on_next_turn(self):
        m = ConversationMemory("c5")
        m.extract_turn_override_and_update("Từ giờ trả lời ngắn gọn.")
        self.assertEqual(m.preferences.response_length, "short")
        ov = m.extract_turn_override_and_update("Riêng câu này giải thích thật chi tiết vì sao sau feel là tính từ.")
        self.assertEqual(ov.get("response_length"), "detailed")
        self.assertEqual(m.preferences.response_length, "short")
        ov_next = m.extract_turn_override_and_update("Thế còn look thì sao?")
        self.assertEqual(ov_next, {})
        summary = m.build_compact_summary(ov_next)
        self.assertIn("Ngắn gọn", summary)

    def test_document_version_invalidation_and_ambiguous_reference(self):
        m = ConversationMemory("c6")
        m.set_document("doc-1", filename="de.pdf", version="hash-v1")
        m.extract_turn_override_and_update("Giải câu 3 trong tài liệu.")
        self.assertEqual(m.active_question_id, 3)

        # Same filename, new content version -> must invalidate stale question reference
        m.set_document("doc-1", filename="de.pdf", version="hash-v2")
        self.assertIsNone(m.active_question_id)

        # Both document and exercise active -> bare "câu 2" is flagged ambiguous
        m.set_exercise("ex-1")
        self.assertTrue(m.resolve_reference("Giải thích câu 2")["ambiguous"])
        self.assertFalse(m.resolve_reference("Ý mình là câu 2 trong PDF")["ambiguous"])

        m.clear_document()
        self.assertIsNone(m.active_document_id)
        self.assertIsNone(m.active_question_id)

    def test_exercise_set_switching(self):
        m = ConversationMemory("c7")
        m.set_exercise("ex-1")
        m.set_exercise("ex-2")
        self.assertEqual(m.active_exercise_set_id, "ex-2")
        self.assertEqual(m.previous_exercise_set_id, "ex-1")
        ref = m.resolve_reference("Quay lại bộ năm câu ban đầu")
        self.assertEqual(ref["target"], "previous_exercise")
        self.assertEqual(m.switch_to_previous_exercise(), "ex-1")

    def test_non_repetitive_exercise_feedback_and_contextual_buttons(self):
        items = [
            GeneratedExerciseItem(1, "Q1", {"A": "a", "B": "b", "C": "c", "D": "d"}, topic="Tính từ bổ nghĩa cho danh từ"),
            GeneratedExerciseItem(2, "Q2", {"A": "a", "B": "b", "C": "c", "D": "d"}, topic="Trạng từ bổ nghĩa cho động từ"),
            GeneratedExerciseItem(3, "Q3", {"A": "a", "B": "b", "C": "c", "D": "d"}, topic="Tính từ sau động từ nối"),
            GeneratedExerciseItem(4, "Q4", {"A": "a", "B": "b", "C": "c", "D": "d"}, topic="Trạng từ bổ nghĩa cho tính từ"),
            GeneratedExerciseItem(5, "Q5", {"A": "a", "B": "b", "C": "c", "D": "d"}, topic="Phân biệt hard và hardly"),
        ]
        ex = create_exercise_set("conv-1", items, {1: "B", 2: "C", 3: "A", 4: "D", 5: "B"})
        res, _ = ex.submit_answers("1A 2B 3C 4D 5A")
        self.assertEqual(res["correct"], 1)
        self.assertEqual(res["incorrect"], 4)
        md = format_grade_markdown(ex, res, [])
        self.assertIn("Bạn cần chú ý thêm:", md)
        self.assertNotIn("Trong bài này, bạn có 1/1", md)
        buttons = ex.contextual_follow_up_buttons(res)
        self.assertEqual(len(buttons), 3)
        self.assertIn("Ôn lại kiến thức vừa sai", buttons)

        # Partial submission buttons
        ex2 = create_exercise_set("conv-2", items, {1: "B", 2: "C", 3: "A", 4: "D", 5: "B"})
        res_part, _ = ex2.submit_answers("1B 2C")
        btns_part = ex2.contextual_follow_up_buttons(res_part)
        self.assertIn("Tiếp tục làm các câu còn lại", btns_part)

        # Multi-answer correction updates score
        handled = try_handle_exercise_chat_turn("Mình sửa câu 1 thành B và câu 2 thành C. Chấm lại giúp mình.", ex)
        self.assertIsNotNone(handled)
        _, res_after = handled
        self.assertEqual(res_after["correct"], 3)

    def test_trim_history_excludes_cancelled_and_caps_budget(self):
        hist = [
            ("Q1", "A1"),
            ("Q2", "A2 *Đã dừng tạo câu trả lời.*"),
            ("Q3", "A3 *Kết nối bị gián đoạn trước khi hoàn tất.*"),
            ("Q4", "A4"),
        ]
        kept = trim_history(hist, max_turns=5, max_chars=4000)
        self.assertEqual([q for q, _ in kept], ["Q1", "Q4"])

    def test_retriever_read_document_crlf_lf_parity(self):
        from retriever import read_document
        sample = "Tiêu đề đoạn\n\nNội dung đoạn văn tiếng Việt có đủ độ dài để kiểm tra tách đoạn chuẩn xác.\n\nĐoạn hai\nNội dung tiếp theo của tài liệu mẫu dùng để kiểm chứng CRLF và LF."
        lf_chunks = read_document("sample.txt", sample.encode("utf-8"))
        crlf_chunks = read_document("sample.txt", sample.replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(lf_chunks, crlf_chunks)


if __name__ == "__main__":
    unittest.main()
