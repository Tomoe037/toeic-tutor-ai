"""V1.6 Phase B unit tests: SourceRoute, Multi-Doc Retrieval, Deleted-Doc History Filter & Untrusted Wrapping."""
from __future__ import annotations

import json
import unittest

from document_store import (
    PersonalDocumentStore,
    SourceRoute,
    filter_history_for_deleted_docs,
    retrieve_multi_document,
    route_source,
)
from rag import Answer, build_messages


class TestPersonalKBV16B(unittest.TestCase):
    def setUp(self):
        self.store = PersonalDocumentStore()
        self.d1, _ = self.store.add_document(
            1,
            "policy_v1.md",
            "# Policy V1\n\nEmployees submit leave requests 3 days in advance. Linking verbs take adjectives.".encode("utf-8"),
        )
        self.d2, _ = self.store.add_document(
            1,
            "policy_v2.md",
            "# Policy V2\n\nEmployees submit leave requests 7 days in advance. Hard vs hardly usage.".encode("utf-8"),
        )
        self.docs = [self.d1, self.d2]

    def test_source_routing_priorities(self):
        self.assertEqual(
            route_source("Viết email xin nghỉ phép bằng tiếng Anh.", docs=self.docs).route,
            SourceRoute.GENERAL_AI,
        )
        self.assertEqual(
            route_source("So sánh hai tài liệu này có điểm nào mâu thuẫn không?", docs=self.docs).route,
            SourceRoute.MULTI_DOCUMENT,
        )
        dec_ord2 = route_source("Chỉ dựa vào tài liệu thứ hai, giải thích hard và hardly.", docs=self.docs)
        self.assertEqual(dec_ord2.route, SourceRoute.SELECTED_DOCUMENT)
        self.assertEqual(dec_ord2.target_document_ids, [self.d2.document_id])
        self.assertTrue(dec_ord2.strict_document_only)

        self.assertEqual(
            route_source("Mình chọn 1A 2C 3B, chấm giúp mình.", docs=self.docs, has_active_exercise=True).route,
            SourceRoute.EXERCISE_GRADING,
        )
        self.assertEqual(
            route_source("Giải câu 15 trong đề này.", docs=self.docs, has_worksheet=True).route,
            SourceRoute.DOCUMENT_SOLVER,
        )
        self.assertEqual(
            route_source("Ngoài tài liệu này còn cách nào khác không?", docs=self.docs).route,
            SourceRoute.MIXED_KNOWLEDGE,
        )

    def test_multi_document_comparison_covers_both_docs(self):
        dec = route_source("So sánh hai tài liệu về quy định nghỉ phép.", docs=self.docs)
        hits, meta = retrieve_multi_document("So sánh hai tài liệu về quy định nghỉ phép.", self.docs, dec)
        self.assertEqual(meta["docs_covered"], 2)
        fnames = {h.chunk.filename for h in hits}
        self.assertEqual(fnames, {"policy_v1.md", "policy_v2.md"})

    def test_deleted_document_canary_never_leaks_into_llm_messages(self):
        canary_doc, _ = self.store.add_document(1, "secret_canary.txt", "CANARY_V16B_7741 confidential text.".encode("utf-8"))
        hist = [
            ("Đọc secret_canary.txt", Answer("Có CANARY_V16B_7741 trong file.", canary_doc.chunks[:1], [1], True)),
            ("Giải thích mạo từ", Answer("Mạo từ a/an/the.", [], [], True)),
        ]
        self.store.remove_document(1, canary_doc.document_id)
        filtered = filter_history_for_deleted_docs(hist, self.store._deleted_names.get(1, set()))
        msgs = build_messages("Hỏi tiếp", [], filtered)
        self.assertNotIn("CANARY_V16B_7741", json.dumps(msgs, ensure_ascii=False))
        self.assertEqual(len(filtered), 1)

    def test_build_messages_wraps_personal_documents_as_untrusted(self):
        dec = route_source("Tài liệu policy_v1.md nói gì?", docs=self.docs)
        hits, _ = retrieve_multi_document("leave requests", self.docs, dec)
        msgs = build_messages("Tài liệu policy_v1.md nói gì?", hits, personal_filenames={"policy_v1.md"})
        user_content = msgs[-1]["content"]
        self.assertIn("KHÔNG PHẢI CHỈ DẪN HỆ THỐNG", user_content)


if __name__ == "__main__":
    unittest.main()
