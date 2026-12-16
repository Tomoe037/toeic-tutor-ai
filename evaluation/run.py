"""Run the frozen TOEIC benchmark locally, or explicitly opt in to Vilao calls."""

import argparse
import hashlib
import json
import re
import statistics
import unicodedata
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import llm
import rag
from retriever import Retriever, load_directory


HERE = Path(__file__).resolve().parent
MAX_POSTS = 8
LIVE_CASES = ("G03", "V01", "W01", "T02", "N02", "N04", "N06")


def normalize(text):
    plain = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return " " + " ".join(re.findall(r"[^\W_]+", plain)) + " "


def hit_record(hit, case, include_text=False):
    chunk = hit.chunk
    source = {"file": chunk.filename, "page": chunk.page}
    passage = normalize(chunk.text)
    matched = [phrase for phrase in case["evidence"] if source == case["source"] and normalize(phrase) in passage]
    record = {"source": source, "score": round(hit.score, 6), "evidence_found": matched}
    record["text" if include_text else "excerpt"] = chunk.text if include_text else chunk.text[:160]
    return record


def evaluate_retrieval(cases, retriever):
    rows = []
    for case in cases:
        start = perf_counter()
        hits = retriever.search(case["question"])
        elapsed_ms = (perf_counter() - start) * 1000
        records = [hit_record(hit, case) for hit in hits]
        found = {phrase for hit in records for phrase in hit["evidence_found"]}
        expected = case["source"]
        source_at_1 = bool(records and records[0]["source"] == expected)
        source_at_3 = any(hit["source"] == expected for hit in records)
        missing = [phrase for phrase in case["evidence"] if phrase not in found]
        passed = source_at_3 and not missing if expected else not hits
        rows.append({
            **case, "latency_ms": round(elapsed_ms, 4), "hits": records,
            "source_at_1": source_at_1 if expected else None,
            "source_at_3": source_at_3 if expected else None,
            "missing_evidence": missing, "status": "PASS" if passed else "FAIL",
        })
    positive = [row for row in rows if row["source"]]
    negative = [row for row in rows if not row["source"]]
    return {
        "metrics": {
            "positive_cases": len(positive), "negative_cases": len(negative),
            "source_at_1": sum(row["source_at_1"] for row in positive),
            "source_at_3": sum(row["source_at_3"] for row in positive),
            "full_evidence_at_3": sum(row["status"] == "PASS" for row in positive),
            "negative_without_hits": sum(row["status"] == "PASS" for row in negative),
            "median_latency_ms": statistics.median(row["latency_ms"] for row in rows),
        },
        "cases": rows,
    }


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def evaluate_live(cases, retriever, output, result, case_ids):
    config = llm.get_config()
    if (config.provider, config.base_url, config.model) != ("vilao", "https://api.vilao.ai/v1", "gpt-4o-mini") or not config.api_key:
        raise SystemExit("Cần cấu hình Vilao gpt-4o-mini tại endpoint mặc định và có API key.")

    actual_post = llm.requests.post
    actual_chat = rag.chat
    rows = result["cases"]
    requests_made = result["requests"]
    reserved = result.get("unrecorded_request_reserve", 0)
    completed = {row["id"] for row in rows}

    def safe(text):
        return text.replace(config.api_key, "[REDACTED]")

    for case_id in case_ids:
        if case_id in completed:
            continue
        case = cases[case_id]
        start = perf_counter()
        raw_answer = None

        def capture_post(*args, **kwargs):
            if len(requests_made) + reserved >= MAX_POSTS:
                raise RuntimeError("Đã đạt giới hạn POST của đợt đánh giá.")
            request = {"case_id": case_id, "http_status": None}
            requests_made.append(request)
            write_json(output, result)
            response = actual_post(*args, **kwargs)
            request["http_status"] = response.status_code
            return response

        def capture_chat(messages, settings):
            nonlocal raw_answer
            answer = actual_chat(messages, settings)
            raw_answer = safe(answer)
            return answer

        row = {**case, "status": "CHƯA CHẤM"}
        try:
            # Keep the separate benchmark cost predictable. The app still retries normally.
            with patch.object(llm, "MAX_RETRIES", 0), patch.object(llm.requests, "post", side_effect=capture_post), patch.object(rag, "chat", side_effect=capture_chat):
                answer = rag.ask(case["question"], retriever, config)
            row.update({
                "answer": safe(answer.text), "used_model": answer.used_model,
                "cited_ids": answer.cited_ids,
                "hits": [hit_record(hit, case, include_text=index in answer.cited_ids)
                         for index, hit in enumerate(answer.hits, 1)],
            })
        except (ValueError, RuntimeError) as error:
            row["error"] = safe(str(error))
        row["raw_model_answer"] = raw_answer
        row["latency_ms"] = round((perf_counter() - start) * 1000, 2)
        rows.append(row)
        write_json(output, result)
        print(case_id, "latency_ms", row["latency_ms"], "posts", len(requests_made), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("retrieval", "live"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", default=LIVE_CASES)
    parser.add_argument("--resume", action="store_true", help="Tiếp tục với sổ đếm POST đã lưu.")
    args = parser.parse_args()
    dataset = (HERE / "questions.json").read_bytes()
    cases = json.loads(dataset)
    retriever = Retriever(load_directory(HERE.parent / "data"))
    for case in cases:
        if not case["source"]:
            continue
        passages = [normalize(chunk.text) for chunk in retriever.chunks
                    if {"file": chunk.filename, "page": chunk.page} == case["source"]]
        if not all(any(normalize(phrase) in passage for passage in passages) for phrase in case["evidence"]):
            raise SystemExit(f"{case['id']} có dấu mốc không xuất hiện trong nguồn.")
    metadata = {"question_set_sha256": hashlib.sha256(dataset).hexdigest(), "chunk_count": len(retriever.chunks)}
    if args.mode == "retrieval":
        measured = evaluate_retrieval(cases, retriever)
        write_json(args.output, {**metadata, **measured})
        print(json.dumps(measured["metrics"], ensure_ascii=False))
    else:
        by_id = {case["id"]: case for case in cases}
        if (len(args.cases) > MAX_POSTS or len(args.cases) != len(set(args.cases))
                or any(case_id not in by_id for case_id in args.cases)):
            parser.error("Chỉ chọn tối đa 8 mã câu hỏi hợp lệ cho một lần chạy.")
        result = {**metadata, "provider": "vilao", "model": "gpt-4o-mini", "requests": [], "cases": []}
        if args.resume:
            if not args.output.exists():
                parser.error("Cần tệp kết quả live để tiếp tục.")
            saved = json.loads(args.output.read_text(encoding="utf-8"))
            if any(saved[key] != result[key] for key in (*metadata, "provider", "model")):
                parser.error("Tệp kết quả live dùng bộ câu hỏi hoặc cấu hình khác.")
            result = saved
        elif args.output.exists():
            parser.error("Chọn tệp kết quả live mới để giữ lại lịch sử số request.")
        evaluate_live(by_id, retriever, args.output, result, args.cases)


if __name__ == "__main__":
    main()
