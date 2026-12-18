"""Regression tests for V1.4 Phase A Knowledge Base Expansion & Validation (0 network)."""
import unittest
from pathlib import Path

import retriever
from embedding_index import compute_index_fingerprint
from evaluation.validate_knowledge import validate_all

ROOT = Path(__file__).resolve().parent.parent


class TestKnowledgeV14A(unittest.TestCase):
    def test_structural_validation_passes_with_zero_errors(self):
        res = validate_all()
        self.assertTrue(res["structural_pass"], msg=f"Errors: {res['errors']}")
        self.assertEqual(res["errors"], [])
        self.assertGreaterEqual(res["total_data_files"], 25)
        self.assertEqual(res["practice_exercises"], 40)

    def test_new_p0_topics_are_searchable_in_tfidf(self):
        chunks = retriever.load_directory(ROOT / "data")
        ret = retriever.Retriever(chunks)

        cases = [
            ("Tại sao viết a university và an hour?", "21-mao-tu.md"),
            ("Phân biệt a number of và the number of?", "22-tu-chi-so-luong.md"),
            ("Tại sao nói on the third floor?", "23-gioi-tu-noi-chon.md"),
            ("Cụm in accordance with và eligible for?", "24-gioi-tu-va-cum-co-dinh.md"),
            ("Phân biệt put off và call off?", "25-phrasal-verbs-cong-so.md"),
        ]
        for query, expected_file in cases:
            hits = ret.search(query, top_k=3)
            self.assertTrue(hits, msg=f"No hits for {query}")
            self.assertIn(expected_file, [h.chunk.filename for h in hits], msg=f"Missed {expected_file} for {query}")

    def test_corpus_fingerprint_invalidates_on_new_docs(self):
        all_chunks = retriever.load_directory(ROOT / "data")
        old_chunks = [c for c in all_chunks if not c.filename.startswith(("21-", "22-", "23-", "24-", "25-"))]
        fp_old = compute_index_fingerprint(old_chunks, "test-model", 384)
        fp_new = compute_index_fingerprint(all_chunks, "test-model", 384)
        self.assertNotEqual(fp_old, fp_new)


if __name__ == "__main__":
    unittest.main()
