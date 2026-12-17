import unittest
from unittest.mock import patch

from rag import NO_ANSWER, Answer, answer_from_hits, safe_hint, HINTS
from retriever import Chunk, SearchHit


class TutorQualityTests(unittest.TestCase):
    def setUp(self):
        self.question = "They are accustomed to ___ early. A. start B. starting"
        self.hits = [SearchHit(Chunk("rule.md", None, "A preposition takes a noun or gerund."), .3)]

    @patch("rag.chat", return_value="B. starting")
    def test_complete_exercise_without_rag(self, chat):
        for hits in ([], self.hits):
            result = answer_from_hits(self.question, hits, None)
            self.assertEqual(result.text, "B. starting")
            self.assertEqual(result.cited_ids, [])
        self.assertEqual(chat.call_count, 2)

    @patch("rag.chat")
    def test_exercise_checks_quote_and_source(self, chat):
        for label, expected in [("[S1|A preposition takes a noun]", [1]),
                                ("[S2|A preposition takes a noun]", []),
                                ("[S1|this quote is not present]", []), ("[S1]", [])]:
            chat.return_value = "B. starting " + label
            result = answer_from_hits(self.question, self.hits, None)
            self.assertEqual(result.cited_ids, expected)
            self.assertNotIn("|", result.text)

    @patch("rag.chat")
    def test_ambiguous_listening_and_reading(self, chat):
        for q in ("Trong bài nghe này người nói muốn gì?", "Theo đoạn văn trên, ai đi?"):
            result = answer_from_hits(q, self.hits, None)
            self.assertEqual(result.text, NO_ANSWER)
            self.assertFalse(result.cited_ids)
        chat.assert_not_called()

    @patch("rag.chat", return_value="B là danh động từ.")
    def test_followup_no_new_hits(self, chat):
        previous = Answer("B. starting [S1]", self.hits, [1], True)
        answer = answer_from_hits("Vì sao không chọn A?", [], None, [(self.question, previous)])
        self.assertTrue(answer.used_model)
        messages = chat.call_args.args[0]
        self.assertEqual(messages[-2]["content"], "B. starting")

    @patch("rag.chat", return_value="Tới lúc sáu giờ.")
    def test_provided_transcript(self, chat):
        result = answer_from_hits("Transcript: At six. Người nói đề cập giờ nào?", [], None)
        self.assertTrue(result.used_model)


    def test_prose_hint_does_not_pass_through_answer(self):
        self.assertEqual(safe_hint("Phải dùng trạng từ, chọn B."), HINTS["form"])
        self.assertEqual(safe_hint("Hãy xét ý nghĩa của A."), HINTS["meaning"])
