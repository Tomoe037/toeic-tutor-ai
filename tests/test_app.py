import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest

from llm import LLMConfig
from rag import NO_ANSWER


APP = Path(__file__).resolve().parent.parent / "app.py"
SAMPLE_QUESTION = "Phân biệt hard và hardly như thế nào?"
TOEIC_QUESTION = "In TOEIC Part 2, why was the studio closed early? Which reply mentions repairs to the front entrance?"
OUTSIDE_SCOPE = "Quasar Betelgeuse Sagittarius?"


class TestDocumentAssistant(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_file(str(APP)).run()
        self.assertFalse(self.app.exception)

    def source_markup(self):
        return "\n".join(element.proto.body for element in self.app.get("html"))

    @patch("rag.chat")
    def test_suggested_question_and_session_history(self, chat):
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        self.app.button[0].click().run()
        self.assertEqual(len(self.app.chat_message), 0)
        self.assertEqual(self.app.chat_input[0].proto.value, SAMPLE_QUESTION)
        self.app.chat_input[0].set_value(SAMPLE_QUESTION).run()
        self.assertEqual(len(self.app.chat_message), 2)
        self.assertEqual(self.app.sidebar.button(key="history_active_1").label, SAMPLE_QUESTION)
        self.assertTrue(any("(#source-1-0-1)" in item.value for item in self.app.markdown))
        self.assertRegex(self.source_markup(), r"(03-tu-vung|09-cac-tu-de-nham)\.txt")
        self.assertTrue(any("hầu như không" in item.value for item in self.app.text))
        self.assertIn("desk-session", self.source_markup())
        self.assertNotIn('class="desk-intro"', self.source_markup())

        self.app.chat_input[0].set_value(OUTSIDE_SCOPE).run()
        self.assertEqual(len(self.app.chat_message), 4)
        self.assertIn(NO_ANSWER, [element.value for element in self.app.markdown])

        self.app.sidebar.button[0].click().run()
        self.assertFalse(self.app.chat_message)
        self.assertEqual(self.app.sidebar.button(key="history_active_2").label, "Hội thoại mới")
        self.assertEqual(self.app.sidebar.button(key="history_item_1").label, SAMPLE_QUESTION)
        self.app.sidebar.button(key="history_item_1").click().run()
        self.assertEqual(len(self.app.chat_message), 4)
        chat.assert_not_called()

    def test_conversations_with_the_same_first_question_keep_distinct_histories(self):
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        self.app.chat_input[0].set_value(SAMPLE_QUESTION).run()
        self.app.chat_input[0].set_value(OUTSIDE_SCOPE).run()
        self.app.sidebar.button[0].click().run()
        self.app.chat_input[0].set_value(SAMPLE_QUESTION).run()

        self.assertEqual(self.app.sidebar.button(key="history_active_2").label, f"#2 · {SAMPLE_QUESTION}")
        self.assertEqual(self.app.sidebar.button(key="history_item_1").label, f"#1 · {SAMPLE_QUESTION}")
        self.assertEqual(len(self.app.chat_message), 2)
        self.app.sidebar.button(key="history_item_1").click().run()
        self.assertEqual(len(self.app.chat_message), 4)

    def test_uploaded_document_can_be_searched_and_removed(self):
        if not hasattr(self.app, "file_uploader"):
            self.skipTest("This Streamlit version cannot attach test uploads through AppTest.")
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        text = "ZEBRALEXICON là ví dụ minh họa một danh từ đếm được."
        self.assertEqual(self.app.sidebar.expander[0].label, "Thêm tài liệu")
        uploader = self.app.file_uploader[0]
        uploader.upload("tu-vung-bo-sung.txt", text.encode("utf-8"), "text/plain").run()

        self.app.chat_input[0].set_value("ZEBRALEXICON").run()
        self.assertTrue(any("(#source-1-0-1)" in item.value for item in self.app.markdown))
        self.assertIn("<h3>tu vung bo sung</h3>", self.source_markup())
        self.assertIn("<code>tu-vung-bo-sung.txt</code>", self.source_markup())
        self.assertNotIn('class="desk-source-page"', self.source_markup())
        self.assertIn(text, [element.value for element in self.app.text])

        self.app.file_uploader[0].clear().run()
        self.app.chat_input[0].set_value("ZEBRALEXICON").run()
        self.assertIn(NO_ANSWER, [element.value for element in self.app.markdown])
        self.assertEqual(self.source_markup().count('id="source-1-0-1"'), 1)

    def test_invalid_upload_leaves_existing_documents_available(self):
        if not hasattr(self.app, "file_uploader"):
            self.skipTest("This Streamlit version cannot attach test uploads through AppTest.")
        self.app.file_uploader[0].upload("hong.pdf", b"not a PDF", "application/pdf").run()
        self.assertFalse(self.app.exception)
        self.assertIn("Không đọc được tệp hong.pdf", self.app.warning[0].value)
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        self.app.chat_input[0].set_value(SAMPLE_QUESTION).run()
        self.assertTrue(any("hầu như không" in item.value for item in self.app.text))

    @patch("llm.get_config", return_value=LLMConfig("openprovider", "https://example.invalid/v1", "model", "test-key"))
    @patch("llm._retry_delay", return_value=0)
    @patch("llm.requests.post", return_value=Mock(status_code=502, headers={}, json=lambda: {}))
    def test_api_error_displays_sources_without_a_generated_answer(self, post, retry_delay, config):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertFalse(self.app.exception)
        self.assertIn("HTTP 502", self.app.warning[0].value)
        self.assertIn("<code>04-toeic-parts.pdf</code>", self.source_markup())
        self.assertIn('class="desk-source-page">Trang 1', self.source_markup())
        self.assertIn("S1 · Đoạn liên quan", self.source_markup())
        self.assertEqual(post.call_count, 3)
        self.assertEqual(retry_delay.call_count, 2)

    @patch("llm.get_config", return_value=LLMConfig("vilao", "https://example.invalid/v1", "gpt-4o-mini", "test-key"))
    @patch("llm.requests.post", return_value=Mock(status_code=402))
    def test_vilao_billing_error_displays_hint_and_keeps_sources(self, post, config):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertFalse(self.app.exception)
        self.assertIn("thanh toán (HTTP 402)", self.app.warning[0].value)
        self.assertIn("<code>04-toeic-parts.pdf</code>", self.source_markup())
        self.assertIn('class="desk-source-page">Trang 1', self.source_markup())
        post.assert_called_once()

    @patch("rag.chat", return_value="WHY thường hỏi lý do hoặc mục đích [S1].")
    def test_ai_citations_have_the_document_name_and_page(self, chat):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertIn("<h2>Nguồn trích dẫn</h2>", self.source_markup())
        markup = self.source_markup()
        self.assertIn("<h3>Hướng dẫn TOEIC Part 1–7</h3>", markup)
        self.assertIn('class="desk-source-page">Trang 1', markup)
        self.assertRegex(markup, r'(?s)<details class="desk-source-details">[^<]*<summary>Chi tiết nguồn</summary>\s*<p>Tệp gốc <code>04-toeic-parts\.pdf</code>')
        self.assertIn('id="source-1-0-1"', self.source_markup())
        self.assertTrue(any("(#source-1-0-1)" in element.value for element in self.app.markdown))
        chat.assert_called_once()

    @patch("rag.chat", side_effect=[
        "Dùng on behalf of khi viết thay mặt người khác [S2].",
        "How about + V-ing có thể là một lời gợi ý [S2].",
    ])
    def test_each_turn_links_to_its_own_second_ranked_source(self, chat):
        questions = [
            "I’m sending an email in the sales director’s name while she’s away. Which expression tells readers I am speaking for her?",
            "In Part 2, a reply suggests an activity for after lunch. Is a question with 'How about' a request or a proposal?",
        ]
        for question in questions:
            self.app.chat_input[0].set_value(question).run()
        for turn in (0, 1):
            target = f"source-1-{turn}-2"
            self.assertIn(f'id="{target}"', self.source_markup())
            self.assertTrue(any(f"(#{target})" in item.value for item in self.app.markdown))
        markup = self.source_markup()
        self.assertRegex(markup, r'(?s)id="source-1-0-2".*?06-tu-vung-toeic\.md')
        self.assertRegex(markup, r'(?s)id="source-1-1-2".*?câu hỏi HOW.*?07-listening-toeic\.md')
        self.assertEqual(markup.count("<h2>Nguồn trích dẫn</h2>"), 1)
        self.assertEqual(chat.call_count, 2)

    @patch("rag.chat", return_value="WHY thường hỏi lý do [S1].")
    def test_follow_up_fills_the_composer_without_calling_the_model(self, chat):
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        follow_up = self.app.button(key="follow_1-0_0")
        question = follow_up.label
        follow_up.click().run()
        self.assertEqual(self.app.chat_input[0].proto.value, question)
        self.assertEqual(len(self.app.chat_message), 2)
        chat.assert_called_once()

    @patch("rag.chat", return_value=NO_ANSWER)
    def test_missing_evidence_explains_what_to_send(self, chat):
        self.app.chat_input[0].set_value("Which room hosts the staff training at Hillview Library?").run()
        self.assertIn(NO_ANSWER, [element.value for element in self.app.markdown])
        self.assertTrue(any("lời thoại hoặc đoạn văn" in item.value for item in self.app.caption))
        self.assertIn("08-reading-toeic.md", self.source_markup())
        self.assertIn("S1 · Đoạn liên quan", self.source_markup())
        chat.assert_called_once()


if __name__ == "__main__":
    unittest.main()
