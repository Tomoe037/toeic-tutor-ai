"""Offline top-three retrieval evaluation. Run python -m evaluation.measure_phase_d."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from rag import tutor_hits
from retriever import Retriever, load_directory


HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "tutor-phase-d-queries.json"


def score(query, hit):
    chunk = hit.chunk
    heading = chunk.heading or ""
    section = f"{chunk.filename[:2]}|{heading}"
    prefix = query["new_heading_prefix"]
    relevant = section in query["sources"] or bool(
        prefix and chunk.filename[:2] in {"16", "17", "18", "19", "20"}
        and heading.casefold().startswith(prefix)
    )
    return dict(section=section, page=chunk.page, score=round(hit.score, 5), relevant=relevant)


def summarize(rows):
    positive = [r for r in rows if r["topic"] != "none"]
    negative = [r for r in rows if r["topic"] == "none"]
    hits = [h for r in rows for h in r["hits"]]
    return dict(queries=len(rows), positive=len(positive),
                top1=sum(r["rank"] == 1 for r in positive),
                top3=sum(bool(r["rank"]) for r in positive),
                mrr3=round(sum(1 / r["rank"] for r in positive if r["rank"]) / len(positive), 5),
                irrelevant=sum(not h["relevant"] for h in hits), returned=len(hits),
                unsupported=len(negative), false_sources=sum(bool(r["hits"]) for r in negative),
                topic_counts={t: [sum(bool(r["rank"]) for r in positive if r["topic"] == t),
                                  sum(r["topic"] == t for r in positive)]
                              for t in sorted({r["topic"] for r in positive})})


def measure():
    chunks = load_directory(HERE.parent / "data")
    index = Retriever(chunks)
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8-sig"))
    result = dict(files=dict(Counter(c.filename for c in chunks)), chunks=len(chunks),
                  question_sha256=hashlib.sha256(QUESTIONS.read_bytes()).hexdigest())
    for mode in ("tutor", "lookup"):
        rows = []
        for question in questions:
            q = question["query"]
            found = tutor_hits(q, index, []) if mode == "tutor" else index.search(q)
            hits = [score(question, hit) for hit in found[:3]]
            rank = next((i for i, h in enumerate(hits, 1) if h["relevant"]), None)
            rows.append(dict(id=question["id"], split=question["split"], topic=question["topic"],
                             hits=hits, rank=rank))
        result[mode] = dict(rows=rows, overall=summarize(rows))
        for split in ("dev", "blind"):
            result[mode][split] = summarize([r for r in rows if r["split"] == split])
    return result


if __name__ == "__main__":
    print(json.dumps(measure(), ensure_ascii=False, indent=2))
