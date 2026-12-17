import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from pypdf import PdfWriter
from streamlit.testing.v1 import AppTest

from llm import LLMConfig
from rag import NO_ANSWER
from retriever import Retriever, load_directory, read_document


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
    def test_missing_page_does_not_cite_unrelated_results(self, chat):
        self.app.chat_input[0].set_value("Theo trang 87 của cuốn English Grammar, có ví dụ nào?").run()
        chat.assert_not_called()
        self.assertTrue(any("trang 87" in caption.value for caption in self.app.caption))
        self.assertNotIn('id="source-1-0-', self.source_markup())

    @patch("rag.chat", side_effect=["Bài tự luyện về trạng từ [S1]", "Nhận xét [S1]"])
    def test_short_response_can_refer_to_the_previous_exercise(self, chat):
        self.app.chat_input[0].set_value("Phân biệt hard và hardly. Cho em một câu mới.").run()
        self.app.chat_input[0].set_value("B").run()
        messages = chat.call_args.args[0]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "user"])
        self.assertEqual(messages[2]["content"], "Bài tự luyện về trạng từ")
        self.assertIn("hardly", messages[-1]["content"])
        self.app.sidebar.button[0].click().run()
        self.app.chat_input[0].set_value("because of").run()
        self.assertEqual(len(chat.call_args.args[0]), 2)

    @patch("rag.chat", side_effect=RuntimeError("HTTP 423"))
    def test_api_error_keeps_prompt_evidence_internal(self, chat):
        question = "Why did the train stop? A. Tomorrow. B. For repairs. C. At the station."
        self.app.chat_input[0].set_value(question).run()
        hit = self.app.session_state.conversations[1][-1].answer.hits[0]
        self.assertIn("WHY", hit.chunk.text)
        self.assertIn(hit.chunk.text, chat.call_args.args[0][-1]["content"])

    @patch("rag.chat", side_effect=[RuntimeError("HTTP 423 billing"), "Vì đang sửa chữa [S1]."])
    def test_retry_replaces_failed_chat_turn_without_fake_citations(self, chat):
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertNotIn('id="source-', self.source_markup())
        self.app.button(key="retry_1-0").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(len(self.app.session_state.conversations[1]), 1)
        self.assertIn('id="source-1-0-1"', self.source_markup())
        self.assertFalse(self.app.warning)

    @patch("rag.chat")
    def test_suggested_question_and_session_history(self, chat):
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        self.app.button[0].click().run()
        self.assertEqual(len(self.app.chat_message), 0)
        self.assertEqual(self.app.chat_input[0].proto.value, SAMPLE_QUESTION)
        self.app.chat_input[0].set_value(SAMPLE_QUESTION).run()
        self.assertEqual(len(self.app.chat_message), 2)
        self.assertEqual(self.app.sidebar.button(key="history_active_1").label, SAMPLE_QUESTION)
        self.assertIn('class="desk-search-result" href="#source-1-0-1"', self.source_markup())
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
        self.assertIn('class="desk-search-result" href="#source-1-0-1"', self.source_markup())
        self.assertIn("<h3>Đoạn tài liệu</h3>", self.source_markup())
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

    def test_upload_index_is_reused_and_failed_files_do_not_rebuild_it(self):
        if not hasattr(self.app, "file_uploader"):
            self.skipTest("This Streamlit version cannot attach test uploads through AppTest.")

        with patch("retriever.load_directory", wraps=load_directory) as load, \
             patch("retriever.read_document", wraps=read_document) as read, \
             patch("retriever.Retriever", wraps=Retriever) as build:
            app = AppTest.from_file(str(APP)).run()
            app.radio[0].set_value("Tra cứu tài liệu").run()
            load.assert_called_once()
            build.assert_called_once()

            uploader = app.file_uploader[0]
            uploader.upload("classroom.txt", b"The Orchid classroom code is ORCHIDZEBRALEXICON.", "text/plain")
            uploader.upload("hong.pdf", b"not a PDF", "application/pdf").run()
            self.assertEqual(build.call_count, 2)
            self.assertIn("Sẵn sàng tra cứu · classroom.txt", app.success[0].value)
            app.chat_input[0].set_value("ORCHIDZEBRALEXICON").run()

            self.assertEqual(build.call_count, 2)
            load.assert_called_once()
            filenames = [call.args[0] for call in read.call_args_list]
            self.assertEqual(filenames.count("hong.pdf"), 1)
            self.assertEqual(filenames.count("classroom.txt"), 1)
            self.assertIn("The Orchid classroom code is ORCHIDZEBRALEXICON.", [item.value for item in app.text])
            self.assertIn("Không đọc được tệp hong.pdf", app.warning[0].value)

            app.file_uploader[0].clear().run()
            self.assertEqual(build.call_count, 3)
            app.chat_input[0].set_value("ORCHIDZEBRALEXICON").run()
            self.assertIn(NO_ANSWER, [item.value for item in app.markdown])

    def test_pdf_without_text_explains_how_to_replace_it(self):
        if not hasattr(self.app, "file_uploader"):
            self.skipTest("This Streamlit version cannot attach test uploads through AppTest.")
        original_index = self.app.session_state.document_retriever
        pdf = PdfWriter()
        pdf.add_blank_page(width=100, height=100)
        content = BytesIO()
        pdf.write(content)

        self.app.file_uploader[0].upload("scan.pdf", content.getvalue(), "application/pdf").run()
        self.assertIn("PDF không có lớp văn bản", self.app.warning[0].value)
        self.assertFalse(self.app.success)
        self.assertIs(self.app.session_state.document_retriever, original_index)

    @patch("llm.get_config", return_value=LLMConfig("openprovider", "https://example.invalid/v1", "model", "test-key"))
    @patch("llm._retry_delay", return_value=0)
    @patch("llm.requests.post", return_value=Mock(status_code=502, headers={}, json=lambda: {}))
    def test_gateway_failure_hides_sources_and_status(self, post, retry_delay, config):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.warning[0].value, "Dịch vụ AI tạm thời không khả dụng. Vui lòng thử lại sau.")
        self.assertNotIn('id="source-', self.source_markup())
        self.assertFalse(any("#source-" in m.value for m in self.app.markdown))
        self.assertEqual(post.call_count, 3)
        self.assertEqual(retry_delay.call_count, 2)

    @patch("llm.get_config", return_value=LLMConfig("vilao", "https://example.invalid/v1", "gpt-4o-mini", "test-key"))
    @patch("llm.requests.post", return_value=Mock(status_code=402))
    def test_vilao_billing_error_hides_details_and_sources(self, post, config):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.warning[0].value, "Dịch vụ AI tạm thời không khả dụng. Vui lòng thử lại sau.")
        self.assertNotIn('id="source-', self.source_markup())
        self.assertFalse(any("#source-" in m.value for m in self.app.markdown))
        post.assert_called_once()

    @patch("rag.chat", return_value="WHY thường hỏi lý do hoặc mục đích [S1].")
    def test_ai_citations_have_the_document_name_and_page(self, chat):
        self.app.radio[0].set_value("Hỏi đáp AI").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        self.assertIn("<h2>Nguồn trích dẫn</h2>", self.source_markup())
        markup = self.source_markup()
        self.assertIn("<h3>Part 2  Question-Response | WHY</h3>", markup)
        self.assertIn("S1 · Nguồn trích dẫn", markup)
        self.assertIn('class="desk-source-page">Trang 1', markup)
        self.assertRegex(markup, r'(?s)<details class="desk-source-details">[^<]*<summary>Chi tiết nguồn</summary>.*?<p>Tệp gốc <code>04-toeic-parts\.pdf</code>')
        self.assertIn('id="source-1-0-1"', self.source_markup())
        self.assertTrue(any("(#source-1-0-1)" in element.value for element in self.app.markdown))
        chat.assert_called_once()

    def test_lookup_lists_ranked_passages_and_skips_the_model(self):
        self.assertEqual(self.app.radio[0].options, ["Giải thích bằng AI", "Tìm trong tài liệu"])
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        with patch("rag.chat") as chat:
            self.app.chat_input[0].set_value("hard / hardly").run()
        chat.assert_not_called()
        cards = [item.proto.body for item in self.app.get("html")
                 if item.proto.body.startswith('<a class="desk-search-result"')]
        hits = self.app.session_state.conversations[1][0].answer.hits
        self.assertEqual(len(cards), len(hits))
        self.assertIn("Các từ và cấu trúc dễ nhầm trong TOEIC", cards[0])
        for index, (card, hit) in enumerate(zip(cards, hits), start=1):
            self.assertIn(f'href="#source-1-0-{index}"', card)
            self.assertIn(hit.chunk.heading, card)
            self.assertIn('class="desk-result-preview"', card)

    def test_search_source_shows_section_preview_and_full_pdf(self):
        self.app.radio[0].set_value("Tra cứu tài liệu").run()
        self.app.chat_input[0].set_value(TOEIC_QUESTION).run()
        source = next(item.proto.body for item in self.app.get("html")
                      if 'id="source-1-0-1"' in item.proto.body)
        self.assertIn("<h3>Part 2  Question-Response | WHY</h3>", source)
        self.assertIn("S1 · Đoạn liên quan", source)
        self.assertIn("Trang 1", source)
        self.assertRegex(source, r'(?s)<summary>Chi tiết nguồn</summary>.*?<code>04-toeic-parts\.pdf</code>')
        self.assertTrue(any("desk-source-preview" in item.proto.body and "WHY usually asks" in item.proto.body
                            for item in self.app.get("html")))
        self.assertTrue(any(item.label == "Xem đoạn gốc" for item in self.app.expander))
        self.assertTrue(any("front entrance needed repairs" in " ".join(item.value.split()) for item in self.app.text))

    @patch("rag.chat", side_effect=[
        "Dùng on behalf of khi viết thay mặt người khác [S2].",
        "How about + V-ing có thể là một lời gợi ý [S2].",
    ])
    def test_each_turn_links_to_its_own_second_ranked_source(self, chat):
        questions = [
            "I’m sending an email in the sales director’s name while she’s away. Which expression tells readers I am speaking for her?",
            "In Part 2, a reply suggests an activity for after lunch. Is a question with 'How about' a request or a proposal?",
        ]
        # This fixture keeps the two passages with support for the mocked citations.
        chunks = [chunk for chunk in self.app.session_state.document_retriever.chunks
                  if chunk.filename[:2] in {"01", "02", "03", "04", "05", "06", "07", "08", "09"}]
        with patch("retriever.load_directory", return_value=chunks):
            self.app = AppTest.from_file(str(APP)).run()
        # Only the email lesson matches now. Supply a second position for
        # the mocked reply, then run the second turn through live retrieval.
        index = self.app.session_state.document_retriever
        email = index.search(questions[0])[0]
        self.assertIn("on behalf of", email.chunk.text.lower())
        with patch("rag.tutor_hits", return_value=[index.search("Part 2 WHY")[0], email]):
            self.app.chat_input[0].set_value(questions[0]).run()
        self.app.chat_input[0].set_value(questions[1]).run()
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
        self.assertNotIn('id="source-', self.source_markup())
        self.assertFalse(any("#source-" in m.value for m in self.app.markdown))
        chat.assert_called_once()


if __name__ == "__main__":
    unittest.main()
