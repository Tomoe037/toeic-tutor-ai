"""Run from the project root with python -m evaluation.replay_tutor. No API keys needed."""

import json
from pathlib import Path
from unittest.mock import patch

from rag import NO_ANSWER, answer_from_hits, tutor_hits
from retriever import Retriever, SearchHit, load_directory


HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8-sig"))


def restore_hits(row, chunks):
    """Resolve the recorded prefixes. Never guess if the corpus has changed."""
    hits = []
    for name, score, prefix in row["hits"]:
        matches = [c for c in chunks if c.filename == name and c.text.startswith(prefix)]
        if len(matches) != 1:
            raise ValueError(f"Case {row['id']}: cannot uniquely resolve {name}")
        hits.append(SearchHit(matches[0], score))
    return hits


def replay():
    cases = read("tutor-cases.json") + read("tutor-independent.json")
    results = read("tutor-v12-results.json")
    index = Retriever(load_directory(HERE.parent / "data"))
    rows = []
    with patch("requests.sessions.Session.request", side_effect=AssertionError("Offline only")):
        for phase, records in results.items():
            history = []
            for row in records:
                number = row["id"]
                if len(cases[number - 1]) == 2:
                    history = []
                hits = restore_hits(row, index.chunks)
                raw = row.get("raw", row["text"])
                # Only replay the recorded response against its original source IDs.
                with patch("rag.chat", return_value=raw) as model:
                    answer = answer_from_hits(row["q"], hits, None, history)
                if model.call_count > 1:
                    raise AssertionError("Unexpected second call")
                record = dict(phase=phase, id=number, recorded_post=row["post"],
                              replay_calls=model.call_count, same_text=answer.text == row["text"],
                              same_sources=answer.cited_ids == row["ids"],
                              fallback=answer.text == NO_ANSWER)
                if number in (1, 3, 12, 13):
                    fresh = tutor_hits(row["q"], index, history)
                    record["current_context"] = [hit.chunk.heading for hit in fresh]
                rows.append(record)
                if answer.text != NO_ANSWER:
                    history.append((row["q"], answer))
    return rows


if __name__ == "__main__":
    print(json.dumps(replay(), ensure_ascii=False, indent=2))
