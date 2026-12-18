"""Unit tests for V1.2.3 Phase A Vision OCR prototype (offline, 0 live POSTs)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image, ImageDraw, ImageFilter
import requests

from evaluation.document_fixtures import FIRST, SECOND, make_pdf
from evaluation.vision_ocr import (
    BudgetExceededError,
    CountedHTTPAdapter,
    FatalVisionAPIError,
    STATUS_NEEDS_CONFIRMATION,
    STATUS_PROCESSING_ERROR,
    STATUS_READY,
    STATUS_UNREADABLE,
    SessionVisionCache,
    VisionClient,
    apply_vision_to_question,
    build_synthetic_probe_image,
    check_image_clarity,
    check_numeric_consistency,
    crop_pdf_regions,
    encode_image_data_url,
    estimate_cost_vnd,
    make_vision_cache_key,
    merge_tesseract_and_vision,
    optimize_image_for_vision,
    segment_passage_paragraphs,
    validate_underlined_spans,
    validate_vision_json,
)
from llm import LLMConfig


class VisionOcrPrototypeTests(unittest.TestCase):
    def test_crop_pdf_regions_single_and_multipage(self):
        pdf = make_pdf([(FIRST, False), (SECOND, False)])
        crops = crop_pdf_regions(
            pdf,
            {1: (20, 30, 420, 260), 2: (20, 30, 420, 200)},
            dpi=150,
            pad_pt=(10, 8, 10, 8),
        )
        self.assertEqual([c["page_number"] for c in crops], [1, 2])
        for crop in crops:
            self.assertTrue(crop["clarity_ok"])
            self.assertGreater(crop["image"].width, 100)
            self.assertGreater(crop["image"].height, 50)
        with self.assertRaises(ValueError):
            crop_pdf_regions(pdf, {9: (10, 10, 100, 100)})

    def test_check_image_clarity_rejects_small_blank_and_blurry(self):
        tiny = Image.new("L", (20, 10), 255)
        ok, reason, _ = check_image_clarity(tiny)
        self.assertFalse(ok)
        self.assertEqual(reason, "image_too_small")

        blank = Image.new("L", (300, 120), 255)
        ok, reason, _ = check_image_clarity(blank)
        self.assertFalse(ok)
        self.assertEqual(reason, "image_blank_or_low_contrast")

        # Soft gradient with contrast > 5 but very low edge energy
        soft = Image.new("L", (300, 120), 240)
        draw = ImageDraw.Draw(soft)
        draw.rectangle((100, 30, 200, 90), fill=180)
        blurry = soft.filter(ImageFilter.GaussianBlur(radius=18))
        ok, reason, _ = check_image_clarity(blurry)
        self.assertFalse(ok)
        self.assertEqual(reason, "image_too_blurry")

        probe_img, _ = build_synthetic_probe_image("TEST-123")
        ok, reason, _ = check_image_clarity(probe_img)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_validate_vision_json_valid_fenced_and_invalid(self):
        valid_obj = {
            "question_number": "24",
            "question_text": "Which is NOT mentioned?",
            "options": {"A": "drones", "B": "soil types", "C": "plant growth", "D": "weather shifts"},
            "underlined_spans": [{"text": "their", "occurrence": 2, "context": "in their rate"}],
            "unreadable_regions": [],
            "source_page": 3,
            "transcription": "Question 24...",
        }
        parsed, errs = validate_vision_json(f"```json\n{json.dumps(valid_obj)}\n```")
        self.assertEqual(errs, [])
        self.assertEqual(parsed["question_number"], "24")
        self.assertEqual(parsed["underlined_spans"][0]["occurrence"], 2)

        # Malformed JSON
        parsed, errs = validate_vision_json("{bad json")
        self.assertIsNone(parsed)
        self.assertTrue(any(e.startswith("invalid_json") for e in errs))

        # Missing required fields
        parsed, errs = validate_vision_json(json.dumps({"question_number": "1"}))
        self.assertIsNone(parsed)
        self.assertIn("missing_field:options", errs)

        # Empty response
        parsed, errs = validate_vision_json("   ")
        self.assertIsNone(parsed)
        self.assertEqual(errs, ["empty_response"])

    def test_merge_protects_verified_tesseract_and_handles_empty_or_missing_options(self):
        clean_tess = {
            "question_id": "1",
            "page_number": 1,
            "recognition_status": "Chưa xác nhận",
            "question_text": "Original verified stem.",
            "options": {"A": "one", "B": "two", "C": "three", "D": "four"},
        }
        vision_attempt = {
            "question_number": "1",
            "question_text": "Altered stem.",
            "options": {"A": "x", "B": "y", "C": "z", "D": "w"},
            "underlined_spans": [],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(clean_tess, vision_attempt, is_verified_clean=True)
        self.assertEqual(out["decision"], "keep_tesseract_verified")
        self.assertFalse(out["needs_confirmation"])
        self.assertEqual(out["merged"]["question_text"], "Original verified stem.")

        # Empty OCR + empty Vision
        empty_tess = {"question_id": "?1-1", "page_number": 1, "recognition_status": "Không đọc được số câu", "question_text": "", "options": {}}
        empty_vis = {"question_number": None, "question_text": "", "options": {}, "underlined_spans": [], "unreadable_regions": []}
        out = merge_tesseract_and_vision(empty_tess, empty_vis)
        self.assertEqual(out["decision"], "reject_vision_empty")
        self.assertTrue(out["needs_confirmation"])

        # Missing option D
        incomplete_vis = {
            "question_number": "11",
            "question_text": "Stem text",
            "options": {"A": "a", "B": "b", "C": "c"},
            "underlined_spans": [],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(
            {"question_id": "11", "page_number": 2, "recognition_status": "Thiếu đề hoặc lựa chọn", "question_text": "Stem", "options": {}},
            incomplete_vis,
        )
        self.assertEqual(out["decision"], "reject_vision_incomplete_options")
        self.assertTrue(out["needs_confirmation"])

    def test_merge_underlined_span_and_unreadable_and_conflict(self):
        q25 = {
            "question_id": "25",
            "page_number": 3,
            "recognition_status": "Chưa xác nhận",
            "question_text": "The word their in paragraph 2 refers to ____.",
            "options": {"A": "planting plans", "B": "fields", "C": "farmers", "D": "Seeding machines"},
        }
        # Missing underlined_spans when required -> require confirmation
        vis_no_under = {
            "question_number": "25",
            "question_text": q25["question_text"],
            "options": q25["options"],
            "underlined_spans": [],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(q25, vis_no_under, requires_underlined_span=True)
        self.assertEqual(out["decision"], "require_confirmation_missing_underlined_spans")
        self.assertTrue(out["needs_confirmation"])

        # Present underlined_spans -> accept
        vis_with_under = {
            **vis_no_under,
            "underlined_spans": [{"text": "their", "occurrence": 2, "context": "adjust their rate"}],
        }
        out = merge_tesseract_and_vision(q25, vis_with_under, requires_underlined_span=True)
        self.assertEqual(out["decision"], "accept_vision")
        self.assertFalse(out["needs_confirmation"])
        self.assertEqual(out["merged"]["underlined_spans"][0]["occurrence"], 2)

        # Unreadable region -> require confirmation
        vis_unread = {
            **vis_no_under,
            "unreadable_regions": ["First letter of option A is obscured"],
        }
        out = merge_tesseract_and_vision(
            {**q25, "recognition_status": "Thứ tự lựa chọn chưa rõ"},
            vis_unread,
        )
        self.assertEqual(out["decision"], "require_confirmation_unreadable")
        self.assertTrue(out["needs_confirmation"])

        # Question number conflict -> require confirmation
        vis_wrong_id = {**vis_no_under, "question_number": "99"}
        out = merge_tesseract_and_vision(q25, vis_wrong_id)
        self.assertEqual(out["decision"], "conflict_question_number")
        self.assertTrue(out["needs_confirmation"])

    def test_transport_budget_and_error_handling_no_retry(self):
        cfg = LLMConfig("vilao", "https://api.vilao.ai/v1", "gpt-6.1-sol", "fake-key")
        img, _ = build_synthetic_probe_image("UNIT-999")
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "log.jsonl"
            client = VisionClient(config=cfg, max_posts=2, log_path=log_path)

            # 1) ConnectionError -> counted once, no retry, logged
            with patch.object(requests.adapters.HTTPAdapter, "send", side_effect=requests.ConnectionError("net")):
                rec = client.transcribe_images([(1, img)], label="err_net", user_instruction="Read.")
            self.assertEqual(client.post_count, 1)
            self.assertEqual(rec["error"], "request_exception:ConnectionError")

            # 2) HTTP 423 -> fatal error raised, counted once
            fake_resp = requests.Response()
            fake_resp.status_code = 423
            fake_resp._content = b'{"error":"billing"}'
            with patch.object(requests.adapters.HTTPAdapter, "send", return_value=fake_resp):
                with self.assertRaises(FatalVisionAPIError):
                    client.transcribe_images([(1, img)], label="err_423", user_instruction="Read.")
            self.assertEqual(client.post_count, 2)

            # 3) Budget exceeded on 3rd POST before network is touched
            with self.assertRaises(BudgetExceededError):
                client.transcribe_images([(1, img)], label="over_budget", user_instruction="Read.")
            self.assertEqual(client.post_count, 2)

    def test_cost_estimator_and_jpeg_encoding(self):
        self.assertEqual(estimate_cost_vnd(1000, 200), 9.0)
        self.assertGreater(estimate_cost_vnd(10000, 1000), 9.0)
        img, _ = build_synthetic_probe_image("ENC-1")
        url, dims, nbytes = encode_image_data_url(img, fmt="JPEG")
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        self.assertEqual(dims, (980, 420))
        self.assertGreater(nbytes, 1000)

    def test_adaptive_image_compression_and_payload_measurement(self):
        img, _ = build_synthetic_probe_image("ADAPT-888")
        url, meta = optimize_image_for_vision(img, max_bytes=30_000, fmt="JPEG")
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        self.assertLessEqual(meta["encoded_bytes"], 30_000)
        self.assertGreater(meta["base64_bytes"], meta["encoded_bytes"])
        self.assertTrue(meta["clarity_ok"])

    def test_numeric_consistency_repeated_digits_leading_zero_and_structured_tokens(self):
        # Repeated digits (Q10 case: 0123888888 vs 012388888)
        ok, errs = check_numeric_consistency("Call 0123888888 now", "Call 012388888 now")
        self.assertFalse(ok)
        self.assertEqual(errs[0]["kind"], "long_digits")

        # Leading zero preservation (0045 vs 45)
        ok, errs = check_numeric_consistency("Order 004512 costs $99 at 08:30 AM (15%)", "Order 4512 costs $99 at 08:30 AM (15%)")
        self.assertFalse(ok)
        self.assertEqual(errs[0]["kind"], "long_digits")

        # Exact match across currency, percent, time, email, phone
        text = "Email help@toeic.test or call 0123888888 before 09:30 am for $6000 (20% off) on 12/31/2025."
        ok, errs = check_numeric_consistency(text, text)
        self.assertTrue(ok)
        self.assertEqual(errs, [])

    def test_hybrid_merge_blocks_false_ready_on_numeric_mismatch_and_short_underlined_sentence(self):
        # 1) Numeric mismatch on Q10 must NOT be READY
        q10_tess = {
            "question_id": "10",
            "page_number": 1,
            "recognition_status": "Cần đối chiếu ký hiệu",
            "question_text": "Expires December 31\". Call 0123888888.",
            "options": {"A": "d-a-c-b-e", "B": "b-d-a-c-e", "C": "c-a-d-b-e", "D": "a-c-d-b-e"},
        }
        q10_vis = {
            "question_number": "10",
            "question_text": "Expires December 31st. Call 012388888.",
            "options": q10_tess["options"],
            "underlined_spans": [],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(q10_tess, q10_vis)
        self.assertEqual(out["status"], STATUS_NEEDS_CONFIRMATION)
        self.assertTrue(out["needs_confirmation"])
        self.assertEqual(out["decision"], "require_confirmation_numeric_mismatch")

        # 2) Short 2-word underlined phrase for an 'underlined sentence' question must NOT be READY (Q37 False READY guard)
        q37_tess = {
            "question_id": "37",
            "page_number": 4,
            "recognition_status": "Cần đối chiếu câu gạch chân",
            "question_text": "Which of the following best paraphrases the underlined sentence in paragraph 4?",
            "options": {"A": "opt a", "B": "opt b", "C": "opt c", "D": "opt d"},
        }
        q37_vis = {
            "question_number": "37",
            "question_text": q37_tess["question_text"],
            "options": q37_tess["options"],
            "underlined_spans": [{"text": "the practice", "occurrence": 1, "context": "but the practice has exploded"}],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(q37_tess, q37_vis, requires_underlined_span=True)
        self.assertEqual(out["status"], STATUS_NEEDS_CONFIRMATION)
        self.assertTrue(out["needs_confirmation"])
        self.assertEqual(out["decision"], "require_confirmation_span_not_complete_sentence")

        # 3) Processing error vs Unreadable status distinction
        err_out = merge_tesseract_and_vision(q10_tess, None, vision_validation_errors=["request_exception:ConnectionError"])
        self.assertEqual(err_out["status"], STATUS_PROCESSING_ERROR)
        unr_out = merge_tesseract_and_vision(q10_tess, None, vision_validation_errors=["clarity_failed:image_too_blurry"])
        self.assertEqual(unr_out["status"], STATUS_UNREADABLE)

    def test_paragraph_segmentation_and_short_underlined_sentences(self):
        # Wrapped line with slight x-jitter after non-terminal word must NOT split paragraph
        lines = [
            (1, "First paragraph line one continues", (40, 100, 520, 112)),
            (1, "with slight scan jitter here.", (52, 115, 320, 127)),
            (1, "Second paragraph starts cleanly here.", (55, 132, 510, 144)),
        ]
        paras = segment_passage_paragraphs(lines)
        self.assertEqual(len(paras), 2)
        self.assertEqual(len(paras[0]), 2)
        self.assertEqual(len(paras[1]), 1)

        # Short 3-word complete sentence is accepted for 'underlined sentence'
        ok, reason = validate_underlined_spans(
            "Which best paraphrases the underlined sentence in paragraph 1?",
            [{"text": "Time flies fast.", "occurrence": 1, "context": "Time flies fast."}],
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

        # Bare lowercase phrase without sentence boundary is rejected
        ok, reason = validate_underlined_spans(
            "Which best paraphrases the underlined sentence in paragraph 1?",
            [{"text": "in the modern corporate world", "occurrence": 1, "context": "in the modern corporate world"}],
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "span_not_complete_sentence")

    def test_session_cache_isolation_and_manual_edit_preservation(self):
        cache = SessionVisionCache()
        k1 = make_vision_cache_key("hashA", [(1, (10.0, 20.0, 300.0, 100.0))], "gpt-6.1-sol")
        k2 = make_vision_cache_key("hashB", [(1, (10.0, 20.0, 300.0, 100.0))], "gpt-6.1-sol")
        k3 = make_vision_cache_key("hashA", [(1, (10.0, 20.0, 300.0, 100.0))], "other-model")
        self.assertNotEqual(k1, k2)
        self.assertNotEqual(k1, k3)

        cache.put(k1, {"status": STATUS_READY})
        self.assertIsNotNone(cache.get(k1))
        self.assertIsNone(cache.get(k2))
        cache.clear_for_file("hashA")
        self.assertIsNone(cache.get(k1))

        # Manual edit preservation
        from worksheets import Question
        q = Question("11", "User edited stem", {"A": "a", "B": "b", "C": "c", "D": "d"}, "", None, 2, 2, "Cần đối chiếu chữ OCR")
        hyb = {
            "status": STATUS_READY,
            "merged": {"question_id": "11", "question_text": "Vision stem", "options": {"A": "x", "B": "y", "C": "z", "D": "w"}},
        }
        changed = apply_vision_to_question(q, hyb, manually_edited=True)
        self.assertFalse(changed)
        self.assertEqual(q.question_text, "User edited stem")

        # Without manual edit, READY result updates question and signals solver invalidation
        changed = apply_vision_to_question(q, hyb, manually_edited=False)
        self.assertTrue(changed)
        self.assertEqual(q.question_text, "Vision stem")
        self.assertEqual(q.recognition_status, "Chưa xác nhận")

    def test_p0_repeated_word_false_ready_guard(self):
        # Passage has 'their' twice; Vision omitting occurrence or giving trivial context must NOT be READY
        passage = "Farmers map their fields. Seeding machines change their rate on the fly."
        q_tess = {
            "question_id": "25",
            "page_number": 3,
            "recognition_status": "Chưa xác nhận",
            "question_text": "The word their in paragraph 2 refers to ____.",
            "options": {"A": "planting plans", "B": "fields", "C": "farmers", "D": "Seeding machines"},
            "passage": passage,
        }
        vis_ambiguous = {
            "question_number": "25",
            "question_text": q_tess["question_text"],
            "options": q_tess["options"],
            "underlined_spans": [{"text": "their", "occurrence": None, "context": "their"}],
            "unreadable_regions": [],
        }
        out = merge_tesseract_and_vision(q_tess, vis_ambiguous, requires_underlined_span=True)
        self.assertEqual(out["status"], STATUS_NEEDS_CONFIRMATION)
        self.assertTrue(out["needs_confirmation"])

        # With explicit occurrence=2 and >=3-word passage context -> READY
        vis_exact = {
            **vis_ambiguous,
            "underlined_spans": [{"text": "their", "occurrence": 2, "context": "Seeding machines change their rate"}],
        }
        out = merge_tesseract_and_vision(q_tess, vis_exact, requires_underlined_span=True)
        self.assertEqual(out["status"], STATUS_READY)
        self.assertFalse(out["needs_confirmation"])

    def test_resumable_solver_evaluator_checkpoint_and_resume_skips_completed_group(self):
        from evaluation.solver_acceptance import evaluate_checkpoints_offline, run_resumable_solver
        from retriever import Retriever
        from solver import Sheet
        from worksheets import Question

        qs = [
            Question(str(i), f"Question {i} stem ____.", {"A": "a", "B": "b", "C": "c", "D": "d"}, "", None, 1, 1, "Chưa xác nhận")
            for i in range(1, 5)
        ]
        sheet = Sheet("mock.pdf", qs, {}, {})
        retriever = Retriever([])
        calls = []

        def fake_post(url, *args, **kwargs):
            calls.append(len(calls) + 1)
            # Fail on 2nd group during first run to simulate interruption
            if len(calls) == 2:
                raise requests.ConnectionError("simulated interrupt")
            resp = requests.Response()
            resp.status_code = 200
            # Return answers for whichever group is requested (1-3 on call 1, 4 on call 3)
            if len(calls) == 1:
                items = [{"id": str(i), "key": "A", "selected_text": "a", "explanation": "ok", "review": "Ôn ngữ pháp", "quote": "", "category": "Ngữ pháp"} for i in (1, 2, 3)]
            else:
                items = [{"id": "4", "key": "B", "selected_text": "b", "explanation": "ok", "review": "Ôn ngữ pháp", "quote": "", "category": "Ngữ pháp"}]
            resp._content = json.dumps({
                "choices": [{"message": {"content": json.dumps({"answers": items})}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            }).encode("utf-8")
            return resp

        import os
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"LLM_PROVIDER": "vilao", "VILAO_API_KEY": "mock-key", "VILAO_MODEL": "gpt-6.1-sol"}
        ):
            cp = Path(tmp) / "cp.jsonl"
            log = Path(tmp) / "api.jsonl"
            # Run 1: Group 1 (Q1-3) succeeds and checkpoints; Group 2 (Q4) fails
            sol1, cps1 = run_resumable_solver(sheet, "Giải toàn bộ đề", retriever, checkpoint_path=cp, api_log_path=log, post_fn=fake_post)
            self.assertEqual(len(sol1.grades), 3)
            self.assertTrue(bool(sol1.error))
            self.assertEqual(len(cps1), 1)

            # Run 2 (resume): Group 1 is skipped; only Group 2 (Q4) is sent!
            sol2, cps2 = run_resumable_solver(sheet, "Giải toàn bộ đề", retriever, checkpoint_path=cp, api_log_path=log, post_fn=fake_post)
            self.assertEqual(len(sol2.grades), 4)
            self.assertEqual(sol2.error, "")
            self.assertEqual(len(calls), 3)  # 1 (group1) + 1 (failed group2) + 1 (resumed group2)

            # Offline re-scoring (0 POSTs)
            scored = evaluate_checkpoints_offline(cps2, {"1": "A", "2": "A", "3": "A", "4": "B"})
            self.assertEqual(scored["solved_count"], 4)
            self.assertEqual(scored["correct_on_keyed"], 4)

    def test_checked_grade_normalization_and_meaning_preserving_counterexamples(self):
        from grading import ambiguous_reference, normalize_for_match, quote_matches_source
        from worksheets import Question

        # Harmless typography/OCR variants MUST match
        self.assertEqual(normalize_for_match("b-—c-—a"), normalize_for_match("b - c - a"))
        self.assertEqual(normalize_for_match("money’s (6)____"), normalize_for_match("money's (6) ____"))
        self.assertTrue(
            quote_matches_source(
                "Managing your finances properly is essential... (1) ____ , many people struggle",
                "Managing your finances properly is essential for a stable life. (1)____, many people struggle with budgeting.",
            )
        )

        # Meaning-changing counter-examples MUST NOT match
        for a, b in [
            ("15%", "50%"),
            ("before Friday", "by Friday"),
            ("can apply", "cannot apply"),
            ("increase sales", "decrease sales"),
            ("in 2025", "in 2026"),
            ("0123888888", "012388888"),
            ("only on Monday", "only on Tuesday"),
        ]:
            self.assertNotEqual(normalize_for_match(a), normalize_for_match(b))

        # Q25 Vision underline metadata propagation disambiguates ambiguous_reference
        q25 = Question(
            "25",
            "The word their in paragraph 2 refers to ____.",
            {"A": "planting plans", "B": "fields", "C": "farmers", "D": "Seeding machines"},
            "Farmers map their fields. Seeding machines change their rate on the fly.",
            None,
            3,
            3,
            "Chưa xác nhận",
        )
        self.assertTrue(ambiguous_reference(q25))
        hyb = {
            "status": STATUS_READY,
            "merged": {
                "question_id": "25",
                "question_text": q25.question_text,
                "options": q25.options,
                "underlined_spans": [{"text": "their", "occurrence": 2, "context": "Seeding machines change their rate on the fly"}],
            },
        }
        apply_vision_to_question(q25, hyb, manually_edited=False)
        self.assertFalse(ambiguous_reference(q25))

    def test_v124_passage_grouping_and_bounded_concurrency_preserves_order(self):
        from retriever import Retriever
        from solver import groups, solve_questions
        from worksheets import Question

        # 6 questions across 2 passages (3 on P1, 3 on P2)
        qs = [
            Question(str(i), f"Stem {i} ____.", {"A": "a", "B": "b", "C": "c", "D": "d"}, "Passage 1 text.", None, 1, 1, "Chưa xác nhận", passage_by_page={1: "Passage 1 text."})
            for i in range(1, 4)
        ] + [
            Question(str(i), f"Stem {i} ____.", {"A": "a", "B": "b", "C": "c", "D": "d"}, "Passage 2 text.", None, 2, 2, "Chưa xác nhận", passage_by_page={2: "Passage 2 text."})
            for i in range(4, 7)
        ]
        items = [(q, None) for q in qs]
        g3 = list(groups(items, "Giải toàn bộ đề", max_group=3))
        self.assertEqual([len(b) for b in g3], [3, 3])

        # Test bounded concurrency (max_workers=2) + on_batch progressive callback + order preservation
        from grading import Grade
        seen_progress = []

        def fake_propose(batch, name, retriever, cfg, request):
            return [
                Grade(q, "A", "AI đề xuất", "Chưa thể chấm", explanation="ok", category="Ngữ pháp", review="r", processed=True)
                for q, _ in batch
            ]

        with patch("solver.propose_group", side_effect=fake_propose), patch("solver.get_config", return_value=LLMConfig("vilao", "http://x", "gpt-6.1-sol", "k")):
            grades, err = solve_questions(
                items, "test.pdf", Retriever([]), True,
                request="Giải toàn bộ đề", max_workers=2,
                on_batch=lambda done, b, t: seen_progress.append((len(done), b, t)),
            )
        self.assertEqual(err, "")
        self.assertEqual([g.question.question_id for g in grades], ["1", "2", "3", "4", "5", "6"])
        self.assertEqual(len(seen_progress), 2)
        self.assertEqual(seen_progress[-1][0], 6)


if __name__ == "__main__":
    unittest.main()
