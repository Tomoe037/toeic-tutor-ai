import unittest
from unittest.mock import patch

from rag import HINTS, answer_from_hits


class HintGuardTests(unittest.TestCase):
    @patch("rag.chat", return_value="A. An answer that should remain hidden.")
    def test_unexpected_response_cannot_reveal_answer(self, chat):
        result = answer_from_hits("Chỉ gợi ý cho bài này", [], None)
        self.assertEqual(result.text, HINTS["context"])
        self.assertFalse(result.cited_ids)

    @patch("rag.chat", return_value="structure")
    def test_selected_strategy(self, chat):
        result = answer_from_hits("Gợi ý thôi", [], None)
        self.assertEqual(result.text, HINTS["structure"])
