"""Hybrid OCR merge, numeric/underline validation, and session-scoped Vision cache.

Never uses ground truth to choose OCR outputs. Never overwrites verified-clean
Tesseract questions or user manual edits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from vision_ocr import PREPROCESS_VERSION, VISION_PROMPT_VERSION
from worksheets import LETTERS, UNKNOWN


STATUS_READY = "READY"
STATUS_NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
STATUS_UNREADABLE = "UNREADABLE"
STATUS_PROCESSING_ERROR = "PROCESSING_ERROR"

STRUCTURED_TOKEN_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "currency": re.compile(r"[$€£¥₫]\s?\d[\d,.]*"),
    "percent": re.compile(r"\b\d+(?:\.\d+)?\s?%"),
    "time": re.compile(r"\b\d{1,2}:\d{2}(?:\s?[ap]\.?m\.?)?\b", re.I),
    "date_slash": re.compile(r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"),
    "long_digits": re.compile(r"(?<!\d)\d{4,}(?!\d)"),
}

SENTENCE_END_RE = re.compile(r"[.?!][\"'”’)\]]*$")
TARGET_WORD_RE = re.compile(r"\b(?:word|pronoun)\s+['\"“”]?([A-Za-z]+)['\"“”]?\s+in\s+paragraph\b", re.I)


def extract_structured_tokens(text: str) -> dict[str, list[str]]:
    """Extract numeric/structured tokens while preserving leading zeros and exact digit counts."""
    raw = text or ""
    found: dict[str, list[str]] = {}
    for kind, pattern in STRUCTURED_TOKEN_PATTERNS.items():
        vals = []
        for m in pattern.finditer(raw):
            token = re.sub(r"\s+", "", m.group(0))
            if kind == "email":
                token = token.casefold()
            elif kind == "time":
                token = token.casefold().replace(".", "")
            vals.append(token)
        if vals:
            found[kind] = sorted(vals)
    return found


def check_numeric_consistency(tess_text: str, vision_text: str) -> tuple[bool, list[dict[str, Any]]]:
    """Compare structured numeric/email tokens between Tesseract and Vision without guessing."""
    t_tokens = extract_structured_tokens(tess_text)
    v_tokens = extract_structured_tokens(vision_text)
    mismatches: list[dict[str, Any]] = []
    for kind in sorted(set(t_tokens) | set(v_tokens)):
        t_list = t_tokens.get(kind, [])
        v_list = v_tokens.get(kind, [])
        if t_list != v_list:
            mismatches.append(
                {
                    "kind": kind,
                    "tesseract": t_list,
                    "vision": v_list,
                }
            )
    return len(mismatches) == 0, mismatches


def _is_complete_sentence_span(span_text: str) -> bool:
    """Check whether an underlined span looks like a full sentence rather than a short phrase.

    Handles legitimate 3-4 word complete sentences (e.g., 'Time flies fast.', 'She arrived early.')
    while rejecting bare noun/prepositional phrases (e.g., 'the practice', 'in the modern world').
    """
    cleaned = " ".join((span_text or "").split()).strip()
    if not cleaned:
        return False
    words = cleaned.split()
    has_cap_start = cleaned[0].isupper()
    has_end_punct = bool(SENTENCE_END_RE.search(cleaned))
    # Explicit sentence boundaries with >= 3 words (e.g. "Time flies fast.")
    if has_cap_start and has_end_punct and len(words) >= 3:
        return True
    # Multi-clause / long underlined sentence even if trailing period was omitted
    if len(words) >= 6 and (has_cap_start or has_end_punct):
        return True
    return False


def validate_underlined_spans(
    question_text: str,
    underlined_spans: list[dict[str, Any]],
    *,
    passage_text: str = "",
) -> tuple[bool, str]:
    """Validate underlined_spans against what the question asks for."""
    if not underlined_spans:
        return False, "missing_underlined_spans"

    q_text = question_text or ""
    if re.search(r"\bunderlined\s+sentence\b", q_text, re.I):
        if not any(_is_complete_sentence_span(str(s.get("text", ""))) for s in underlined_spans):
            return False, "span_not_complete_sentence"
        return True, "ok"

    m_word = TARGET_WORD_RE.search(q_text)
    if m_word:
        target = m_word.group(1).casefold()
        matching = [
            s for s in underlined_spans
            if target in re.findall(r"[a-z]+", str(s.get("text", "")).casefold())
        ]
        if not matching:
            return False, f"target_word_not_in_underlined_spans:{target}"
        # Ensure context is from the passage (not just echoing the question stem)
        valid_ctx = [
            s for s in matching
            if s.get("context") and "question text" not in str(s.get("context", "")).casefold()
        ]
        if not valid_ctx:
            return False, "underlined_word_missing_passage_context"
        # P0 False READY guard: if the target word appears multiple times in the passage,
        # require an explicit 1-based occurrence AND a non-trivial surrounding context (>= 3 words)
        if passage_text:
            occ_count = len(re.findall(rf"\b{re.escape(target)}\b", passage_text, re.I))
            if occ_count >= 2:
                if not any(
                    isinstance(s.get("occurrence"), int)
                    and s["occurrence"] >= 1
                    and len(str(s.get("context", "")).split()) >= 3
                    for s in valid_ctx
                ):
                    return False, "ambiguous_repeated_word_occurrence"
        return True, "ok"

    return True, "ok"


def _norm_tokens(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").casefold()))


def _arrangement_valid(stem: str, options: dict[str, str]) -> bool:
    labels = re.findall(r"(?:^|\s)([a-e])[.,]\s", stem)
    if not labels:
        return True
    expected = sorted(labels)
    if len(options) != 4:
        return False
    for val in options.values():
        found = re.findall(r"[a-e]", val)
        if sorted(found) != expected or re.search(r"[^a-e\s.\-–—]", val):
            return False
    return True


def merge_tesseract_and_vision(
    tess_question: dict[str, Any],
    vision_result: dict[str, Any] | None,
    *,
    is_verified_clean: bool = False,
    requires_underlined_span: bool = False,
    vision_validation_errors: list[str] | None = None,
) -> dict[str, Any]:
    """Combine Tesseract and Vision outputs without using ground truth."""
    tess_qid = str(tess_question.get("question_id", ""))
    tess_text = str(tess_question.get("question_text", "") or "")
    tess_opts = dict(tess_question.get("options") or {})
    tess_status = str(tess_question.get("recognition_status", UNKNOWN))

    base_merged = {
        "question_id": tess_qid,
        "question_text": tess_text,
        "options": tess_opts,
        "underlined_spans": [],
        "source_page": tess_question.get("page_number"),
    }

    if is_verified_clean:
        return {
            "merged": base_merged,
            "status": STATUS_READY,
            "decision": "keep_tesseract_verified",
            "needs_confirmation": False,
            "reason": "Tesseract output already passed verification; Vision overwrite is blocked.",
        }

    if not vision_result or vision_validation_errors:
        errs = vision_validation_errors or ["none"]
        is_unreadable = any(str(e).startswith("clarity_failed:") for e in errs)
        return {
            "merged": base_merged,
            "status": STATUS_UNREADABLE if is_unreadable else STATUS_PROCESSING_ERROR,
            "decision": "reject_vision_invalid",
            "needs_confirmation": True,
            "reason": f"Vision output invalid or unavailable: {errs}",
        }

    v_qid = vision_result.get("question_number")
    v_text = (vision_result.get("question_text") or "").strip()
    v_opts = dict(vision_result.get("options") or {})
    v_under = list(vision_result.get("underlined_spans") or [])
    v_unread = list(vision_result.get("unreadable_regions") or [])

    if not v_text and not v_opts:
        return {
            "merged": base_merged,
            "status": STATUS_UNREADABLE,
            "decision": "reject_vision_empty",
            "needs_confirmation": True,
            "reason": "Vision returned empty question text and options.",
        }

    final_qid = tess_qid
    if tess_qid.startswith("?") or not tess_qid.isdigit():
        if v_qid and str(v_qid).isdigit():
            final_qid = str(v_qid)
        else:
            return {
                "merged": {**base_merged, "underlined_spans": v_under},
                "status": STATUS_NEEDS_CONFIRMATION,
                "decision": "require_confirmation_missing_number",
                "needs_confirmation": True,
                "reason": "Neither Tesseract nor Vision could confirm a numeric question ID.",
            }
    elif v_qid and str(v_qid).isdigit() and str(v_qid) != tess_qid:
        return {
            "merged": base_merged,
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "conflict_question_number",
            "needs_confirmation": True,
            "reason": f"Question number conflict: Tesseract={tess_qid}, Vision={v_qid}.",
        }

    if v_unread:
        partial_opts = v_opts if len(v_opts) >= len(tess_opts) else tess_opts
        partial_text = v_text if v_text else tess_text
        return {
            "merged": {
                "question_id": final_qid,
                "question_text": partial_text,
                "options": partial_opts,
                "underlined_spans": v_under,
                "source_page": tess_question.get("page_number"),
            },
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "require_confirmation_unreadable",
            "needs_confirmation": True,
            "reason": f"Vision reported unreadable regions: {v_unread}",
        }

    if not all(v_opts.get(k) for k in LETTERS):
        return {
            "merged": base_merged,
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "reject_vision_incomplete_options",
            "needs_confirmation": True,
            "reason": f"Vision did not recover all 4 options A-D (got {sorted(v_opts.keys())}).",
        }

    if len({v.strip().casefold() for v in v_opts.values()}) < 4:
        return {
            "merged": base_merged,
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "reject_vision_duplicate_options",
            "needs_confirmation": True,
            "reason": "Vision returned duplicate option values.",
        }

    is_arrangement = bool(re.search(r"(?:^|\s)a[.,]\s", v_text) and re.search(r"(?:^|\s)b[.,]\s", v_text))
    if is_arrangement and not _arrangement_valid(v_text, v_opts):
        return {
            "merged": {
                "question_id": final_qid,
                "question_text": v_text,
                "options": v_opts,
                "underlined_spans": v_under,
                "source_page": tess_question.get("page_number"),
            },
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "require_confirmation_arrangement",
            "needs_confirmation": True,
            "reason": "Vision arrangement options do not match stem sentence labels.",
        }

    tess_all_text = " ".join([tess_text, *(tess_opts.get(k, "") for k in LETTERS)])
    vis_all_text = " ".join([v_text or tess_text, *(v_opts.get(k, "") for k in LETTERS)])
    num_ok, num_mismatches = check_numeric_consistency(tess_all_text, vis_all_text)
    if not num_ok:
        return {
            "merged": {
                "question_id": final_qid,
                "question_text": v_text or tess_text,
                "options": v_opts,
                "underlined_spans": v_under,
                "source_page": tess_question.get("page_number"),
            },
            "status": STATUS_NEEDS_CONFIRMATION,
            "decision": "require_confirmation_numeric_mismatch",
            "needs_confirmation": True,
            "numeric_mismatches": num_mismatches,
            "reason": f"Numeric/structured token mismatch between Tesseract and Vision: {num_mismatches}",
        }

    tess_complete = bool(tess_text and all(tess_opts.get(k) for k in LETTERS) and not tess_qid.startswith("?"))
    if tess_complete and tess_status in {
        "Cần đối chiếu chữ OCR",
        "Cần đối chiếu ký hiệu",
        "Cần đối chiếu câu gạch chân",
        "Cần xác nhận từ tham chiếu",
    }:
        sim_text = SequenceMatcher(None, _norm_tokens(tess_text), _norm_tokens(v_text)).ratio()
        opt_sims = [
            SequenceMatcher(None, _norm_tokens(tess_opts[k]), _norm_tokens(v_opts[k])).ratio()
            for k in LETTERS
        ]
        avg_opt_sim = sum(opt_sims) / 4.0
        if sim_text < 0.55 and avg_opt_sim < 0.55:
            return {
                "merged": base_merged,
                "status": STATUS_NEEDS_CONFIRMATION,
                "decision": "conflict_require_confirmation",
                "needs_confirmation": True,
                "reason": f"Major unexplained divergence between Tesseract and Vision (stem={sim_text:.2f}, opts={avg_opt_sim:.2f}).",
            }

    if requires_underlined_span:
        u_ok, u_reason = validate_underlined_spans(
            v_text or tess_text,
            v_under,
            passage_text=str(tess_question.get("passage", "") or ""),
        )
        if not u_ok:
            return {
                "merged": {
                    "question_id": final_qid,
                    "question_text": v_text or tess_text,
                    "options": v_opts,
                    "underlined_spans": v_under,
                    "source_page": tess_question.get("page_number"),
                },
                "status": STATUS_NEEDS_CONFIRMATION,
                "decision": f"require_confirmation_{u_reason}",
                "needs_confirmation": True,
                "reason": f"Underlined span validation failed: {u_reason}.",
            }

    return {
        "merged": {
            "question_id": final_qid,
            "question_text": v_text or tess_text,
            "options": v_opts,
            "underlined_spans": v_under,
            "source_page": tess_question.get("page_number"),
        },
        "status": STATUS_READY,
        "decision": "accept_vision",
        "needs_confirmation": False,
        "reason": f"Vision recovered flagged Tesseract issue ({tess_status}) with valid structure and no unreadable regions.",
    }


def make_vision_cache_key(
    file_hash: str,
    crop_rects: list[tuple[int, tuple[float, float, float, float]]],
    model_id: str,
    *,
    preprocess_version: str = PREPROCESS_VERSION,
    prompt_version: str = VISION_PROMPT_VERSION,
) -> tuple:
    """Build a deterministic, session-scoped cache key for a Vision crop request."""
    norm_rects = tuple(
        (int(p), tuple(round(float(v), 1) for v in rect))
        for p, rect in sorted(crop_rects)
    )
    return (file_hash, norm_rects, preprocess_version, model_id, prompt_version)


@dataclass
class SessionVisionCache:
    """Session-local cache for Vision OCR results. Never shared across user sessions."""

    entries: dict[tuple, dict[str, Any]] = field(default_factory=dict)
    manually_edited_ids: set[str] = field(default_factory=set)

    def get(self, key: tuple) -> dict[str, Any] | None:
        return self.entries.get(key)

    def put(self, key: tuple, value: dict[str, Any]) -> None:
        self.entries[key] = value

    def mark_manual_edit(self, question_id: str) -> None:
        self.manually_edited_ids.add(str(question_id))

    def is_manually_edited(self, question_id: str) -> bool:
        return str(question_id) in self.manually_edited_ids

    def clear_for_file(self, file_hash: str) -> None:
        self.entries = {k: v for k, v in self.entries.items() if k[0] != file_hash}
        self.manually_edited_ids.clear()

    def clear_all(self) -> None:
        self.entries.clear()
        self.manually_edited_ids.clear()


def apply_vision_to_question(question, hybrid_result: dict[str, Any], *, manually_edited: bool = False) -> bool:
    """Apply a validated Hybrid OCR result onto a Question object in place.

    Returns True if the question's content/status changed (so cached solver output should be invalidated).
    Never overwrites a manually edited question.
    """
    if manually_edited:
        return False
    if hybrid_result.get("status") != STATUS_READY:
        return False
    merged = hybrid_result.get("merged") or {}
    changed = False
    new_qid = str(merged.get("question_id") or question.question_id)
    new_text = str(merged.get("question_text") or question.question_text)
    new_opts = dict(merged.get("options") or question.options)
    if (
        new_qid != question.question_id
        or new_text != question.question_text
        or new_opts != question.options
        or question.recognition_status != UNKNOWN
    ):
        changed = True
    question.question_id = new_qid
    question.question_text = new_text
    question.options = new_opts
    question.underlined_spans = list(merged.get("underlined_spans") or [])
    question.recognition_status = UNKNOWN
    question.review_tokens = []
    return changed
