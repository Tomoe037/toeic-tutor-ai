import unittest

from grading import missing_context
from page_layout import Word, grid, reading_order, from_tsv
from worksheet_ui import edited_page
from worksheets import Page, UNKNOWN, parse_questions


class LayoutTests(unittest.TestCase):
    def test_tsv(self):
        w, = from_tsv("5\t1\t3\t2\t4\t1\t20\t30\t10\t5\t83.5\tword", .5, .5)
        self.assertEqual((w.x, w.bottom, w.confidence, w.line), (10, 17.5, 83.5, ("3", "2", "4")))

    def test_four_cells(self):
        row = [Word(i*80+j*12, 0, i*80+j*12+9, 9, value)
               for i, label in enumerate(["A.", "8.", "C.", "D."])
               for j, value in enumerate([label, str(i)])]
        self.assertEqual(grid(row), "A. 0 B. 1 C. 2 D. 3")
        self.assertIsNone(grid(row[:-1]))
        row[2].text = "A."
        self.assertIsNone(grid(row))

    def test_columns(self):
        words = [Word(x, y, x+16, y+9, t, line=(y,))
                 for x, y, t in [(20, 0, "1."), (310, 0, "3."), (20, 25, "2.")]]
        self.assertEqual([r[0].text for r in reading_order(words, 600)], ["1.", "2.", "3."])

    def test_unchanged_lines_remain_flagged(self):
        meta = dict(box=(1, 2, 3, 4), confidence=92, unknown=["gl1tch"])
        page = Page(1, "Header\n1. gl1tch A. one B. two C. three D. four", "OCR",
                    lines=[meta, meta])
        q, = parse_questions([edited_page(page, page.text.replace("Header", "Title"))])
        self.assertTrue(missing_context(q))
        self.assertEqual(q.regions[1], meta["box"])

    def test_continuation(self):
        q, = parse_questions([Page(1, "Question 8. Test A. one B. two", "OCR"),
                               Page(2, "Question 8. continued\nC. three D. four", "OCR")])
        self.assertEqual((q.page_number, q.end_page, q.recognition_status), (1, 2, UNKNOWN))

    def test_unclear_number(self):
        q, = parse_questions([Page(2, "Question ?. Test A. one B. two C. three D. four", "OCR")])
        self.assertTrue(q.question_id.startswith("?"))
        self.assertTrue(missing_context(q))

    def test_missing_blank(self):
        q, = parse_questions([Page(1, "Part 6\nRead the passage\nNo marker\n2. A. one B. two C. three D. four", "OCR")])
        self.assertTrue(missing_context(q))
