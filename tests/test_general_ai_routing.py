"""Regression tests for General English AI Tutor Intelligent Routing (V1.4C, 0 network)."""
import unittest

import rag


class TestGeneralAIRouting(unittest.TestCase):
    def test_general_english_tasks_route_to_exercise_not_source(self):
        cases = [
            "Viết email tiếng Anh xin nghỉ phép 1 ngày vào thứ Sáu.",
            "Sửa email này cho lịch sự hơn: Hey send me the report now.",
            "Paraphrase câu sau theo văn phong trang trọng hơn.",
            "Thành ngữ 'break the ice' nghĩa là gì và dùng trong giao tiếp thế nào?",
            "Cách phát âm đuôi -ed (/t/, /d/, /ɪd/) trong tiếng Anh?",
            "Dịch câu sau sang tiếng Việt: Please let me know.",
            "Phân tích cấu trúc câu: The list of vendors is on the desk.",
            "Tại sao nói a university mà lại nói an hour?",
        ]
        for q in cases:
            self.assertEqual(rag.task_kind(q, []), "exercise", msg=f"Wrongly routed: {q}")

    def test_source_and_missing_data_still_refuse_safely(self):
        self.assertEqual(rag.task_kind("Theo tài liệu, lệ phí thi là bao nhiêu?", []), "source")
        self.assertEqual(rag.task_kind("Theo trang 2 của PDF, Part 5 kiểm tra gì?", []), "source")
        self.assertEqual(rag.task_kind("Theo đoạn văn trên, tác giả đề xuất gì?", []), "passage")
        self.assertEqual(rag.task_kind("Trong bài nghe này, người nói muốn làm gì?", []), "audio")


if __name__ == "__main__":
    unittest.main()
