import unittest
from dataclasses import replace
from unittest.mock import patch

from grading import BLANK, checked_grade, score, score_line
from solver import Sheet, intent, run_solver, student_choices
from worksheets import Question


def exercise(number, student="A"):
    return Question(str(number), "It works ___.", dict(A="well", B="good", C="better", D="best"),
                    "", student, 1, 1, "Đã xác nhận")


class DocumentAcceptance(unittest.TestCase):
    def test_answer_formats(self):
        for text in ("1A 2B 3C 4D", "1.A, 2.B, 3.C, 4.D", "Câu 1 A\nCâu 2 B\nCâu 3 C\nCâu 4 D"):
            self.assertEqual(intent(text), "grade")
            self.assertEqual(student_choices(text), dict(zip("1234", "ABCD")))
        self.assertEqual(student_choices("1A 1B 2Z 3-"), {"1": None, "2": None, "3": BLANK})
        self.assertFalse(student_choices("Đáp án chuẩn 1A 2B"))

    def test_grading_matrix(self):
        incomplete = replace(exercise(5), options={"A": "yes"})
        grades = [score(exercise(1), "A"), score(exercise(2), "B"), score(exercise(3, BLANK), "B"),
                  score(exercise(4, "E"), "D"), score(incomplete, "A"), score(exercise(6)),
                  score(exercise(7), suggested="A"), score(replace(exercise(8), recognition_status="Chưa xác nhận"), "A")]
        self.assertEqual([g.state for g in grades], ["Đúng", "Sai", BLANK] + ["Chưa thể chấm"] * 5)
        self.assertIn("1/3", score_line(grades))

    def test_inconsistent_option(self):
        result = checked_grade(exercise(1), None, {"selected_text": "good", "key": "A"}, {}, [])
        self.assertIsNone(result.key)
        self.assertIn("chưa khớp", result.reason)

    @patch("grading.chat")
    def test_unknown_and_missing(self, chat):
        sheet = Sheet("test", [exercise(1)], {"2": "Cần kiểm tra"})
        for request in ("Giải câu 2", "Giải câu 99"):
            self.assertTrue(run_solver(sheet, request, None).issues)
        chat.assert_not_called()

    @patch("grading.chat", return_value="Bản dịch")
    def test_translate_single_exercise(self, chat):
        sheet = Sheet("test", [exercise(5), exercise(6)])
        result = run_solver(sheet, "Dịch câu 5", None)
        self.assertEqual(len(result.notes), 1)
        content = chat.call_args.args[0][-1]["content"]
        self.assertIn("5. It works", content)
        self.assertNotIn("6. It works", content)

    def test_repeated_reference(self):
        q = replace(exercise(7), question_text="The word its in paragraph 1 refers to ___.",
                    passage="The bird fed its young. The cat shook its tail.")
        self.assertIn("nhiều lần", score(q, "A").reason)
        self.assertEqual(score(replace(q, passage="The cat shook its tail."), "A").state, "Đúng")
