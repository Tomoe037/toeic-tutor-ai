"""V1.6B.1 regression tests: bilingual query expansion, adaptive context, provenance invalidation & citation grounding."""
from __future__ import annotations

import json
import unittest

from document_store import (
    PersonalDocumentStore,
    expand_bilingual_query,
    filter_history_by_provenance,
    retrieve_adaptive_multi_document,
    route_source,
    validate_citation_grounding,
)
from rag import Answer, build_messages


class TestCrossLanguageV16B1(unittest.TestCase):
    def test_bilingual_expansion_preserves_numbers_and_adds_en_terms(self):
        expanded, added = expand_bilingual_query("Quy định nghỉ phép năm 2025 yêu cầu trước 15% hay 3 ngày?")
        self.assertIn("2025", expanded)
        self.assertIn("15%", expanded)
        self.assertTrue(any(t in added for t in ("leave", "policy", "rule")))

    def test_adaptive_multi_doc_separates_lexical_and_short_doc_coverage(self):
        store = PersonalDocumentStore()
        d1, _ = store.add_document(1, "hr.md", "# HR\n\nEmployees submit leave request 3 days in advance.".encode("utf-8"))
        d2, _ = store.add_document(1, "ops.md", "# Ops\n\nSubmit report before Monday deadline.".encode("utf-8"))
        dec = route_source("Trong các tài liệu đã tải, quy định nghỉ phép và hạn chót báo cáo nói gì?", docs=[d1, d2])
        hits, meta = retrieve_adaptive_multi_document(
            "Trong các tài liệu đã tải, quy định nghỉ phép và hạn chót báo cáo nói gì?",
            [d1, d2],
            dec,
            use_bilingual=True,
            use_adaptive_short=True,
        )
        self.assertEqual(meta["docs_covered"], 2)
        self.assertTrue(len(hits) >= 2)

    def test_strict_citation_grounding_rejects_all_8_mutation_pairs(self):
        pairs = [
            ("Submit 20 days in advance", "Submit 12 days in advance"),
            ("Discount is 50%", "Discount is 15%"),
            ("Submit after deadline", "Submit before deadline"),
            ("Employees cannot attend", "Employees can attend"),
            ("Sales will decrease", "Sales will increase"),
            ("Valid in 2026", "Valid in 2025"),
            ("Meeting on Tuesday", "Meeting on Monday"),
            ("Call 012388888", "Call 0123888888"),
        ]
        for claim, src in pairs:
            ok, reason = validate_citation_grounding(claim, src)
            self.assertFalse(ok, f"Should reject mutated citation: {claim} vs {src}")
            self.assertNotEqual(reason, "ok")

        # Valid grounded claim passes
        ok_good, _ = validate_citation_grounding("Submit 12 days before deadline in 2025", "Employees must submit 12 days before deadline in 2025.")
        self.assertTrue(ok_good)

    def test_filenameless_provenance_invalidation_blocks_canary_leak(self):
        ans = Answer("Mã xác nhận là ABC123_NO_FILENAME.", [], [], True)
        ans.source_doc_ids = {"doc-secret-01"}
        hist = [
            ("Thông tin trong này là gì?", ans),
            ("Phân biệt a và an.", Answer("Dùng an trước nguyên âm.", [], [], True)),
        ]
        filtered = filter_history_by_provenance(hist, deleted_doc_ids={"doc-secret-01"})
        msgs = build_messages("Hỏi tiếp", [], filtered)
        self.assertNotIn("ABC123_NO_FILENAME", json.dumps(msgs, ensure_ascii=False))
        self.assertEqual(len(filtered), 1)


if __name__ == "__main__":
    unittest.main()
