"""Measure the independent demo dataset and the unit suite with network blocked."""

import argparse
import io
import json
import sys
import unittest
from collections import Counter
from hashlib import sha256
from ipaddress import ip_address
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from evaluation.run import HERE, evaluate_retrieval, normalize, write_json
from retriever import Retriever, load_directory, tokenize


ROOT = HERE.parent
NEW_DOCUMENTS = (
    "05-ngu-phap-toeic.md", "06-tu-vung-toeic.md", "07-listening-toeic.md",
    "08-reading-toeic.md", "09-cac-tu-de-nham.txt",
)
PREVIOUS_EVALUATION = (
    "questions.json", "retrieval-baseline.json", "retrieval-final.json", "live.json", "report.md", "run.py",
)


def inspect_default_sources():
    loaded = []

    def capture_load(directory):
        chunks = load_directory(directory)
        loaded.extend(chunks)
        return chunks

    with patch("retriever.load_directory", side_effect=capture_load) as loader:
        app = AppTest.from_file(str(ROOT / "app.py")).run()
    loader.assert_called_once_with(ROOT / "data")
    if app.exception:
        raise RuntimeError("Streamlit raised an exception when loading the default documents.")

    counts = Counter(chunk.filename for chunk in loaded)
    # Report the inventory captured from the loader. The learner sidebar omits document counts.
    caption = f"{len(counts)} tài liệu · {len(loaded)} đoạn văn bản"
    return loaded, {
        "caption": caption,
        "chunk_counts": dict(sorted(counts.items())),
        "new_files_indexed": [name for name in NEW_DOCUMENTS if counts[name]],
        "new_files_missing": [name for name in NEW_DOCUMENTS if not counts[name]],
    }


def evaluate(cases, retriever):
    results = evaluate_retrieval(cases, retriever)
    for row in results["cases"]:
        has_answer = row["source"] is not None
        expected = set(row["evidence"])
        query_terms = set(tokenize(row["question"]))
        hits = retriever.search(row["question"])
        for rank, (record, hit) in enumerate(zip(row["hits"], hits), start=1):
            record["rank"] = rank
            record["text"] = hit.chunk.text
            record["matching_query_terms"] = sorted(query_terms.intersection(tokenize(hit.chunk.text)))
            record["intentional_overlap_found"] = [phrase for phrase in row.get("intentional_overlap", [])
                                                   if normalize(phrase) in normalize(hit.chunk.text)]
            if not has_answer:
                record["evidence_status"] = "keyword_only_no_answer"
            elif set(record["evidence_found"]) == expected:
                record["evidence_status"] = "full"
            elif record["evidence_found"]:
                record["evidence_status"] = "partial"
            else:
                record["evidence_status"] = "no_registered_evidence"
        row["full_evidence_at_1"] = bool(row["hits"] and row["hits"][0]["evidence_status"] == "full") if has_answer else None

    rows = results["cases"]
    results["metrics"].update({
        "full_evidence_at_1": sum(row["full_evidence_at_1"] is True for row in rows),
        "negative_keyword_hits": sum(len(row["hits"]) for row in rows if row["source"] is None),
        "positive_hits_without_registered_evidence": sum(
            hit["evidence_status"] == "no_registered_evidence"
            for row in rows if row["source"] is not None for hit in row["hits"]
        ),
    })
    return results


def run_unit_tests():
    log = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    return {
        "tests_run": result.testsRun,
        "failure_count": len(result.failures),
        "error_count": len(result.errors),
        "skipped_count": len(result.skipped),
        "successful": result.wasSuccessful(),
        "log": log.getvalue(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=lambda value: HERE / value, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output file to preserve the first measurement.")

    attempts = []

    def deny_network(event, event_args):
        if event not in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            return
        # Streamlit's Windows test event loop uses a local socket pair.
        if event == "socket.connect" and isinstance(event_args[1], tuple):
            try:
                if ip_address(event_args[1][0]).is_loopback:
                    return
            except ValueError:
                pass
        attempts.append(event)
        raise RuntimeError("External network is disabled during the offline demo evaluation.")

    sys.addaudithook(deny_network)
    questions = (HERE / "demo-questions.json").read_bytes()
    cases = json.loads(questions)
    chunks, inventory = inspect_default_sources()
    result = {
        "case_sha256": sha256(questions).hexdigest(),
        "previous_evaluation_sha256": {name: sha256((HERE / name).read_bytes()).hexdigest()
                                       for name in PREVIOUS_EVALUATION},
        "default_inventory": inventory,
        "retrieval": evaluate(cases, Retriever(chunks)),
        "unit_tests": run_unit_tests(),
        "live_llm": {"performed": False, "new_posts": 0, "blocked_network_events": attempts},
    }
    write_json(args.output, result)
    print(inventory)
    print(result["retrieval"]["metrics"])
    print({key: value for key, value in result["unit_tests"].items() if key != "log"})
    print(result["live_llm"])
    if attempts or not result["unit_tests"]["successful"] or inventory["new_files_missing"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
