"""Run with python -m evaluation.measure_documents from the repository root."""

import json
import re
from time import perf_counter

from evaluation.document_fixtures import EXPECTED_FIELDS, fixtures
from worksheets import extract_pages, parse_questions


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def edits(reference, actual):
    row = list(range(len(actual) + 1))
    for i, word in enumerate(reference, 1):
        updated = [i]
        for j, other in enumerate(actual, 1):
            updated.append(min(updated[-1] + 1, row[j] + 1, row[j-1] + (word != other)))
        row = updated
    return row[-1]


def measure():
    results = []
    for name, data, expected, ids in fixtures():
        started = perf_counter()
        pages = extract_pages(name, data)
        elapsed = perf_counter() - started
        questions = parse_questions(pages)
        if len(pages) != len(expected):
            raise ValueError(f"Page count mismatch: {name}")
        reference = [tokens(text) for text in expected]
        errors = [edits(ref, tokens(page.text)) for ref, page in zip(reference, pages)]
        complete = [q.question_id for q in questions if q.question_text and all(q.options.get(k) for k in "ABCD")]
        exact = []
        for question in questions:
            fields = (question.question_text, *(question.options.get(k) for k in "ABCD"))
            if fields == EXPECTED_FIELDS.get(question.question_id):
                exact.append(question.question_id)
        results.append(dict(name=name, seconds=round(elapsed, 3), methods=[p.method for p in pages],
                            words=[len(r) for r in reference], errors=errors,
                            expected=ids, detected=[q.question_id for q in questions], complete=complete, exact_fields=exact,
                            answer_candidates=[q.student_answer for q in questions]))
    return results


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
