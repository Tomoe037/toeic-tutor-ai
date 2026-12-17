import unittest
from unittest.mock import patch

from evaluation.replay_tutor import read, restore_hits
from rag import Answer, HINTS, NO_ANSWER, answer_from_hits, build_messages, tutor_hits
from retriever import Chunk, Retriever, SearchHit


class ExplanationReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.rule = Chunk("lesson.md", None, "Sau avoid dùng V-ing khi theo sau là động từ.",
                          heading="Mẫu động từ")
        self.noise = Chunk("exercise.txt", None, "Part 5. Part 5. A. Exit B. Enter")
        self.hit = SearchHit(self.rule, .4)

    def test_explanation_does_not_require_a_template(self):
        system, user = build_messages("Em nghĩ A. avoid B. avoids. Giải thích giúp em.", [self.hit])
        self.assertIn("kiểm tra lập luận", system["content"].lower())
        self.assertIn("từng lựa chọn", system["content"])
        self.assertIn("tự đối chiếu", system["content"])
        self.assertIn("Không cần nguồn", system["content"])
        self.assertIn(self.rule.text, user["content"])
        self.assertNotIn(self.rule.text, system["content"])

    def test_short_comparison_keeps_both_dimensions(self):
        system, _ = build_messages("Phân biệt hai cấu trúc ngắn gọn", [])
        self.assertIn("dạng từ đi kèm", system["content"])
        self.assertIn("nghĩa của từng", system["content"])
        self.assertIn("Bỏ ví dụ", system["content"])

    def test_ambiguous_question_allows_multiple_readings(self):
        system, _ = build_messages("Dịch câu I saw her duck.", [])
        self.assertIn("nhiều đáp án", system["content"])

    def test_constrained_reply_has_no_conflicting_lesson(self):
        for question in ("Chỉ gợi ý", "I avoid ___ work. Giải thích một câu."):
            system, user = build_messages(question, [self.hit])
            self.assertNotIn("từng phương án", system["content"])
            self.assertNotIn(self.rule.text, user["content"])

    def test_specific_cue_outranks_part_label_only_in_tutor(self):
        index = Retriever([self.noise, self.rule])
        q = "Part 5. We avoid ___ here. A. Exit B. Enter"
        initial = index.search(q)
        self.assertEqual([h.chunk for h in tutor_hits(q, index, [])], [self.rule])
        self.assertEqual(index.search(q), initial)

    def test_multiple_matching_rules_do_not_force_single_source(self):
        second = Chunk("patterns.md", None, "avoid doing", heading="Verb patterns")
        index = Retriever([self.rule, self.noise, second])
        q = "We avoid ___ here. A. Exit B. Enter"
        self.assertEqual(tutor_hits(q, index, []), index.search(q))

    def test_context_can_change_topic(self):
        q = "Part 5. They avoid ___ here. A. Exit B. Enter"
        prior = Answer("Older answer [S1]", [SearchHit(self.noise, .9)], [1], True)
        history = [("Earlier", prior)]
        hits = tutor_hits(q, Retriever([self.rule, self.noise]), history)
        messages = build_messages(q, hits, history)
        self.assertEqual(messages[-2]["content"], "Older answer")
        self.assertNotIn(self.noise.text, messages[-1]["content"])

    @patch("rag.chat", return_value="B is correct. You should select B.")
    def test_follow_up_hint_does_not_echo_solution(self, model):
        prior = Answer("An exercise", [], [], True)
        result = answer_from_hits("Chỉ gợi ý thôi", [], None, [("Practice", prior)])
        self.assertIn(result.text, HINTS.values())
        self.assertEqual(result.cited_ids, [])
        model.assert_called_once()

    @patch("rag.chat")
    def test_missing_content_cannot_be_replaced_by_a_grammar_rule(self, model):
        result = answer_from_hits("Theo đoạn văn trên ai được mời?", [self.hit], None)
        self.assertEqual(result.text, NO_ANSWER)
        self.assertFalse(result.cited_ids)
        model.assert_not_called()

    def test_replay_keeps_original_source_order_and_removes_bad_quote(self):
        row = next(r for r in read("tutor-v12-results.json")["audit"] if r["id"] == 13)
        name, score, prefix = row["hits"][0]
        hits = restore_hits(row, [self.noise, Chunk(name, None, prefix)])
        self.assertEqual(hits[0].score, score)
        with patch("rag.chat", return_value=row["raw"]) as model:
            result = answer_from_hits(row["q"], hits, None)
        self.assertIn("Traffic is heavy", result.text)
        self.assertNotIn("[S1", result.text)
        self.assertFalse(result.cited_ids)
        model.assert_called_once()

    def test_replay_refuses_ambiguous_prefix(self):
        row = {"id": 0, "hits": [["lesson.md", .4, "Sau"]]}
        with self.assertRaises(ValueError):
            restore_hits(row, [self.rule, self.rule])
