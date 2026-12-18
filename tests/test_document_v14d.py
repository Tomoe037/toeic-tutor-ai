"""Comprehensive offline regression tests for V1.4 Phase D (0 network)."""
import unittest

from exercise_session import GeneratedExerciseItem, create_exercise_set
from grading import (
    GRADING_MODE_AI_REFERENCE,
    GRADING_MODE_OFFICIAL,
    GRADING_MODE_USER_KEY,
    grade_with_provenance,
    normalize_for_match,
    parse_natural_answers,
    quote_matches_source,
)


class TestDocumentIntelligenceV14D(unittest.TestCase):
    def test_three_grading_modes_and_provenance_isolation(self):
        user = {1: "A", 2: "B", 3: "C"}
        key = {1: "A", 2: "D", 3: "C", 4: "A"}

        r_off = grade_with_provenance(user, key, mode=GRADING_MODE_OFFICIAL, unconfirmed_questions={5})
        self.assertTrue(r_off["is_official"])
        self.assertIn("chính thức", r_off["provenance_label"].lower())
        self.assertEqual(r_off["correct"], 2)
        self.assertEqual(r_off["incorrect"], 1)
        self.assertEqual(r_off["blank"], 1)
        self.assertEqual(r_off["excluded_unconfirmed"], 1)
        self.assertEqual(r_off["gradable_total"], 4)

        r_usr = grade_with_provenance(user, key, mode=GRADING_MODE_USER_KEY)
        self.assertFalse(r_usr["is_official"])
        self.assertIn("bạn cung cấp", r_usr["provenance_label"].lower())

        r_ai = grade_with_provenance(user, key, mode=GRADING_MODE_AI_REFERENCE)
        self.assertFalse(r_ai["is_official"])
        self.assertIn("tham khảo bằng ai", r_ai["provenance_label"].lower())
        self.assertEqual(r_ai["details"][0]["status"], "Khớp đáp án AI đề xuất")

    def test_natural_answer_parsing_and_edits(self):
        ans, w = parse_natural_answers("1A 2.B 3-C, Câu 4 là D\n5: a", valid_questions={1, 2, 3, 4, 5})
        self.assertEqual(ans, {1: "A", 2: "B", 3: "C", 4: "D", 5: "A"})
        self.assertEqual(w, [])

        # Edit single answer without losing others
        ans2, w2 = parse_natural_answers("Sửa câu 2 từ B thành D", existing=ans, valid_questions={1, 2, 3, 4, 5})
        self.assertEqual(ans2[2], "D")
        self.assertEqual(ans2[1], "A")
        self.assertEqual(w2, [])

        # Out-of-range and conflicting answers produce warnings, never corrupt valid entries
        ans3, w3 = parse_natural_answers("1A 1B 99C", existing={2: "D"}, valid_questions={1, 2, 3})
        self.assertEqual(ans3[1], "A")
        self.assertEqual(ans3[2], "D")
        self.assertEqual(len(w3), 2)

    def test_negative_validation_preserves_meaning_and_numbers(self):
        pairs = [
            ("15% discount", "50% discount"),
            ("submit before Friday", "submit by Friday"),
            ("you can apply", "you cannot apply"),
            ("sales will increase", "sales will decrease"),
            ("in 2025", "in 2026"),
            ("call 0123888888", "call 012388888"),
            ("Monday morning", "Tuesday morning"),
        ]
        for a, b in pairs:
            self.assertNotEqual(normalize_for_match(a), normalize_for_match(b))
            self.assertFalse(quote_matches_source(a, b))

    def test_ai_generated_exercise_hides_answers_and_gives_cautious_feedback(self):
        items = [
            GeneratedExerciseItem(1, "The client ___ we spoke to replied.", {"A": "whom", "B": "which", "C": "where", "D": "whose"}, topic="Mệnh đề quan hệ"),
            GeneratedExerciseItem(2, "She earned ___ MBA.", {"A": "a", "B": "an", "C": "the", "D": "no article"}, topic="Mạo từ"),
            GeneratedExerciseItem(3, "We must ___ the deadline.", {"A": "meet", "B": "see", "C": "look", "D": "drop"}, topic="Collocation"),
        ]
        ex_set = create_exercise_set("conv-1", items, {1: "A", 2: "B", 3: "A"})
        vis = ex_set.visible_markdown()
        self.assertNotIn("Đáp án:", vis)
        self.assertNotIn("_hidden_answer_reference", repr(ex_set))

        # Submit partial & wrong answers, then edit and re-grade
        res1, _ = ex_set.submit_answers("1A 2A 3A")
        self.assertFalse(res1["is_official"])
        self.assertEqual(res1["correct"], 2)
        self.assertEqual(res1["incorrect"], 1)
        fb = ex_set.summarize_learning_feedback(res1)
        self.assertIn("Bạn cần chú ý thêm", fb)
        self.assertIn("Mạo từ", fb)
        self.assertIn("Mạo từ", fb)

        res2, _ = ex_set.submit_answers("Sửa câu 2 thành B")
        self.assertEqual(res2["correct"], 3)
        self.assertEqual(res2["incorrect"], 0)


if __name__ == "__main__":
    unittest.main()
