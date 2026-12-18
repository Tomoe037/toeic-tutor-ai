import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from rag import Answer, answer_from_hits, ask, tutor_hits
from retriever import Retriever, load_directory


ROOT = Path(__file__).resolve().parents[1]


class KnowledgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = load_directory(ROOT / "data")
        cls.index = Retriever(cls.chunks)

    def test_all_documents_and_intact_units(self):
        files = {c.filename for c in self.chunks}
        self.assertGreaterEqual(len(files), 20)
        for name in files:
            if name.endswith(".pdf"):
                continue
            chunks = [c for c in self.chunks if c.filename == name]
            raw = (ROOT / "data" / name).read_text(encoding="utf-8-sig")
            self.assertEqual(" ".join(" ".join(c.text for c in chunks).split()),
                             " ".join(raw.split()), name)
            if int(name[:2]) >= 16:
                self.assertTrue(all(c.heading for c in chunks))
                self.assertEqual(len(chunks), raw.count("# "))

    def test_duplicate_and_followup(self):
        prior = Answer("OK", self.index.search("Part 2 HOW"), [], True)
        hits = tutor_hits("Vậy nếu em trả lời Yes thì sao?", self.index,
                          [("Would you mind moving this box?", prior)])
        self.assertIn("Would you mind", hits[0].chunk.heading)
        duplicate = Retriever([hits[0].chunk] * 2)
        self.assertEqual(len(duplicate.search("do you mind")), 1)

    @patch("rag.chat", return_value="WHY hỏi lý do.")
    def test_no_inferred_citation(self, chat):
        result = ask("Cách làm câu hỏi WHY trong TOEIC Part 2?", self.index, None)
        self.assertEqual(result.text, chat.return_value)
        self.assertEqual(result.cited_ids, [])

    @patch("rag.chat", return_value="Sửa theo ngữ cảnh.")
    def test_no_support_exercise(self, chat):
        result = ask("Is this grammatically correct?", Retriever([]), None)
        self.assertTrue(result.used_model)
        self.assertEqual(result.hits, [])

    @patch("rag.chat")
    def test_quote_maps_only_to_its_document(self, chat):
        hits = [self.index.search("would you mind")[0],
                next(h for h in self.index.search("get used to") if h.chunk.filename.startswith("16"))]
        quote = "diễn tả quá trình làm quen"
        chat.return_value = f"Quá trình [S2|{quote}]. Ví dụ tự đặt [S1|{quote}]."
        answer = answer_from_hits("Cách dùng get used to?", hits, None)
        self.assertEqual(answer.cited_ids, [2])
        self.assertNotIn("[S1", answer.text)

    def test_cache_revision(self):
        with patch("retriever.load_directory", wraps=load_directory) as load:
            app = AppTest.from_file(str(ROOT / "app.py")).run()
            app.run()
            self.assertEqual(load.call_count, 1)
            app.session_state.document_revision = ()
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual(load.call_count, 2)
            self.assertEqual(len(app.session_state.document_retriever.chunks), len(self.chunks))
