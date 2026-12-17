"""Offline document solver regressions. Model output below is synthetic."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from evaluation.document_fixtures import FIRST, SEVEN, make_pdf
from grading import MAX_INPUT_BYTES
from retriever import Retriever
from solver import Sheet, intent, requested_ids, run_solver
from worksheets import Page, UNKNOWN, extract_pages, parse_questions


ROOT = Path(__file__).resolve().parents[1]


def mock_response(messages, config, **kwargs):
    payload = json.loads(messages[-1]["content"])
    rows = []
    for q in reversed(payload["questions"]):
        answer = dict(id=q["id"], key="B", explanation="Mock " + q["id"], category="Đọc hiểu",
                      review="Mock point", distractors="Mock distractors")
        if payload["passage"]:
            answer.update(source=1, quote=payload["passage"][0]["text"][:36])
        rows.append(answer)
    return json.dumps({"answers": rows})


def attach(data):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    app.file_uploader(key="attach_1_0").upload("exam.pdf", data, "application/pdf").run()
    if app.exception:
        raise AssertionError(app.exception[0].message)
    return app


def numbered(start, end):
    return "\n".join(f"Question {i}. The post office ____ at five.\nA. close B. closes C. closing D. closed"
                     for i in range(start, end + 1))


class TestSolver(unittest.TestCase):
    def setUp(self):
        self.empty = Retriever([])
        self.sheet = Sheet("test.pdf", parse_questions([Page(1, FIRST, "text")]))
        blocker = patch("llm.requests.post", side_effect=AssertionError("Offline test"))
        self.post = blocker.start()
        self.addCleanup(blocker.stop)

    def test_recognises_lists_ranges_and_operations(self):
        self.assertEqual(requested_ids("Giải câu 11, 13 và 15"), {"11", "13", "15"})
        self.assertEqual(requested_ids("Giải từ câu 9 đến câu 11"), {"9", "10", "11"})
        self.assertEqual(requested_ids("Questions 4–6"), {"4", "5", "6"})
        self.assertEqual(requested_ids("Giải hết các câu trong đề 2025"), set())
        self.assertEqual(intent("Vì sao chọn B ở câu 11?"), "solve")
        self.assertEqual(intent("Phân tích các phương án sai"), "solve")
        self.assertEqual(intent("Dịch đoạn văn"), "translate")
        self.assertEqual(intent("Tổng hợp từ vựng trong đề"), "vocab")

    def test_english_exam_directions_and_ordering_across_pages(self):
        pages = [Page(1, "Read the following leaflet and choose the answer.\nPay (1) ____ cash.\n"
                      "Question 1 A with\nB, in\nC. by\nD. to\n"
                      "Mark the letter A, B, C or D to indicate the best arrangement.\nTrang 1/2", "OCR"),
                 Page(2, "Question 2, a. Hello, Jane.\nb. Hi, Ali.\nc. Goodbye!\n"
                      "A.a-b-c\nB.c-a-b\nC.b-c-a\nD.c-b-a\n"
                      "Read the passage below.\nWe leave at six.\n"
                      "Question 3. When do we leave?\nA. six B. eight C. ten D. twelve", "OCR")]
        first, order, last = parse_questions(pages)
        self.assertEqual(first.options["B"], "in")
        self.assertEqual(first.recognition_status, UNKNOWN)
        self.assertIn("b. Hi", order.question_text)
        self.assertEqual(order.options["B"], "c-a-b")
        self.assertEqual(order.page_number, 2)
        self.assertNotIn("Pay", order.passage)
        self.assertNotIn("Read the passage", order.options["D"])
        self.assertIn("leave at six", last.passage)

    @patch("grading.chat", side_effect=mock_response)
    def test_no_rag_hit_needed_for_complete_question(self, chat):
        result = run_solver(self.sheet, "Giải câu 101", self.empty)
        self.assertEqual(result.grades[0].key, "B")
        self.assertIsNone(result.grades[0].evidence)
        data = json.loads(chat.call_args.args[0][-1]["content"])
        self.assertFalse(data["references"])
        self.assertEqual(data["questions"][0]["options"]["B"], "promptly")
        self.assertEqual(data["questions"][0]["page"], 1)

    @patch("grading.chat", side_effect=mock_response)
    def test_four_page_40_questions_in_order_and_bounded(self, chat):
        pdf = make_pdf([(numbered(n, n + 9), False) for n in (1, 11, 21, 31)])
        app = attach(pdf)
        app.chat_input[0].set_value("Giải hết các câu trong đề").run()
        self.assertFalse(app.exception)
        turn = app.session_state.conversations[1][-1]
        self.assertEqual([g.question.question_id for g in turn.grades], list(map(str, range(1, 41))))
        self.assertEqual([g.explanation for g in turn.grades], [f"Mock {i}" for i in range(1, 41)])
        self.assertEqual(turn.grades[-1].question.page_number, 4)
        self.assertEqual(chat.call_count, 14)
        for call in chat.call_args_list:
            content = call.args[0][-1]["content"]
            self.assertLessEqual(len(content.encode()), MAX_INPUT_BYTES)
            self.assertLessEqual(len(json.loads(content)["questions"]), 3)
            self.assertLessEqual(call.kwargs["max_tokens"], 2700)

    @patch("grading.chat", side_effect=mock_response)
    def test_group_selection_then_follow_up_uses_confirmed_sheet(self, chat):
        app = attach(make_pdf([(numbered(10, 15), False)]))
        app.chat_input[0].set_value("Giải câu 11-12 và 15").run()
        self.assertFalse(app.exception)
        self.assertEqual([g.question.question_id for g in app.session_state.conversations[1][-1].grades],
                         ["11", "12", "15"])
        app.chat_input[0].set_value("Vì sao chọn đáp án câu 11? Phân tích các phương án sai.").run()
        self.assertFalse(app.exception)
        doc = json.loads(chat.call_args.args[0][-1]["content"])
        self.assertEqual([q["id"] for q in doc["questions"]], ["11"])
        self.assertIn("11=B", doc["request"])
        self.assertIn("phương án sai", doc["request"])
        self.assertTrue(any("Mock distractors" in e.value for e in app.text))
        self.assertFalse(any("Mở nguồn" in m.value for m in app.markdown))

    @patch("grading.chat", side_effect=mock_response)
    def test_unreadable_item_does_not_block_others(self, chat):
        pdf = make_pdf([(numbered(1, 3).replace("B. closes", "", 1), False)])
        app = attach(pdf)
        app.chat_input[0].set_value("Giải toàn bộ đề").run()
        turn = app.session_state.conversations[1][-1]
        self.assertIn("Câu 1", turn.solution.issues[0])
        self.assertEqual([g.question.question_id for g in turn.grades], ["2", "3"])
        self.assertEqual(chat.call_count, 2)

    @patch("grading.chat")
    def test_missing_passage_and_oversize_never_send_truncated_questions(self, chat):
        q, other = self.sheet.questions
        q.question_text = "According to the passage, which line is true?"
        other.passage = "x" * (MAX_INPUT_BYTES + 1)
        result = run_solver(self.sheet, "Giải hết", self.empty)
        self.assertTrue(all(g.reason and not g.key for g in result.grades))
        chat.assert_not_called()

    @patch("grading.chat", side_effect=mock_response)
    def test_reading_passage_is_shared_and_rag_is_separate(self, chat):
        body = SEVEN + "\n149. How much for one?\nA. One B. Nine C. Six D. Ten"
        sheet = Sheet("notice.pdf", parse_questions([Page(3, body, "text")]))
        result = run_solver(sheet, "Giải hết", self.empty)
        payload = json.loads(chat.call_args.args[0][-1]["content"])
        self.assertEqual(len(payload["passage"]), 1)
        self.assertIn("Oak Pier", payload["passage"][0]["text"])
        self.assertEqual(payload["references"], [])
        self.assertEqual(len(payload["questions"]), 3)
        self.assertEqual([g.evidence.chunk.page for g in result.grades], [3, 3, 3])

    @patch("grading.chat")
    def test_partial_results_and_retry_skip_completed_group(self, chat):
        count = 0

        def fail_second(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise RuntimeError("HTTP 423 billing")
            return mock_response(*args, **kwargs)

        chat.side_effect = fail_second
        with patch("worksheet_ui.extract_pages", wraps=extract_pages) as extract:
            app = attach(make_pdf([(numbered(1, 7), False)]))
            app.chat_input[0].set_value("Giải hết").run()
            self.assertEqual(count, 2)
            self.assertTrue(any("Mock 3" in t.value for t in app.text))
            app.button(key="retry_sheet").click().run()
            self.assertFalse(app.exception)
            extract.assert_called_once()
        groups = [json.loads(c.args[0][-1]["content"])["questions"][0]["id"] for c in chat.call_args_list]
        self.assertEqual(groups, ["1", "4", "4", "7"])
        self.assertEqual(len(app.session_state.conversations[1][-1].grades), 7)

    @patch("grading.chat", return_value="Mock note")
    def test_translation_then_vocabulary(self, chat):
        app = attach(make_pdf([(SEVEN, False)]))
        app.chat_input[0].set_value("Dịch đoạn văn câu 147").run()
        self.assertFalse(app.exception)
        payload = json.loads(chat.call_args.args[0][-1]["content"])
        self.assertIn("Oak Pier", payload["text"])
        self.assertNotIn("Green Road", payload["text"])
        app.chat_input[0].set_value("Tổng hợp từ vựng trong đề").run()
        self.assertFalse(app.exception)
        self.assertEqual(chat.call_count, 2)
        self.assertIn("Green Road", chat.call_args.args[0][-1]["content"])
        self.assertIn("từ vựng", chat.call_args.args[0][0]["content"])
        self.assertEqual(app.session_state.conversations[1][-1].solution.notes[0].pages, "1")


    @patch("grading.chat")
    def test_bad_reference_rejects_only_affected_id(self, chat):
        data = dict(key="B", explanation="Mock", category="Ngữ pháp", review="Mock")
        chat.return_value = json.dumps({"answers": [
            dict(data, id="3"), dict(data, id="1", source=99, quote="Not present"), dict(data, id="2")
        ]})
        sheet = Sheet("test.pdf", parse_questions([Page(1, numbered(1, 3), "text")]))
        result = run_solver(sheet, "Giải toàn bộ đề", self.empty)
        self.assertEqual([g.key for g in result.grades], [None, "B", "B"])
        self.assertTrue(result.grades[0].reason)
        self.assertFalse(any(g.evidence for g in result.grades))

    @patch("grading.chat", side_effect=mock_response)
    def test_general_english_part_one_is_not_listening(self, chat):
        paragraph = "Part 1: Grammar\n" + numbered(11, 11)
        sheet = Sheet("test.pdf", parse_questions([Page(1, paragraph, "text")]))
        result = run_solver(sheet, "Giải câu 11", self.empty)
        self.assertEqual(result.grades[0].key, "B")
        chat.assert_called_once()

    @patch("grading.chat", side_effect=mock_response)
    def test_ocr_numeric_noise_is_not_a_new_question(self, chat):
        text = ("Question 31. What changed?\nA. One\n8. Two\nC. Three\nD. Four\n"
                + numbered(32, 32))
        questions = parse_questions([Page(4, text, "OCR")])
        self.assertEqual([q.question_id for q in questions], ["31", "32"])
        result = run_solver(Sheet("exam.pdf", questions), "Giải toàn bộ đề", self.empty)
        self.assertEqual([g.key for g in result.grades], [None, "B"])
        chat.assert_called_once()
