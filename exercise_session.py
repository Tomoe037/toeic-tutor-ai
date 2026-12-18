"""Session-local AI-generated exercise store, chat grading & cautious learning feedback (V1.4 Phase D).

Design invariants:
- No global mutable state shared across users/conversations.
- Hidden answer reference is NEVER emitted into visible Markdown, streaming output, or clipboard.
- Never labels AI-generated answers as official verified exam keys.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import uuid

from grading import (
    GRADING_MODE_AI_REFERENCE,
    grade_with_provenance,
    parse_natural_answers,
)


@dataclass
class GeneratedExerciseItem:
    number: int
    question: str
    options: dict[str, str]
    topic: str = "Ngữ pháp"
    explanation: str = ""
    difficulty: str = ""


@dataclass
class ActiveExerciseSet:
    exercise_set_id: str
    conversation_id: str
    items: list[GeneratedExerciseItem]
    _hidden_answer_reference: dict[int, str] = field(repr=False)
    user_answers: dict[int, str] = field(default_factory=dict)
    source_type: str = "ai_generated_chat"
    title: str = "Bài tập luyện tập"

    def visible_markdown(self) -> str:
        """Render questions with each option on its own line and a leak-proof submission guide."""
        lines = [f"### {self.title}", ""]
        for it in self.items:
            diff = f" — *{it.difficulty}*" if it.difficulty else ""
            lines.append(f"**Câu {it.number}{diff}**")
            lines.append("")
            lines.append(it.question)
            lines.append("")
            for letter in ("A", "B", "C", "D"):
                if letter in it.options:
                    lines.append(f"- **{letter}.** {it.options[letter]}")
            lines.append("")
        placeholders = ", ".join(f"{it.number}?" for it in self.items)
        lines.append(
            f"Bạn hãy gửi số câu kèm chữ cái lựa chọn (ví dụ: `{placeholders}` — "
            "thay dấu `?` bằng lựa chọn của bạn) để mình chấm bài nhé."
        )
        return "\n".join(lines).strip()

    def submit_answers(self, raw_text: str) -> tuple[dict, list[str]]:
        """Parse natural user answers and grade against AI-generated reference."""
        valid_ids = {it.number for it in self.items}
        updated, warnings = parse_natural_answers(raw_text, existing=self.user_answers, valid_questions=valid_ids)
        self.user_answers = updated
        result = grade_with_provenance(
            self.user_answers,
            self._hidden_answer_reference,
            mode=GRADING_MODE_AI_REFERENCE,
            total_questions=len(self.items),
        )
        return result, warnings

    def summarize_learning_feedback(self, grade_result: dict) -> str:
        """Concise, non-repetitive Vietnamese learning feedback grouped by topic (0 LLM calls)."""
        topic_by_q = {it.number: it.topic for it in self.items}
        wrong_by_topic: Counter[str] = Counter()
        total_by_topic: Counter[str] = Counter()
        for d in grade_result.get("details", []):
            qid = d["question_id"]
            t = topic_by_q.get(qid, "Tổng hợp")
            total_by_topic[t] += 1
            if "Khác" in d["status"] or d["status"] == "Sai":
                wrong_by_topic[t] += 1

        if not wrong_by_topic:
            if grade_result.get("unanswered", 0) > 0:
                return "Các câu bạn đã nộp đều khớp đáp án tham khảo. Bạn có thể tiếp tục làm các câu còn lại."
            return "Tất cả câu đã nộp đều khớp đáp án tham khảo. Bạn có thể thử bộ câu khó hơn."

        lines = ["**Bạn cần chú ý thêm:**", ""]
        for topic, wrong_n in wrong_by_topic.most_common():
            tot = total_by_topic[topic]
            if tot > 1:
                lines.append(f"- **{topic}** ({wrong_n}/{tot} câu chưa khớp).")
            else:
                lines.append(f"- **{topic}**.")
        lines.append("")
        lines.append("Bạn có thể ôn lại các nhóm trên và luyện thêm một vài câu tương tự.")
        return "\n".join(lines)

    def wrong_topics_and_stems(self) -> tuple[list[str], list[str]]:
        """Return (wrong_topics, previous_stems) from current user answers without LLM calls."""
        wrong_topics: list[str] = []
        seen: set[str] = set()
        for it in self.items:
            u = self.user_answers.get(it.number)
            ref = self._hidden_answer_reference.get(it.number)
            if u and ref and u != ref and it.topic not in seen:
                seen.add(it.topic)
                wrong_topics.append(it.topic)
        return wrong_topics, [it.question for it in self.items]

    def contextual_follow_up_buttons(self, grade_result: dict) -> tuple[str, ...]:
        """Generate up to 3 contextual follow-up buttons purely in Python (0 LLM calls)."""
        if len(self.user_answers) < len(self.items):
            return (
                "Tiếp tục làm các câu còn lại",
                "Xin gợi ý cho câu chưa làm",
                "Xem lại các câu đã làm",
            )
        if grade_result.get("incorrect", 0) > 0:
            return (
                "Ôn lại kiến thức vừa sai",
                "Cho mình 5 câu trắc nghiệm tương tự các câu vừa sai. Đừng đưa đáp án trước.",
                "Giải thích chi tiết các câu mình làm sai",
            )
        return (
            "Cho mình 5 câu trắc nghiệm khó hơn về chủ đề này. Đừng đưa đáp án trước.",
            "Cho mình 5 câu trắc nghiệm mới. Đừng đưa đáp án trước.",
            "Chuyển sang chủ đề ngữ pháp liên quan",
        )


def create_exercise_set(
    conversation_id: str,
    items: list[GeneratedExerciseItem],
    hidden_answers: dict[int, str],
    title: str = "Bài tập luyện tập",
) -> ActiveExerciseSet:
    return ActiveExerciseSet(
        exercise_set_id=f"exset-{uuid.uuid4().hex[:8]}",
        conversation_id=conversation_id,
        items=list(items),
        _hidden_answer_reference={int(k): str(v).strip().upper() for k, v in hidden_answers.items()},
        title=title or "Bài tập luyện tập",
    )


# --- V1.4 D.1: Production Chat Integration Helpers ---

import json
import re

from llm import LLMConfig, chat

CREATE_EXERCISE_INTENT = re.compile(
    r"(?:cho\s+(?:mình|em|tôi)|tạo(?:\s+(?:giúp|thêm))?|ra\s+đề)\s+(\d{1,2})\s+câu(?:\s+(?:trắc\s+nghiệm|bài\s+tập|luyện\s+tập|tương\s+tự|mới|tập\s+trung))?",
    re.I,
)
GRADE_OR_EDIT_INTENT = re.compile(
    r"(?:chấm\s*(?:bài|lại|điểm)|đáp\s+án\s+của\s+(?:mình|em|tôi)|(?:mình|em|tôi)\s+chọn|(?:sửa|đổi)\s+(?:đáp\s+án\s+)?câu\s*\d+|^\s*(?:câu\s*)?\d+\s*[:.\-)]?\s*[A-Da-d]\b)",
    re.I,
)
FEEDBACK_INTENT = re.compile(
    r"(?:tổng\s+hợp\s+(?:các\s+)?lỗi\s+sai|(?:mình|em|tôi)\s+(?:đang\s+)?yếu\s+(?:phần|chỗ)\s+nào|(?:mình|em|tôi)\s+làm\s+đúng\s+bao\s+nhiêu\s+câu)",
    re.I,
)


def is_create_exercise_request(question: str) -> int | None:
    """Return requested question count (1..10) if user explicitly asks to generate MCQs, else None."""
    m = CREATE_EXERCISE_INTENT.search(question or "")
    if not m:
        return None
    count = int(m.group(1))
    return count if 1 <= count <= 10 else None


def extract_json_object(raw: str) -> dict | None:
    """Safely extract a JSON object from raw text, code fences, or prefixed/suffixed output."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    # Level 2: strip markdown code fence if present
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    # Level 1: direct JSON parse
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    # Level 3: JSONDecoder scan from first '{'
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{":
            try:
                obj, _ = decoder.raw_decode(text, i)
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    return None


def generate_chat_exercise_set(
    question: str,
    conversation_id: str,
    config: LLMConfig,
    *,
    source_context: str = "",
    wrong_topics: list[str] | None = None,
    avoid_stems: list[str] | None = None,
) -> ActiveExerciseSet | None:
    """Generate structured MCQs via LLM (1 POST max), optionally grounded in personal docs or recent mistakes."""
    count = is_create_exercise_request(question)
    if not count:
        return None
    extra_rules = []
    if source_context:
        extra_rules.append(
            "BẮT BUỘC dựa trên nội dung tài liệu tham khảo dưới đây để đặt câu hỏi và ghi ngắn nguồn kiến thức vào trường topic.\n"
            f"{source_context[:3500]}"
        )
    if wrong_topics:
        extra_rules.append(
            f"Tập trung vào các nhóm kiến thức người học vừa làm chưa khớp: {', '.join(wrong_topics[:5])}."
        )
    if avoid_stems:
        extra_rules.append(
            "KHÔNG lặp lại nguyên văn các câu hỏi cũ sau: " + " | ".join(s[:80] for s in avoid_stems[:5])
        )
    user_payload = question if not extra_rules else f"{question}\n\n" + "\n".join(extra_rules)
    messages = [
        {
            "role": "system",
            "content": (
                "Bạn là gia sư tiếng Anh. Tạo đúng số câu trắc nghiệm 4 lựa chọn A, B, C, D theo yêu cầu. "
                "Lưu ý hệ thống: JSON này chỉ lưu nội bộ phía server và hệ thống sẽ TỰ ẨN đáp án trước khi hiển thị cho người học. "
                "BẮT BUỘC điền đầy đủ correct_answer (A/B/C/D) và explanation trong JSON dù người dùng yêu cầu không đưa đáp án trước. "
                "CHỈ trả về một JSON object duy nhất, không giải thích ngoài JSON:\n"
                '{"title":"Tiêu đề ngắn","questions":[{"id":1,"difficulty":"Dễ","topic":"...","question":"...","options":{"A":"...","B":"...","C":"...","D":"..."},"correct_answer":"A","explanation":"..."}]}'
            ),
        },
        {"role": "user", "content": user_payload},
    ]
    raw = chat(messages, config, max_tokens=2048)
    data = extract_json_object(raw)
    if not data:
        return None
    q_list = data.get("questions") or []
    if not isinstance(q_list, list):
        return None

    items: list[GeneratedExerciseItem] = []
    hidden: dict[int, str] = {}
    for idx, row in enumerate(q_list[:count], start=1):
        if not isinstance(row, dict):
            continue
        opts = row.get("options") or {}
        if not isinstance(opts, dict) or not all(str(opts.get(k) or "").strip() for k in ("A", "B", "C", "D")):
            continue
        opt_vals = [str(opts[k]).strip() for k in ("A", "B", "C", "D")]
        if len(set(v.lower() for v in opt_vals)) < 4:
            continue
        ans = str(row.get("correct_answer") or row.get("answer") or "").strip().upper()
        if ans not in ("A", "B", "C", "D"):
            continue
        q_stem = str(row.get("question") or "").strip()
        if not q_stem:
            continue
        items.append(
            GeneratedExerciseItem(
                number=idx,
                question=q_stem,
                options={k: str(opts[k]).strip() for k in ("A", "B", "C", "D")},
                topic=str(row.get("topic") or "Ngữ pháp").strip(),
                explanation=str(row.get("explanation") or "").strip(),
                difficulty=str(row.get("difficulty") or "").strip(),
            )
        )
        hidden[idx] = ans

    if len(items) < count:
        return None
    title = str(data.get("title") or f"{count} câu trắc nghiệm luyện tập").strip()
    return create_exercise_set(conversation_id, items, hidden, title=title)


def format_grade_markdown(ex_set: ActiveExerciseSet, result: dict, warnings: list[str]) -> str:
    """Render deterministic Python grading table with explicit provenance label & learning feedback."""
    lines = [
        f"### Kết quả bài làm",
        "",
        f"**{result['correct']}/{result['gradable_total']}** câu khớp đáp án tham khảo "
        f"— **{round(result['accuracy'] * 100, 1)}%** *({result['provenance_label']})*",
        "",
        "| Câu | Bạn chọn | Tham khảo AI | Trạng thái |",
        "| --- | :---: | :---: | --- |",
    ]
    exp_by_q = {it.number: it.explanation for it in ex_set.items}
    for d in result["details"]:
        u = d["user_answer"] or "—"
        r = d["reference_answer"] or "—"
        lines.append(f"| Câu {d['question_id']} | {u} | {r} | {d['status']} |")

    wrong_notes = [
        f"- **Câu {d['question_id']}:** {exp_by_q.get(d['question_id'], '')}"
        for d in result["details"]
        if ("Khác" in d["status"] or d["status"] == "Sai") and exp_by_q.get(d["question_id"])
    ]
    if wrong_notes:
        lines.append("")
        lines.append("**Giải thích ngắn các câu chưa khớp:**")
        lines.extend(wrong_notes)

    if warnings:
        lines.append("")
        lines.append("**Lưu ý nhập liệu:** " + " ".join(warnings))

    lines.append("")
    lines.append(ex_set.summarize_learning_feedback(result))
    return "\n".join(lines)


def try_handle_exercise_chat_turn(
    question: str,
    active_set: ActiveExerciseSet | None,
) -> tuple[str, dict] | None:
    """Handle answer submission, answer edits, or learning feedback purely in Python (0 LLM POSTs)."""
    if active_set is None:
        return None
    if FEEDBACK_INTENT.search(question) and active_set.user_answers:
        res = grade_with_provenance(
            active_set.user_answers,
            active_set._hidden_answer_reference,
            mode=GRADING_MODE_AI_REFERENCE,
            total_questions=len(active_set.items),
        )
        return format_grade_markdown(active_set, res, []), res

    if GRADE_OR_EDIT_INTENT.search(question):
        valid_ids = {it.number for it in active_set.items}
        parsed, warnings = parse_natural_answers(question, existing=None, valid_questions=valid_ids)
        if parsed or ("chấm lại" in question.lower() and active_set.user_answers):
            res, w2 = active_set.submit_answers(question)
            return format_grade_markdown(active_set, res, w2 or warnings), res
    return None
