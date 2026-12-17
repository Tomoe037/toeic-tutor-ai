import json
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from evaluation.document_fixtures import FIRST, SECOND, SIX, SEVEN, image_bytes, make_pdf
from grading import missing_context, propose, score, summary
from retriever import Chunk, Retriever
from worksheet_ui import solve_questions
from worksheets import BLANK, MAX_MB, MAX_PAGES, UNKNOWN, Page, extract_pages, parse_questions


ROOT = Path(__file__).resolve().parents[1]


def make_app():
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=40).run()


def attach(app, name, data, mime):
    app.file_uploader(key="attach_1_0").upload(name, data, mime).run()
    if app.exception:
        raise AssertionError(app.exception[0].message)


class TestWorksheet(unittest.TestCase):
    def test_text_pdf_preserves_page_and_does_not_start_ocr(self):
        with patch("worksheets.open_ocr") as engine:
            pages = extract_pages("text.pdf", make_pdf([(FIRST, False)]))
        engine.assert_not_called()
        questions = parse_questions(pages)
        self.assertEqual([q.question_id for q in questions], ["101", "102"])
        self.assertEqual(questions[0].options["B"], "promptly")
        self.assertIsNone(questions[0].ocr_confidence)

    def test_mixed_pages_route_only_scan_to_worker(self):
        source = make_pdf([(FIRST, False), (SECOND, True)])
        with patch("worksheets.open_ocr") as worker:
            recognize = worker.return_value.__enter__.return_value
            recognize.return_value = {"text": SECOND, "words": [[1, 2, 3, 4, "103."]]}
            pages = extract_pages("mixed.pdf", source)
            recognize.assert_called_once_with(2)
        self.assertEqual([p.method for p in pages], ["Văn bản", "OCR"])
        question = parse_questions(pages)[-1]
        self.assertEqual(question.page_number, 2)
        self.assertEqual(question.bounding_box, (1, 2, 3, 4))

    def test_shared_passages_and_split_options(self):
        questions = parse_questions([Page(1, SIX, "text"), Page(2, SEVEN, "text")])
        self.assertEqual(len(questions), 4)
        self.assertEqual(questions[0].passage, questions[1].passage)
        self.assertIn("office will close", questions[1].passage)
        self.assertIn("Oak Pier", questions[2].passage)
        self.assertEqual(questions[2].passage, questions[3].passage)
        self.assertEqual(questions[3].passage_page, 2)
        self.assertEqual(questions[0].options["C"], "of")
        start, end = SECOND.split("C. frequent")
        item = parse_questions([Page(1, start, "text"), Page(2, "C. frequent" + end, "text")])[0]
        self.assertEqual((item.page_number, item.end_page), (1, 2))
        self.assertEqual(item.options["D"], "complimentary")

    def test_rejects_invalid_or_oversize_input(self):
        for name, data in [("broken.pdf", b"%PDF-1.7\ncorrupt"), ("test.pdf", b"not a PDF"), ("x.png", image_bytes(FIRST, fmt="JPEG")),
                           ("test.txt", b"plain text"), ("big.pdf", b"x" * (MAX_MB * 1024**2 + 1)),
                           ("long.pdf", make_pdf([(FIRST, False)] * (MAX_PAGES + 1)))]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                extract_pages(name, data)

    def test_uncertain_marks_never_count_without_confirmation(self):
        q = parse_questions([Page(1, SECOND.replace("B. crowded", "[x] B. crowded"), "OCR")])[0]
        self.assertEqual(q.student_answer, "B")
        self.assertEqual(q.recognition_status, UNKNOWN)
        self.assertEqual(score(q, "D").state, "Chưa thể chấm")

    def test_conflicting_marks_require_manual_choice(self):
        marked = SECOND.replace("A. compulsory", "✓ A. compulsory").replace("B. crowded", "[x] B. crowded")
        q = parse_questions([Page(1, marked, "OCR")])[0]
        self.assertIsNone(q.student_answer)
        self.assertEqual(q.recognition_status, UNKNOWN)
        typed = parse_questions([Page(1, SECOND + "\nMy answer: D", "text")])[0]
        self.assertEqual(typed.student_answer, "D")
        self.assertEqual(score(typed, "D").state, "Chưa thể chấm")

    @patch("llm.requests.post", side_effect=AssertionError("Unexpected POST"))
    @patch("grading.chat")
    def test_solve_shared_reading_links_to_the_page_containing_the_quote(self, chat, post):
        place, rest = SEVEN.split("Tickets")
        pages = make_pdf([(place, False), ("Tickets" + rest, False)])
        reply = dict(key="B", category="Đọc hiểu", explanation="Mock", review="Mock",
                     source=1, quote="departs from Oak Pier")
        chat.side_effect = [json.dumps(reply), json.dumps(dict(reply, source=2, key="C",
                                                               quote="cost nine dollars"))]
        app = make_app()
        attach(app, "notice.pdf", pages, "application/pdf")
        chat.assert_not_called()
        app.chat_input[0].set_value("Giải hết các câu trong đề").run()
        self.assertFalse(app.exception)
        grades = app.session_state.conversations[1][-1].grades
        self.assertEqual([g.key for g in grades], ["B", "C"])
        self.assertEqual([g.evidence.chunk.page for g in grades], [1, 2])
        self.assertTrue(any("#source-1-0-2" in m.value for m in app.markdown))
        self.assertTrue(any('id="source-1-0-2"' in h.proto.body and "Trang 2" in h.proto.body
                            for h in app.get("html")))
        app.button(key="practice_1-0_2").click().run()
        self.assertIn("148. What is the fare?", app.chat_input[0].proto.value)
        self.assertEqual(chat.call_count, 2)
        post.assert_not_called()

    def test_counts_and_official_key_priority(self):
        questions = [parse_questions([Page(1, FIRST, "text")])[0] for _ in range(4)]
        for q, answer in zip(questions, ["B", "A", BLANK, "C"]):
            q.student_answer = answer
            q.recognition_status = "Đã xác nhận"
        grades = [score(q, "B", "C") for q in questions[:3]] + [score(questions[3])]
        self.assertEqual(summary(grades), "Đúng 1 · Sai 1 · Bỏ trống 1 · Chưa thể chấm 1")

    @patch("grading.chat")
    def test_listening_and_missing_context_skip_ai(self, chat):
        q = parse_questions([Page(1, SECOND, "text")])[0]
        for part in (2, 6, 7):
            q.part = part
            self.assertTrue(missing_context(q))
            self.assertEqual(propose(q, "file", None, None, "D").state, "Chưa thể chấm")
        chat.assert_not_called()

    @patch("grading.chat")
    def test_grading_contract_verifies_source_and_official_key(self, chat):
        q = parse_questions([Page(1, SEVEN, "text")])[0]
        q.student_answer = "A"
        q.recognition_status = "Đã xác nhận"
        r = Retriever([Chunk("a.txt", None, "Find the stated place.")])
        reply = dict(key="B", category="Đọc hiểu", explanation="Test", review="Test",
                     source=1, quote="departs from Oak Pier")
        chat.return_value = json.dumps(reply)
        result = propose(q, "worksheet.pdf", r, None)
        self.assertEqual((result.state, result.origin), ("Chưa thể chấm", "AI đề xuất"))
        self.assertEqual((result.evidence.chunk.filename, result.evidence.chunk.page), ("worksheet.pdf", 1))
        self.assertEqual(propose(q, "worksheet.pdf", r, None, "A").state, "Đúng")
        for raw in ["not json", "{}", json.dumps(dict(reply, quote="invented proof")),
                    json.dumps(dict(reply, source=57)), json.dumps(dict(reply, key="E"))]:
            chat.return_value = raw
            self.assertEqual(propose(q, "file", r, None).state, "Chưa thể chấm")

    @patch("grading.chat", side_effect=RuntimeError("HTTP 423"))
    def test_stops_at_first_api_failure_keeps_local_grading(self, chat):
        items = parse_questions([Page(1, FIRST, "text")])
        for q in items:
            q.student_answer = "A"
            q.recognition_status = "Đã xác nhận"
        r = Retriever([Chunk("a.txt", None, "Part 5")])
        grades, error = solve_questions([(items[0], None), (items[1], "C")], "a.pdf", r, True)
        self.assertEqual(chat.call_count, 1)
        self.assertIn("423", error)
        self.assertEqual([g.state for g in grades], ["Chưa thể chấm", "Sai"])

    @patch("llm.requests.post", side_effect=AssertionError("Unexpected POST"))
    def test_session_isolation_confirmation_rerun_and_search(self, post):
        app = make_app()
        old_chunks = list(app.session_state.document_retriever.chunks)
        with patch("worksheet_ui.extract_pages", wraps=extract_pages) as extract:
            attach(app, "class.pdf", make_pdf([(SECOND, False)]), "application/pdf")
            app.chat_input[0].set_value("Chấm bài giúp tôi").run()
            self.assertEqual(app.selectbox[0].value, UNKNOWN)
            app.selectbox[0].select("B").run()
            app.selectbox[1].select("D").run()
            app.run()
            extract.assert_called_once()
        other = make_app()
        self.assertNotIn("worksheet_pages", other.session_state)
        self.assertFalse(other.session_state.conversations[1])
        action = next(b for b in app.button if b.label == "Xác nhận và chấm bài")
        action.click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.conversations[1][-1].grades[0].state, "Sai")
        self.assertEqual(old_chunks, app.session_state.document_retriever.chunks)
        app.radio(key="mode").set_value("Tra cứu tài liệu").run()
        app.chat_input[0].set_value("hard / hardly").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.session_state.conversations[1][-1].answer.hits)
        post.assert_not_called()


    @patch("grading.chat", side_effect=[RuntimeError("HTTP 423 billing"), "{}"])
    def test_retry_keeps_request_and_extraction_targets_only_one_question(self, chat):
        app = make_app()
        self.assertFalse(app.toggle)
        with patch("worksheet_ui.extract_pages", wraps=extract_pages) as extract:
            data = make_pdf([(FIRST.replace("101.", "11.").replace("102.", "12."), False)])
            attach(app, "practice.pdf", data, "application/pdf")
            self.assertTrue(any(e.label == "Xem và chỉnh sửa nội dung nhận dạng" and not e.proto.expanded
                                for e in app.expander))
            chat.assert_not_called()
            app.chat_input[0].set_value("Giải câu 11").run()
            self.assertEqual(app.warning[0].value, "Dịch vụ AI tạm thời không khả dụng. Vui lòng thử lại sau.")
            self.assertFalse(any('id="source-' in h.proto.body for h in app.get("html")))
            self.assertEqual(app.session_state.worksheet_pages.request, "Giải câu 11")
            app.run()
            self.assertEqual(chat.call_count, 1)
            app.button(key="retry_sheet").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(chat.call_count, 2)
            extract.assert_called_once()
            turn = app.session_state.conversations[1][-1]
            self.assertEqual([g.question.question_id for g in turn.grades], ["11"])
            self.assertIn("Giải câu 11", turn.question)
            self.assertNotIn("worksheet_pages", app.session_state)

    @patch("grading.chat")
    def test_unavailable_question_and_remove_never_submit(self, chat):
        app = make_app()
        attach(app, "practice.pdf", make_pdf([(FIRST, False)]), "application/pdf")
        app.chat_input[0].set_value("Giải câu 11").run()
        self.assertIn("câu 11", app.warning[0].value)
        app.button(key="remove_attachment").click().run()
        self.assertNotIn("worksheet_pages", app.session_state)
        self.assertFalse(app.text_area)
        self.assertFalse(app.exception)
        chat.assert_not_called()

    @patch("grading.chat", return_value="{}")
    def test_duplicate_question_does_not_block_an_unrelated_item(self, chat):
        app = make_app()
        attach(app, "dup.pdf", make_pdf([(FIRST, False), (SECOND.replace("103.", "101."), False)]),
               "application/pdf")
        self.assertTrue(any("trùng số câu" in e.label for e in app.expander))
        app.chat_input[0].set_value("Giải hết các câu trong đề").run()
        self.assertFalse(app.exception)
        chat.assert_called_once()
        grades = app.session_state.conversations[1][-1].grades
        self.assertEqual([g.question.question_id for g in grades], ["102"])

    @patch("grading.chat", return_value="{}")
    def test_missing_option_can_be_corrected_individually(self, chat):
        app = make_app()
        attach(app, "partial.pdf", make_pdf([(FIRST.replace("B. promptly", ""), False)]), "application/pdf")
        self.assertEqual(app.text_input[1].value, "")
        app.chat_input[0].set_value("Giải câu 101").run()
        chat.assert_not_called()
        app.text_input[1].set_value("promptly").run()
        app.chat_input[0].set_value("Giải câu 101").run()
        chat.assert_called_once()
        self.assertEqual(app.session_state.conversations[1][-1].grades[0].question.options["B"], "promptly")

    @patch("grading.chat")
    def test_repeated_option_is_not_guessed(self, chat):
        app = make_app()
        text = FIRST.replace("B. promptly", "B. promptly\nB. quickly")
        attach(app, "choices.pdf", make_pdf([(text, False)]), "application/pdf")
        self.assertTrue(any("trùng lựa chọn" in e.label for e in app.expander))
        self.assertEqual(app.text_input[1].value, "")
        app.chat_input[0].set_value("Giải câu 101").run()
        chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
