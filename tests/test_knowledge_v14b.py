"""Regression tests for V1.4 Phase B Comprehensive Grammar Expansion (0 network)."""
import json
import unittest
from pathlib import Path

import retriever
from evaluation.validate_knowledge import validate_all

ROOT = Path(__file__).resolve().parent.parent


class TestKnowledgeV14B(unittest.TestCase):
    def test_38_documents_and_structural_validation(self):
        res = validate_all()
        self.assertTrue(res["structural_pass"], msg=f"Errors: {res['errors']}")
        self.assertGreaterEqual(res["total_data_files"], 38)
        self.assertEqual(res["manifest_entries"], 18)

    def test_100_grammar_exercises_schema_and_isolation(self):
        path = ROOT / "evaluation" / "practice-v14b-grammar.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["count"], 100)
        ids = set()
        for ex in data["exercises"]:
            self.assertNotIn(ex["exercise_id"], ids)
            ids.add(ex["exercise_id"])
            ans = ex["correct_answer"]
            self.assertIn(ans, {"A", "B", "C", "D"})
            self.assertEqual(ex["options"][ans], ex["correct_option_text"])
            self.assertTrue(ex["explanation"].strip())
            # Hint must not leak the exact answer letter directly
            self.assertNotIn(f"đáp án là {ans}", ex["hint"].lower())
        # Ensure practice file is NOT inside data/
        self.assertFalse((ROOT / "data" / "practice-v14b-grammar.json").exists())

    def test_new_grammar_topics_searchable(self):
        ret = retriever.Retriever(retriever.load_directory(ROOT / "data"))
        cases = [
            ("Lỗi câu cụt sentence fragment là gì?", "26-cau-truc-cau.md"),
            ("Tại sao sau make và let dùng V0 không to?", "33-danh-dong-tu-nguyen-mau.md"),
            ("Đảo ngữ điều kiện Should Were Had?", "36-cau-dieu-kien-so-sanh.md"),
            ("Thức giả định mandative subjunctive và đảo ngữ Not only?", "38-menh-de-gia-dinh-dao-ngu-song-song.md"),
        ]
        for q, expected in cases:
            hits = ret.search(q, top_k=3)
            self.assertIn(expected, [h.chunk.filename for h in hits], msg=f"Missed {expected} for {q}")


if __name__ == "__main__":
    unittest.main()
