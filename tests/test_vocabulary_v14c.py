"""Regression tests for V1.4 Phase C Structured TOEIC Vocabulary (0 network)."""
import json
import unittest
from pathlib import Path

import retriever
from evaluation.generate_vocab_markdown import generate_all
from evaluation.validate_vocabulary import validate_vocabulary

ROOT = Path(__file__).resolve().parent.parent


class TestVocabularyV14C(unittest.TestCase):
    def test_vocabulary_validation_and_deduplication(self):
        res = validate_vocabulary()
        self.assertTrue(res["structural_pass"], msg=f"Errors: {res['errors']}")
        self.assertEqual(res["topics"], 20)
        self.assertEqual(res["unique_lexemes"], 70)
        self.assertGreaterEqual(res["total_senses"], 74)
        self.assertEqual(res["collocations"], 30)

        # Verify distinct senses & POS preserved (e.g., charge verb vs noun, apply 2 senses)
        lex = json.loads((ROOT / "knowledge" / "vocabulary" / "lexemes.json").read_text(encoding="utf-8"))["lexemes"]
        charge_pos = {x["pos"] for x in lex if x["lemma"] == "charge"}
        self.assertEqual(charge_pos, {"verb", "noun"})
        apply_entry = next(x for x in lex if x["lemma"] == "apply" and x["pos"] == "verb")
        self.assertGreaterEqual(len(apply_entry["senses"]), 2)

        # Verify collocations for 'apply' and 'make' are preserved (not deduplicated away)
        cols = json.loads((ROOT / "knowledge" / "vocabulary" / "collocations.json").read_text(encoding="utf-8"))["collocations"]
        exprs = {c["expression"] for c in cols}
        self.assertTrue({"apply for a job", "apply for a refund", "apply to a company"}.issubset(exprs))
        self.assertTrue({"make a reservation", "make a decision", "make an appointment", "make a payment"}.issubset(exprs))

    def test_markdown_generation_is_idempotent(self):
        targets = [
            "39-tu-vung-tuyen-dung-van-phong-hop.md",
            "40-tu-vung-kinh-doanh-tai-chinh-hop-dong.md",
            "41-tu-vung-van-chuyen-du-lich-cong-nghe.md",
            "42-ho-tu-word-families-toeic.md",
            "43-collocations-toeic.md",
            "44-tu-de-nham-toeic-nang-cao.md",
            "45-paraphrase-toeic-part7.md",
        ]
        before = {f: (ROOT / "data" / f).read_text(encoding="utf-8") for f in targets}
        generate_all()
        after = {f: (ROOT / "data" / f).read_text(encoding="utf-8") for f in targets}
        self.assertEqual(before, after)

    def test_100_vocab_exercises_isolated_and_valid(self):
        path = ROOT / "evaluation" / "practice-v14c-vocabulary.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["count"], 100)
        for ex in data["exercises"]:
            ans = ex["correct_answer"]
            self.assertEqual(ex["options"][ans], ex["correct_option_text"])
        self.assertFalse((ROOT / "data" / "practice-v14c-vocabulary.json").exists())

    def test_vocab_retrieval_and_legacy_grammar_intact(self):
        ret = retriever.Retriever(retriever.load_directory(ROOT / "data"))
        self.assertIn("44-tu-de-nham-toeic-nang-cao.md", [h.chunk.filename for h in ret.search("Personnel và personal khác nhau thế nào?", top_k=3)])
        self.assertIn("45-paraphrase-toeic-part7.md", [h.chunk.filename for h in ret.search("Complimentary paraphrase thành free of charge?", top_k=3)])
        self.assertIn("43-collocations-toeic.md", [h.chunk.filename for h in ret.search("Meet a deadline có phải gặp ai đó không?", top_k=3)])


if __name__ == "__main__":
    unittest.main()
