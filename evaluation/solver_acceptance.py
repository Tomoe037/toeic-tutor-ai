"""Checkpointed, resumable Full Exam Solver evaluator for V1.2 Final Acceptance.

Saves every completed group immediately to a JSONL checkpoint (without secrets),
supports resuming without re-sending completed groups, and supports offline re-scoring.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import requests

from grading import Grade, checked_grade, score
from llm import get_config
from solver import Sheet, Solution, run_solver
from vision_ocr import estimate_cost_vnd


def dataset_fingerprint(sheet: Sheet, model: str, request_text: str) -> str:
    payload = {
        "filename": sheet.filename,
        "model": model,
        "request": request_text,
        "questions": [
            (q.question_id, q.question_text, sorted(q.options.items()), q.page_number)
            for q in sheet.questions
        ],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def load_checkpoints(checkpoint_path: Path, expected_fingerprint: str) -> list[dict[str, Any]]:
    if not checkpoint_path.is_file():
        return []
    entries = []
    for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("fingerprint") == expected_fingerprint and rec.get("grades"):
            entries.append(rec)
    return entries


def reconstruct_prior_grades(sheet: Sheet, checkpoints: list[dict[str, Any]]) -> list[Grade]:
    q_map = {q.question_id: q for q in sheet.questions}
    by_qid: dict[str, Grade] = {}
    for cp in checkpoints:
        for g in cp.get("grades", []):
            qid = str(g["question_id"])
            if qid in q_map:
                by_qid[qid] = Grade(
                    question=q_map[qid],
                    key=g.get("key"),
                    origin=g.get("origin", "AI"),
                    state=g.get("state", "Chưa thể chấm"),
                    reason=g.get("reason", ""),
                    explanation=g.get("explanation", ""),
                    category=g.get("category", ""),
                    review=g.get("review", ""),
                    evidence=None,
                    quote=g.get("quote", ""),
                    distractors=g.get("distractors", ""),
                    processed=bool(g.get("processed", True)),
                )
    return [by_qid[q.question_id] for q in sheet.questions if q.question_id in by_qid]


def run_resumable_solver(
    sheet: Sheet,
    request_text: str,
    retriever,
    *,
    checkpoint_path: Path,
    api_log_path: Path,
    max_posts: int = 18,
    post_fn=None,
) -> tuple[Solution, list[dict[str, Any]]]:
    """Run solver.run_solver with per-group checkpointing, resume, and strict POST budget."""
    cfg = get_config()
    fp = dataset_fingerprint(sheet, cfg.model, request_text)
    existing_cps = load_checkpoints(checkpoint_path, fp)
    prior_grades = reconstruct_prior_grades(sheet, existing_cps)
    prior_sol = Solution(sheet=sheet, request=request_text, grades=prior_grades) if prior_grades else None

    existing_posts = 0
    if api_log_path.is_file():
        existing_posts = sum(1 for l in api_log_path.read_text(encoding="utf-8").splitlines() if l.strip())

    orig_post = post_fn or requests.post
    state = {"count": existing_posts, "last_meta": {}}

    def counted_post(url, *args, **kwargs):
        if state["count"] >= max_posts:
            raise RuntimeError(f"API POST budget exhausted ({state['count']}/{max_posts})")
        state["count"] += 1
        idx = state["count"]
        t0 = time.perf_counter()
        resp = orig_post(url, *args, **kwargs)
        lat = round(time.perf_counter() - t0, 3)
        meta: dict[str, Any] = {
            "post_index": idx,
            "fingerprint": fp,
            "model": cfg.model,
            "status_code": resp.status_code,
            "latency_s": lat,
        }
        try:
            body = resp.json()
            usage = body.get("usage") or {}
            in_t = int(usage.get("prompt_tokens") or 0)
            out_t = int(usage.get("completion_tokens") or 0)
            meta["input_tokens"] = in_t
            meta["output_tokens"] = out_t
            meta["total_tokens"] = in_t + out_t
            meta["estimated_cost_vnd"] = estimate_cost_vnd(in_t, out_t)
            choices = body.get("choices") or []
            if choices and isinstance(choices[0], dict):
                meta["raw_content"] = (choices[0].get("message") or {}).get("content", "")
        except Exception:
            pass
        state["last_meta"] = meta
        api_log_path.parent.mkdir(parents=True, exist_ok=True)
        with api_log_path.open("a", encoding="utf-8") as fh:
            # Never store secrets; only store sanitized metadata
            fh.write(json.dumps({k: v for k, v in meta.items() if k != "raw_content"}, ensure_ascii=False) + "\n")
        return resp

    # Hook solver.solve_questions? We can simply patch requests.post and save after run_solver,
    # OR even better: run group-by-group by calling run_solver in chunks of 3 so EVERY group is checkpointed immediately!
    saved_qids = {g.question.question_id for g in prior_grades}
    all_grades_by_qid = {g.question.question_id: g for g in prior_grades}
    pending_qs = [q for q in sheet.questions if q.question_id not in saved_qids]

    old_requests_post = requests.post
    requests.post = counted_post
    final_error = ""
    try:
        # Process in small batches of 3 (same MAX_GROUP=3 as grading.py) so every group checkpoints immediately
        for start in range(0, len(pending_qs), 3):
            batch = pending_qs[start : start + 3]
            batch_ids = [q.question_id for q in batch]
            batch_sheet = Sheet(sheet.filename, batch, {}, {})
            sol = run_solver(batch_sheet, request_text, retriever)
            if sol.error:
                final_error = sol.error
                break
            cp_grades = []
            for g in sol.grades:
                all_grades_by_qid[g.question.question_id] = g
                cp_grades.append(
                    {
                        "question_id": g.question.question_id,
                        "key": g.key,
                        "origin": g.origin,
                        "state": g.state,
                        "reason": g.reason,
                        "explanation": g.explanation,
                        "category": g.category,
                        "review": g.review,
                        "quote": g.quote,
                        "distractors": g.distractors,
                        "processed": g.processed,
                    }
                )
            cp_record = {
                "fingerprint": fp,
                "model": cfg.model,
                "question_ids": batch_ids,
                "meta": {k: v for k, v in state["last_meta"].items() if k != "raw_content"},
                "raw_content": state["last_meta"].get("raw_content", ""),
                "grades": cp_grades,
            }
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            with checkpoint_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(cp_record, ensure_ascii=False) + "\n")
            existing_cps.append(cp_record)
    finally:
        requests.post = old_requests_post

    ordered_grades = [all_grades_by_qid[q.question_id] for q in sheet.questions if q.question_id in all_grades_by_qid]
    final_sol = Solution(sheet=sheet, request=request_text, grades=ordered_grades, issues=list(sheet.issues.values()), error=final_error)
    return final_sol, existing_cps


def evaluate_checkpoints_offline(
    checkpoints: list[dict[str, Any]],
    official_key: dict[str, str],
) -> dict[str, Any]:
    """Score saved Solver checkpoints against an official key 100% offline."""
    by_qid: dict[str, dict[str, Any]] = {}
    for cp in checkpoints:
        for g in cp.get("grades", []):
            by_qid[str(g["question_id"])] = g

    rows = []
    correct_keyed = 0
    total_keyed = 0
    exp_ok = 0
    for qid, g in by_qid.items():
        off = official_key.get(qid)
        ai_ans = g.get("key")
        ans_ok = (ai_ans == off) if off else None
        if off:
            total_keyed += 1
            if ans_ok:
                correct_keyed += 1
        has_exp = bool((g.get("explanation") or "").strip())
        if ans_ok and has_exp:
            exp_ok += 1
        rows.append(
            {
                "question_id": qid,
                "official_answer": off,
                "ai_answer": ai_ans,
                "answer_correct": ans_ok,
                "has_explanation": has_exp,
                "quote": g.get("quote", ""),
                "reason": g.get("reason", ""),
            }
        )
    return {
        "solved_count": len(by_qid),
        "keyed_count": total_keyed,
        "correct_on_keyed": correct_keyed,
        "explanation_ok_on_keyed": exp_ok,
        "rows": rows,
    }
