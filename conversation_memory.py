"""Deterministic, conversation-scoped Conversation Memory & Context Builder (V1.5 Phase B).

Design invariants:
- Pure Python standard library (0 external frameworks, 0 LLM calls).
- Strictly scoped by conversation_id inside session state (never global mutable state).
- Never stores hidden answer keys, raw PDF bodies, base64 images, or API secrets.
- Protects quoted text, translation payloads, and reported speech from mutating user preferences.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re


_QUOTED_SPAN = re.compile(r'["“”\']([^"“”\']+)["“”\']|:\s*.+$')
_REPORTED_OR_DOC_PREFIX = re.compile(
    r"(?:bạn\s+(?:tôi|mình)\s+nói(?:\s+rằng)?|trong\s+tài\s+liệu\s+có\s+câu|đề\s+bài\s+ghi)",
    re.I,
)
_TEMP_OVERRIDE = re.compile(
    r"\b(?:riêng câu này|chỉ câu này|lần này thôi|riêng lượt này|for this question only)\b",
    re.I,
)
_RETURN_INITIAL_TOPIC = re.compile(
    r"\b(?:quay lại chủ đề ban đầu|quay lại hai từ lúc đầu|quay lại chủ đề lúc đầu|back to the initial topic)\b",
    re.I,
)
_RETURN_PREV_TOPIC = re.compile(
    r"\b(?:quay lại chủ đề trước|quay lại phần trước)\b",
    re.I,
)
_RETURN_PREV_EXERCISE = re.compile(
    r"\b(?:quay lại bộ (?:năm|5|bài|\d+)?\s*(?:câu )?(?:ban đầu|trước)|bài trước)\b",
    re.I,
)
_DOC_EXPLICIT_REF = re.compile(r"\b(?:trong\s+(?:pdf|tài\s+liệu|file|đề))\b", re.I)
_EX_EXPLICIT_REF = re.compile(r"\b(?:bài\s+tập|trắc\s+nghiệm|bộ\s+(?:câu|bài))\b", re.I)

_TOPIC_PATTERNS = (
    (r"\b(?:tính từ|trạng từ|adjective|adverb|hard\s+và\s+hardly|hard\s+vs\.?\s+hardly)\b", "Tính từ và trạng từ"),
    (r"\b(?:mệnh đề quan hệ|relative clause|who\s+và\s+whom|which\s+và\s+where)\b", "Mệnh đề quan hệ"),
    (
        r"\b(?:các\s+thì|12\s+thì|thì\s+(?:hiện\s+tại|quá\s+khứ|tương\s+lai|tiếng\s+anh)|"
        r"hiện\s+tại\s+hoàn\s+thành|present\s+perfect|quá\s+khứ\s+đơn|past\s+simple|tenses?)\b",
        "Các thì tiếng Anh",
    ),
    (r"\b(?:mạo từ|articles?|a/an|zero article)\b", "Mạo từ (Articles)"),
    (r"\b(?:lượng từ|quantifiers?|a number of|the number of|few\s+và\s+a\s+few|little\s+và\s+a\s+little)\b", "Từ chỉ số lượng (Quantifiers)"),
    (r"\b(?:giới từ|prepositions?|in accordance|on behalf|prior to)\b", "Giới từ"),
    (r"\b(?:phrasal verbs?|cụm động từ|put off|call off|look into)\b", "Cụm động từ công sở"),
    (r"\b(?:bị động|passive|causative)\b", "Câu bị động"),
    (r"\b(?:điều kiện|conditional|wish|đảo ngữ|inversion)\b", "Câu điều kiện & Đảo ngữ"),
    (r"\b(?:email|thư công sở|văn phong|xin nghỉ phép)\b", "Viết & sửa email tiếng Anh"),
    (r"\b(?:dịch câu|dịch đoạn|translate)\b", "Dịch thuật Anh–Việt"),
)


@dataclass
class UserPreferences:
    preferred_language: str = "vi"
    explanation_level: str = ""  # "", "beginner", "intermediate", "advanced"
    response_length: str = ""  # "", "short", "detailed"
    include_translation: bool | None = None
    hint_only_default: bool = False

    def to_prompt_lines(self, turn_override: dict[str, str | bool] | None = None) -> list[str]:
        ov = turn_override or {}
        lang = ov.get("preferred_language", self.preferred_language)
        level = ov.get("explanation_level", self.explanation_level)
        length = ov.get("response_length", self.response_length)
        trans = ov.get("include_translation", self.include_translation)

        lines: list[str] = []
        if lang == "en":
            lines.append("Ngôn ngữ giải thích ưu tiên: Tiếng Anh.")
        elif lang == "vi":
            lines.append("Ngôn ngữ giải thích ưu tiên: Tiếng Việt.")
        if level == "beginner":
            lines.append("Trình độ người học: Cơ bản / mất gốc (giải thích đơn giản, dễ hiểu).")
        elif level == "intermediate":
            lines.append("Trình độ người học: Trung cấp (giải thích cân bằng, tự nhiên).")
        elif level == "advanced":
            lines.append("Trình độ người học: Nâng cao (có thể giải thích chuyên sâu).")
        if length == "short":
            lines.append("Độ dài mong muốn: Ngắn gọn, đi thẳng vào trọng tâm.")
        elif length == "detailed":
            lines.append("Độ dài mong muốn: Chi tiết, giải thích từng bước.")
        if trans is True:
            lines.append("Luôn kèm dịch nghĩa tiếng Việt cho các ví dụ tiếng Anh.")
        elif trans is False:
            lines.append("Không cần dịch nghĩa tiếng Việt cho ví dụ.")
        if self.hint_only_default:
            lines.append("Ưu tiên gợi ý, không tiết lộ đáp án trước khi người học yêu cầu.")
        return lines


@dataclass
class ConversationMemory:
    conversation_id: str
    active_topic: str = ""
    topic_history: list[str] = field(default_factory=list)
    preferences: UserPreferences = field(default_factory=UserPreferences)
    active_document_id: str | None = None
    active_document_name: str = ""
    active_document_version: str = ""
    active_question_id: int | None = None
    active_passage_id: str | None = None
    active_exercise_set_id: str | None = None
    previous_exercise_set_id: str | None = None
    last_discussed_question_id: int | None = None
    last_grading_summary: str = ""
    recent_topic_reference: str = ""
    turn_count: int = 0

    def _strip_quoted_for_prefs(self, text: str) -> str:
        """Remove quoted examples, translation payloads, and reported speech before preference parsing."""
        if _REPORTED_OR_DOC_PREFIX.search(text):
            return ""
        if re.search(r"\b(?:dịch\s+câu|dịch\s+đoạn|translate)\b", text, re.I):
            return _QUOTED_SPAN.sub(" ", text)
        return re.sub(r'["“”\']([^"“”\']+)["“”\']', " ", text)

    def _set_topic(self, label: str) -> None:
        if not label or label == self.active_topic:
            return
        if self.active_topic:
            self.recent_topic_reference = self.active_topic
        self.active_topic = label
        if not self.topic_history or self.topic_history[-1] != label:
            self.topic_history.append(label)

    def extract_turn_override_and_update(self, user_message: str) -> dict[str, str | bool]:
        """Update persistent preferences/topic/references; return any temporary 1-turn overrides."""
        msg = (user_message or "").strip()
        if not msg:
            return {}

        is_temp = bool(_TEMP_OVERRIDE.search(msg))
        clean = self._strip_quoted_for_prefs(msg)
        override: dict[str, str | bool] = {}

        # 1. Preferences (only from non-quoted, non-reported user statements)
        if clean:
            # Explicit negation / upgrade overrides beginner
            if re.search(
                r"\b(?:không phải người mới|không còn mất gốc|bây giờ mình học khá rồi|trình độ trung cấp|intermediate)\b",
                clean,
                re.I,
            ):
                if is_temp:
                    override["explanation_level"] = "intermediate"
                else:
                    self.preferences.explanation_level = "intermediate"
            elif re.search(r"\b(?:mất gốc|người mới bắt đầu|trình độ a1|trình độ a2)\b", clean, re.I):
                if is_temp:
                    override["explanation_level"] = "beginner"
                else:
                    self.preferences.explanation_level = "beginner"
            elif re.search(r"\b(?:giải thích chuyên sâu|trình độ nâng cao|trình độ c1|advanced)\b", clean, re.I):
                if is_temp:
                    override["explanation_level"] = "advanced"
                else:
                    self.preferences.explanation_level = "advanced"

            if re.search(r"\b(?:học bằng tiếng anh|giải thích bằng tiếng anh|explain in english|english only)\b", clean, re.I):
                if is_temp:
                    override["preferred_language"] = "en"
                else:
                    self.preferences.preferred_language = "en"
            elif re.search(r"\b(?:giải thích bằng tiếng việt|dạy bằng tiếng việt|bằng tiếng việt)\b", clean, re.I):
                if is_temp:
                    override["preferred_language"] = "vi"
                else:
                    self.preferences.preferred_language = "vi"

            if re.search(r"\b(?:trả lời ngắn gọn|giải thích ngắn|ngắn gọn thôi|brief)\b", clean, re.I):
                if is_temp:
                    override["response_length"] = "short"
                else:
                    self.preferences.response_length = "short"
            elif re.search(r"\b(?:giải thích (?:thật )?chi tiết|từng bước|chi tiết hơn)\b", clean, re.I):
                if is_temp:
                    override["response_length"] = "detailed"
                else:
                    self.preferences.response_length = "detailed"

            if re.search(r"\b(?:không cần dịch nghĩa nữa|bỏ dịch nghĩa)\b", clean, re.I):
                if is_temp:
                    override["include_translation"] = False
                else:
                    self.preferences.include_translation = False
            elif re.search(r"\b(?:luôn dịch nghĩa|kèm dịch nghĩa|dịch nghĩa các ví dụ)\b", clean, re.I):
                if is_temp:
                    override["include_translation"] = True
                else:
                    self.preferences.include_translation = True

            # Lasting hint-only rule vs one-off exercise creation
            if re.search(r"\b(?:từ giờ|luôn)\s+(?:chỉ\s+gợi\s+ý|đừng\s+(?:cho|đưa)\s+đáp\s+án)\b", clean, re.I):
                self.preferences.hint_only_default = True
            elif re.search(r"\b(?:cho xem đáp án luôn|bỏ chế độ chỉ gợi ý|reset sở thích)\b", clean, re.I):
                self.preferences.hint_only_default = False

        # 2. Topic restoration or update
        if _RETURN_INITIAL_TOPIC.search(msg) and self.topic_history:
            self._set_topic(self.topic_history[0])
        elif _RETURN_PREV_TOPIC.search(msg) and self.recent_topic_reference:
            self._set_topic(self.recent_topic_reference)
        else:
            for pat, label in _TOPIC_PATTERNS:
                if re.search(pat, msg, re.I):
                    self._set_topic(label)
                    break

        # 3. Active question reference ("câu 15", "Q15")
        qm = re.search(r"\b(?:câu|question|q)\s*(\d{1,3})\b", msg, re.I)
        if qm:
            qnum = int(qm.group(1))
            self.active_question_id = qnum
            self.last_discussed_question_id = qnum

        self.turn_count += 1
        return override

    def set_document(self, document_id: str | None, *, filename: str = "", version: str = "") -> None:
        """Bind active document by ID + content version; invalidate stale question/passage on change."""
        if document_id != self.active_document_id or (version and version != self.active_document_version):
            self.active_document_id = document_id
            self.active_document_name = filename or (document_id or "")
            self.active_document_version = version
            self.active_question_id = None
            self.active_passage_id = None

    def clear_document(self) -> None:
        self.active_document_id = None
        self.active_document_name = ""
        self.active_document_version = ""
        self.active_question_id = None
        self.active_passage_id = None

    def set_exercise(self, exercise_set_id: str | None, summary: str = "") -> None:
        if exercise_set_id and exercise_set_id != self.active_exercise_set_id:
            if self.active_exercise_set_id:
                self.previous_exercise_set_id = self.active_exercise_set_id
            self.active_exercise_set_id = exercise_set_id
        elif exercise_set_id is None:
            self.active_exercise_set_id = None
        if summary:
            self.last_grading_summary = summary

    def switch_to_previous_exercise(self) -> str | None:
        if not self.previous_exercise_set_id:
            return None
        self.active_exercise_set_id, self.previous_exercise_set_id = (
            self.previous_exercise_set_id,
            self.active_exercise_set_id,
        )
        return self.active_exercise_set_id

    def resolve_reference(self, user_message: str) -> dict[str, str | int | bool | None]:
        """Resolve structured references (document vs exercise vs topic) without extra LLM calls."""
        msg = (user_message or "").strip()
        if _RETURN_PREV_EXERCISE.search(msg) and self.previous_exercise_set_id:
            return {"target": "previous_exercise", "exercise_set_id": self.previous_exercise_set_id, "ambiguous": False}
        if _DOC_EXPLICIT_REF.search(msg):
            return {
                "target": "document",
                "document_id": self.active_document_id,
                "question_id": self.active_question_id,
                "ambiguous": self.active_document_id is None,
            }
        if _EX_EXPLICIT_REF.search(msg):
            return {
                "target": "exercise",
                "exercise_set_id": self.active_exercise_set_id,
                "question_id": self.active_question_id,
                "ambiguous": self.active_exercise_set_id is None,
            }
        # Ambiguous bare question reference when BOTH document and exercise set are active
        if (
            self.active_document_id
            and self.active_exercise_set_id
            and re.search(r"\b(?:câu\s*\d+|câu\s+(?:đó|trước|thứ\s+\w+))\b", msg, re.I)
        ):
            return {"target": "ambiguous", "ambiguous": True}
        return {
            "target": "topic",
            "topic": self.active_topic,
            "question_id": self.last_discussed_question_id,
            "ambiguous": False,
        }

    def build_compact_summary(self, turn_override: dict[str, str | bool] | None = None) -> str:
        """Deterministic compact memory block (0 LLM calls, 0 hidden answer keys)."""
        lines: list[str] = []
        if self.active_topic:
            lines.append(f"Chủ đề đang trao đổi: {self.active_topic}.")
        if self.active_document_id:
            doc_label = self.active_document_name or self.active_document_id
            q_note = f" (câu {self.active_question_id})" if self.active_question_id else ""
            lines.append(f"Tài liệu đang mở: {doc_label}{q_note}.")
        if self.active_exercise_set_id:
            lines.append(f"Bộ bài tập đang hoạt động: {self.active_exercise_set_id}.")
        if self.last_grading_summary:
            lines.append(f"Tóm tắt kết quả gần nhất: {self.last_grading_summary}")
        lines.extend(self.preferences.to_prompt_lines(turn_override))
        return "\n".join(lines)


def trim_history(
    history,
    *,
    max_turns: int = 5,
    max_chars: int = 4000,
) -> list:
    """Keep only valid completed recent turns within turn and character budgets.

    Excludes failed or cancelled turns so incomplete/error responses never pollute context.
    """
    valid = []
    for item in history or ():
        q, ans = item[0], item[1]
        if ans is None:
            continue
        ans_text = ans.text if hasattr(ans, "text") else str(ans)
        if not ans_text or "*Đã dừng tạo câu trả lời.*" in ans_text or "*Kết nối bị gián đoạn" in ans_text:
            continue
        valid.append((q, ans))

    kept = []
    total_chars = 0
    for q, ans in reversed(valid[-max_turns:]):
        ans_text = ans.text if hasattr(ans, "text") else str(ans)
        cost = len(str(q)) + len(ans_text)
        if kept and total_chars + cost > max_chars:
            break
        kept.append((q, ans))
        total_chars += cost
    kept.reverse()
    return kept
