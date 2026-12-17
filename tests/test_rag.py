import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

import requests
from dotenv import load_dotenv

from llm import LLMConfig, chat, get_config
from rag import NO_ANSWER, ask, build_messages
from retriever import Retriever, load_directory, read_document, split_text

DATA = Path(__file__).resolve().parent.parent / "data"
LEGACY_DOCUMENTS = {"01-tu-loai.md", "02-ngu-phap.md", "03-tu-vung.txt", "04-toeic-parts.pdf"}
CONFIG = LLMConfig("openprovider", "https://example.invalid/v1", "model", "test-key")
VILAO_CONFIG = LLMConfig("vilao", "https://api.vilao.ai/v1", "gpt-4o-mini", "test-vilao-key")
TOEIC_QUESTION = "Cách làm câu hỏi WHY trong TOEIC Part 2?"
OUTSIDE_SCOPE = "Quasar Betelgeuse Sagittarius?"


class TestRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exact ranks in these regression cases were defined on the original four sources.
        cls.retriever = Retriever([chunk for chunk in load_directory(DATA) if chunk.filename in LEGACY_DOCUMENTS])

    def test_pdf_ingestion(self):
        pdf_chunks = [chunk for chunk in self.retriever.chunks if chunk.filename.endswith(".pdf")]
        self.assertEqual({chunk.filename for chunk in pdf_chunks}, {"04-toeic-parts.pdf"})
        self.assertEqual({chunk.page for chunk in pdf_chunks}, {1, 2})
        self.assertEqual(len({chunk.filename for chunk in self.retriever.chunks}), 4)

    def test_queries_with_a_part_number_prioritize_the_matching_section(self):
        for number, question, evidence in (
            (3, "Part 3 nên chọn lịch đã được xác nhận như thế nào?", "use the confirmed plan"),
            (4, "Dùng biểu đồ đi kèm trong Part 4 ra sao?", "connect the spoken clues"),
        ):
            with self.subTest(part=number):
                top = self.retriever.search(question)[0].chunk
                self.assertEqual((top.filename, top.page), ("04-toeic-parts.pdf", 1))
                self.assertTrue(top.text.startswith(f"Part {number}"))
                self.assertIn(evidence, top.text)

    def test_sample_questions(self):
        questions = [
            ("Phân biệt hard và hardly như thế nào?", "03-tu-vung.txt"),
            ("Khi nào sử dụng thì hiện tại hoàn thành?", "02-ngu-phap.md"),
            ("Làm sao nhận biết vị trí cần điền tính từ?", "01-tu-loai.md"),
            ("thi hien tai hoan thanh", "02-ngu-phap.md"),
            ("Phân biệt because và because of?", "02-ngu-phap.md"),
            (TOEIC_QUESTION, "04-toeic-parts.pdf"),
        ]
        for question, expected in questions:
            with self.subTest(question=question):
                self.assertEqual(self.retriever.search(question)[0].chunk.filename, expected)

    def test_outside_scope(self):
        self.assertEqual(self.retriever.search(OUTSIDE_SCOPE), [])
        self.assertEqual(self.retriever.search("Hố đen Sagittarius?"), [])

    def test_uploaded_text(self):
        chunks = read_document("new.txt", "A collocation is a common pairing of words.".encode("utf-8"))
        self.assertEqual(Retriever(chunks).search("collocation")[0].chunk.source_label, "new.txt")
        self.assertIsNone(chunks[0].page)

    def test_uploaded_markdown(self):
        chunks = read_document("phrases.md", "# Phrasal verbs\nCall off means cancel.".encode("utf-8"))
        self.assertIsNone(chunks[0].page)
        self.assertEqual(Retriever(chunks).search("call off")[0].chunk.source_label, "phrases.md")

    def test_source_excerpt_keeps_heading_and_list_without_changing_index_text(self):
        excerpt = "## Part 2 — Suggestions\n\n- How about meeting after lunch?\n- That works for me."
        chunk, = read_document("listening.md", excerpt.encode("utf-8"))
        self.assertEqual(chunk.heading, "Part 2 — Suggestions")
        self.assertEqual(chunk.excerpt, excerpt)
        self.assertEqual(chunk.text, " ".join(excerpt.split()))

    def test_numbered_txt_topics_stay_with_their_explanations(self):
        document = "[1] Background\n" + "unrelated " * 145 + "\n[2] Specific topic\nA short explanation."
        chunks = read_document("notes.txt", document.encode("utf-8"))
        top = Retriever(chunks).search("specific topic explanation")[0].chunk
        self.assertEqual(top.text, "[2] Specific topic A short explanation.")

    def test_part_section_outranks_a_general_overview_with_the_same_terms(self):
        content = (
            "# Overview\nPart 4: exhibition tickets and opening hours.\n"
            "## 9. Part 4 — Talks\nExisting tickets remain valid. Please use Gate B."
        )
        hits = Retriever(read_document("notes.md", content.encode("utf-8"))).search("exhibition tickets in Part 4")
        self.assertIn("Please use Gate B", hits[0].chunk.text)

    def test_english_queries_rank_the_relevant_source_first(self):
        questions = [
            ("How do I choose between hard and hardly?", "03-tu-vung.txt", None),
            ("When should I use the present perfect?", "02-ngu-phap.md", None),
            ("What is the passive voice?", "02-ngu-phap.md", None),
            ("How should I read multiple passages in TOEIC Part 7?", "04-toeic-parts.pdf", 2),
        ]
        for question, filename, page in questions:
            with self.subTest(question=question):
                top = self.retriever.search(question)[0].chunk
                self.assertEqual((top.filename, top.page), (filename, page))

    def test_chunks(self):
        self.assertEqual(split_text("one two three four five", 3, 1), [
            "one two three", "three four five"
        ])

    def test_prompt_contains_retrieval_and_question(self):
        hits = self.retriever.search(TOEIC_QUESTION)
        system, user = build_messages(TOEIC_QUESTION, hits)
        self.assertIn("tiếng Việt", system["content"])
        self.assertIn(NO_ANSWER, system["content"])
        self.assertIn("[S1] 04-toeic-parts.pdf · Trang 1", user["content"])
        self.assertIn(TOEIC_QUESTION, user["content"])

    @patch("rag.chat")
    def test_source_linking(self, mock_chat):
        mock_chat.return_value = "WHY thường hỏi lý do hoặc mục đích [S1]."
        result = ask(TOEIC_QUESTION, self.retriever, CONFIG)
        self.assertEqual(result.cited_ids, [1])
        self.assertEqual(result.hits[0].chunk.source_label, "04-toeic-parts.pdf · Trang 1")
        self.assertTrue(result.used_model)
        mock_chat.assert_called_once()

    @patch("rag.chat")
    def test_rejects_invented_source_ids_and_abstention_with_source(self, mock_chat):
        for text in ("Có một nguồn giả trong nhóm [S1, S99].", f"{NO_ANSWER} [S1]"):
            with self.subTest(text=text):
                mock_chat.return_value = text
                result = ask(TOEIC_QUESTION, self.retriever, CONFIG)
                self.assertEqual(result.text, NO_ANSWER)
                self.assertEqual(result.cited_ids, [])
                self.assertTrue(result.used_model)

    @patch("rag.chat", return_value="WHY hỏi nguyên nhân [S1, S2].")
    def test_grouped_source_ids(self, mock_chat):
        from rag import answer_from_hits
        hits = self.retriever.search("Part 2 WHY")[:1] + self.retriever.search("Part 3")[:1]
        self.assertEqual(len(hits), 2)
        result = answer_from_hits(TOEIC_QUESTION, hits, CONFIG)
        self.assertEqual(result.cited_ids, [1, 2])
        self.assertTrue(result.used_model)

    @patch("rag.chat", return_value=NO_ANSWER)
    def test_keyword_matches_can_still_have_insufficient_evidence(self, mock_chat):
        result = ask("Vì sao TOEIC Part 2 có câu về Sagittarius?", self.retriever, CONFIG)
        self.assertTrue(result.hits)
        self.assertEqual(result.text, NO_ANSWER)
        self.assertEqual(result.cited_ids, [])
        mock_chat.assert_called_once()

    @patch("rag.chat")
    def test_no_hit_skips_model(self, mock_chat):
        result = ask(OUTSIDE_SCOPE, self.retriever, CONFIG)
        self.assertEqual(result.text, NO_ANSWER)
        self.assertFalse(result.used_model)
        mock_chat.assert_not_called()


class TestAPI(unittest.TestCase):
    @patch("llm.requests.post")
    def test_chat_payload(self, post):
        post.return_value = Mock(
            status_code=200,
            json=lambda: {"choices": [{"message": {"content": "OK"}}]},
        )
        self.assertEqual(chat([{"role": "user", "content": "Hi"}], CONFIG), "OK")
        args, kwargs = post.call_args
        self.assertTrue(args[0].endswith("/chat/completions"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(kwargs["json"]["max_tokens"], 1024)
        self.assertFalse(kwargs["json"]["stream"])
        self.assertEqual(kwargs["timeout"], (10, 45))

    @patch("llm.requests.post")
    def test_missing_key(self, post):
        config = LLMConfig("openprovider", "https://example.invalid/v1", "model", "")
        with self.assertRaisesRegex(ValueError, "OPENPROVIDER_API_KEY"):
            chat([], config)
        post.assert_not_called()

    @patch("llm.requests.post")
    def test_http_error(self, post):
        post.return_value = Mock(status_code=429)
        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            chat([], CONFIG)
        post.assert_called_once()

    @patch("llm.requests.post", side_effect=requests.ReadTimeout("private diagnostics"))
    def test_chat_timeout(self, post):
        with self.assertRaisesRegex(RuntimeError, "Hết thời gian chờ") as error:
            chat([], CONFIG)
        self.assertNotIn("private diagnostics", str(error.exception))
        post.assert_called_once()

    @patch("llm.time.sleep")
    @patch("llm.requests.post")
    def test_temporary_http_errors_retry_and_recover(self, post, sleep):
        success = Mock(status_code=200, json=lambda: {"choices": [{"message": {"content": "OK"}}]})
        for status in (502, 503, 504):
            with self.subTest(status=status):
                post.reset_mock()
                sleep.reset_mock()
                transient = Mock(status_code=status, headers={}, json=Mock(side_effect=ValueError))
                post.side_effect = [transient, success]

                self.assertEqual(chat([], CONFIG), "OK")
                self.assertEqual(post.call_count, 2)
                sleep.assert_called_once_with(1)

    @patch("llm.time.sleep")
    @patch("llm.requests.post")
    def test_retry_exhaustion_honors_gateway_delays(self, post, sleep):
        post.side_effect = [
            Mock(status_code=502, headers={}, json=lambda: {"cloudflare_error": True, "retry_after": 60}),
            Mock(status_code=503, headers={"Retry-After": "4"}),
            Mock(status_code=504),
        ]
        with self.assertRaisesRegex(RuntimeError, "HTTP 504"):
            chat([], CONFIG)
        self.assertEqual(post.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [60, 4])

    @patch("llm.time.sleep")
    @patch("llm.requests.post")
    def test_retry_after_above_wait_limit(self, post, sleep):
        post.return_value = Mock(status_code=503, headers={"Retry-After": "120"})
        with self.assertRaisesRegex(RuntimeError, "HTTP 503.*chờ lâu hơn"):
            chat([], CONFIG)
        post.assert_called_once()
        sleep.assert_not_called()

    def test_api_key_is_not_in_config_representation(self):
        self.assertNotIn(CONFIG.api_key, repr(CONFIG))


class TestVilao(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    @patch("llm.load_dotenv")
    def test_default_provider_and_model(self, load_dotenv_mock):
        config = get_config()
        self.assertEqual(config, LLMConfig("vilao", "https://api.vilao.ai/v1", "gpt-4o-mini", ""))
        load_dotenv_mock.assert_called_once_with()

    @patch.dict(os.environ, {}, clear=True)
    def test_reads_vilao_settings_from_dotenv(self):
        with TemporaryDirectory() as directory:
            dotenv = Path(directory) / ".env"
            dotenv.write_text(
                'LLM_PROVIDER=" Vilao "\nVILAO_BASE_URL=" https://example.invalid/v1/ "\n'
                'VILAO_MODEL=" custom-model "\nVILAO_API_KEY=" test-vilao-key "\n',
                encoding="utf-8",
            )
            with patch("llm.load_dotenv", side_effect=lambda: load_dotenv(dotenv)):
                config = get_config()

        self.assertEqual(config, LLMConfig("vilao", "https://example.invalid/v1", "custom-model", "test-vilao-key"))

    @patch.dict(os.environ, {"LLM_PROVIDER": "openprovider", "OPENPROVIDER_API_KEY": "test-key"}, clear=True)
    @patch("llm.load_dotenv")
    def test_explicit_openprovider_configuration_is_still_supported(self, load_dotenv_mock):
        config = get_config()
        self.assertEqual(config, LLMConfig("openprovider", "https://openprovider.tuanpq.com/v1", "gemini-4-hydrogen-medium", "test-key"))

    @patch("llm.requests.post")
    def test_vilao_uses_chat_completions_and_bearer_auth(self, post):
        post.return_value = Mock(status_code=200, json=lambda: {"choices": [{"message": {"content": "OK"}}]})
        messages = [{"role": "user", "content": "Hi"}]

        self.assertEqual(chat(messages, VILAO_CONFIG), "OK")
        post.assert_called_once_with(
            "https://api.vilao.ai/v1/chat/completions",
            headers={"Content-Type": "application/json", "Accept": "application/json", "Authorization": "Bearer test-vilao-key"},
            json={"model": "gpt-4o-mini", "messages": messages, "max_tokens": 1024, "stream": False},
            timeout=(10, 45),
            allow_redirects=False,
        )

    @patch("llm.requests.post")
    def test_missing_vilao_key_stops_before_request(self, post):
        config = LLMConfig("vilao", VILAO_CONFIG.base_url, VILAO_CONFIG.model, "")
        with self.assertRaisesRegex(ValueError, "VILAO_API_KEY"):
            chat([], config)
        post.assert_not_called()

    @patch("llm.time.sleep")
    @patch("llm.requests.post")
    def test_vilao_non_retryable_errors_have_status_and_hint(self, post, sleep):
        for status, hint in ((401, "Xác thực"), (402, "thanh toán"), (403, "quyền"), (429, "giới hạn"), (500, "máy chủ")):
            with self.subTest(status=status):
                post.reset_mock()
                post.return_value = Mock(status_code=status)
                with self.assertRaisesRegex(RuntimeError, f"HTTP {status}.*{hint}"):
                    chat([], VILAO_CONFIG)
                post.assert_called_once()
        sleep.assert_not_called()

    @patch("llm.time.sleep")
    @patch("llm.requests.post")
    def test_vilao_retries_temporary_gateway_errors(self, post, sleep):
        post.side_effect = [
            Mock(status_code=503, headers={"Retry-After": "7"}),
            Mock(status_code=200, json=lambda: {"choices": [{"message": {"content": "OK"}}]}),
        ]
        self.assertEqual(chat([], VILAO_CONFIG), "OK")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(7)


if __name__ == "__main__":
    unittest.main()
