"""Opt-in Vision OCR client, region extraction, adaptive compression, and validation.

Vision is NEVER invoked automatically on upload or rerun; callers must only
invoke VisionClient after an explicit user action.
"""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat
from requests.adapters import HTTPAdapter

from grading import ambiguous_reference
from llm import LLMConfig, get_config
from worksheets import LETTERS


DEFAULT_BUDGET = 15
PREPROCESS_VERSION = "v2-adaptive-jpeg-para"
VISION_PROMPT_VERSION = "v2-strict-json-verbatim"

INPUT_COST_PER_1M_VND = 2000.0
OUTPUT_COST_PER_1M_VND = 12000.0
MIN_COST_PER_REQUEST_VND = 9.0

FATAL_STATUS_CODES = {400, 401, 402, 403, 404, 422, 423}

VISION_SYSTEM_PROMPT = """You are a strict OCR transcription engine for English exam images.
Your ONLY job is to transcribe exactly what is visibly printed in the image(s).

Rules:
1. Transcribe verbatim: keep exact question numbers, punctuation, symbols, numbers, phone numbers (exact digit count including leading zeros), superscripts/ordinals (e.g. 20th, 31st), brackets (e.g. [I], [II]), and exact A-D option order.
2. Identify any underlined or bold-underlined words, phrases, or full sentences (including multi-line underlined sentences) in "underlined_spans". If an underlined word appears more than once in the visible text, specify its 1-based "occurrence" count (e.g., 1 for first occurrence, 2 for second occurrence) and include a short surrounding "context" phrase from the passage.
3. Do NOT solve the question. Do NOT select or suggest an answer.
4. Do NOT complete, guess, or invent obscured, cut-off, or illegible text. List any illegible or obscured parts in "unreadable_regions".
5. Do NOT correct grammar, spelling, or typos printed in the exam.
6. Return ONLY a single valid JSON object with this exact schema (no markdown commentary outside JSON):
{
  "question_number": "string or null",
  "question_text": "string",
  "options": {"A": "string", "B": "string", "C": "string", "D": "string"},
  "underlined_spans": [
    {"text": "string", "occurrence": 1, "context": "string"}
  ],
  "unreadable_regions": ["string"],
  "source_page": 1,
  "transcription": "full verbatim transcription of all visible text in reading order"
}
If an option letter is not visible in the image, omit it from "options". If no text is underlined, use []. If everything is legible, use []."""


class BudgetExceededError(RuntimeError):
    """Raised when the HTTP transport POST budget is exhausted."""


class FatalVisionAPIError(RuntimeError):
    """Raised on billing, auth, or Vision incompatibility errors."""


class CountedHTTPAdapter(HTTPAdapter):
    """HTTPAdapter that counts every POST at the transport layer and forbids retries."""

    def __init__(self, *, max_posts: int = DEFAULT_BUDGET, initial_posts: int = 0):
        super().__init__(max_retries=0)
        self.max_posts = max_posts
        self.post_count = initial_posts

    def send(self, request, *args, **kwargs):
        if (request.method or "").upper() == "POST":
            if self.post_count >= self.max_posts:
                raise BudgetExceededError(
                    f"Transport POST budget exhausted ({self.post_count}/{self.max_posts})."
                )
            self.post_count += 1
        return super().send(request, *args, **kwargs)


def estimate_cost_vnd(input_tokens: int, output_tokens: int) -> float:
    raw = (
        input_tokens * (INPUT_COST_PER_1M_VND / 1_000_000.0)
        + output_tokens * (OUTPUT_COST_PER_1M_VND / 1_000_000.0)
    )
    return round(max(MIN_COST_PER_REQUEST_VND, raw), 4)


def check_image_clarity(image: Image.Image) -> tuple[bool, str, dict[str, float]]:
    """Verify an image crop has enough resolution, contrast, and edge detail for OCR."""
    gray = image.convert("L")
    w, h = gray.size
    stat = ImageStat.Stat(gray)
    stddev = float(stat.stddev[0]) if stat.stddev else 0.0
    edges = gray.filter(ImageFilter.FIND_EDGES)
    if w > 6 and h > 6:
        edges = edges.crop((2, 2, w - 2, h - 2))
    edge_mean = float(ImageStat.Stat(edges).mean[0])
    metrics = {
        "width": w,
        "height": h,
        "contrast_std": round(stddev, 2),
        "edge_energy": round(edge_mean, 2),
    }
    if w < 40 or h < 18:
        return False, "image_too_small", metrics
    if stddev < 5.0:
        return False, "image_blank_or_low_contrast", metrics
    if edge_mean < 1.5:
        return False, "image_too_blurry", metrics
    return True, "ok", metrics


def trim_whitespace(image: Image.Image, *, pad: int = 8, threshold: int = 20) -> Image.Image:
    """Trim excess outer white margin while keeping a safe padding border."""
    gray = image.convert("L")
    inv = ImageOps.invert(gray).point(lambda v: 255 if v > threshold else 0)
    bbox = inv.getbbox()
    if not bbox:
        return image
    left = max(0, bbox[0] - pad)
    top = max(0, bbox[1] - pad)
    right = min(image.width, bbox[2] + pad)
    bottom = min(image.height, bbox[3] + pad)
    return image.crop((left, top, right, bottom))


def optimize_image_for_vision(
    image: Image.Image,
    *,
    max_bytes: int = 95_000,
    min_width: int = 420,
    grayscale: bool = True,
    trim: bool = True,
    fmt: str = "JPEG",
) -> tuple[str, dict[str, Any]]:
    """Adaptively trim, grayscale, compress, and only downscale if needed to stay under max_bytes."""
    orig_dims = (image.width, image.height)
    work = image.convert("L") if grayscale else image.convert("RGB")
    if trim:
        work = trim_whitespace(work, pad=8)

    save_fmt = fmt.upper()
    mime = "image/jpeg" if save_fmt == "JPEG" else ("image/webp" if save_fmt == "WEBP" else "image/png")

    if save_fmt == "PNG":
        buf = BytesIO()
        work.save(buf, format="PNG", optimize=True)
        raw = buf.getvalue()
        b64 = base64.b64encode(raw).decode("ascii")
        ok, reason, metrics = check_image_clarity(work)
        return f"data:{mime};base64,{b64}", {
            "original_dimensions": list(orig_dims),
            "final_dimensions": [work.width, work.height],
            "format": save_fmt,
            "quality": None,
            "scale": 1.0,
            "encoded_bytes": len(raw),
            "base64_bytes": len(b64),
            "clarity_ok": ok,
            "clarity_reason": reason,
            "clarity_metrics": metrics,
        }

    qualities = (90, 85, 80, 75)
    scales = (1.0, 0.85, 0.72, 0.60, 0.50)
    best_raw = None
    best_meta = None

    for scale in scales:
        if scale < 1.0:
            new_w = max(1, round(work.width * scale))
            new_h = max(1, round(work.height * scale))
            if new_w < min_width and work.width >= min_width:
                break
            candidate = work.resize((new_w, new_h), Image.Resampling.LANCZOS)
        else:
            candidate = work
        ok, reason, metrics = check_image_clarity(candidate)
        if not ok and best_raw is not None:
            break
        for q in qualities:
            buf = BytesIO()
            if save_fmt == "WEBP":
                candidate.save(buf, format="WEBP", quality=q)
            else:
                candidate.save(buf, format="JPEG", quality=q, optimize=True)
            raw = buf.getvalue()
            meta = {
                "original_dimensions": list(orig_dims),
                "final_dimensions": [candidate.width, candidate.height],
                "format": save_fmt,
                "quality": q,
                "scale": scale,
                "encoded_bytes": len(raw),
                "base64_bytes": ((len(raw) + 2) // 3) * 4,
                "clarity_ok": ok,
                "clarity_reason": reason,
                "clarity_metrics": metrics,
            }
            best_raw = raw
            best_meta = meta
            if len(raw) <= max_bytes and ok:
                b64 = base64.b64encode(raw).decode("ascii")
                meta["base64_bytes"] = len(b64)
                return f"data:{mime};base64,{b64}", meta

    assert best_raw is not None and best_meta is not None
    b64 = base64.b64encode(best_raw).decode("ascii")
    best_meta["base64_bytes"] = len(b64)
    return f"data:{mime};base64,{b64}", best_meta


def encode_image_data_url(image: Image.Image, *, fmt: str = "PNG", max_width: int = 1600) -> tuple[str, tuple[int, int], int]:
    """Encode a PIL image to a base64 data URL, resizing only if wider than max_width."""
    img = image
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, round(img.height * ratio))), Image.Resampling.LANCZOS)
    buf = BytesIO()
    save_fmt = fmt.upper()
    if save_fmt == "JPEG":
        img.convert("RGB").save(buf, format="JPEG", quality=92)
        mime = "image/jpeg"
    else:
        img.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    raw = buf.getvalue()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}", (img.width, img.height), len(raw)


def crop_pdf_regions(
    pdf_bytes: bytes,
    regions_by_page: dict[int, tuple[float, float, float, float]],
    *,
    dpi: int = 180,
    pad_pt: tuple[float, float, float, float] = (14.0, 10.0, 14.0, 12.0),
    grayscale: bool = True,
) -> list[dict[str, Any]]:
    """Crop only the specified page-point bounding boxes from a PDF."""
    if not regions_by_page:
        return []
    crops: list[dict[str, Any]] = []
    pad_l, pad_t, pad_r, pad_b = pad_pt
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_num in sorted(regions_by_page):
            if page_num < 1 or page_num > len(doc):
                raise ValueError(f"Invalid page number {page_num} for PDF with {len(doc)} pages.")
            page = doc[page_num - 1]
            x0, y0, x1, y1 = regions_by_page[page_num]
            rect = pymupdf.Rect(
                max(page.rect.x0, x0 - pad_l),
                max(page.rect.y0, y0 - pad_t),
                min(page.rect.x1, x1 + pad_r),
                min(page.rect.y1, y1 + pad_b),
            )
            if rect.is_empty or rect.width < 2 or rect.height < 2:
                raise ValueError(f"Empty crop rect on page {page_num}: {rect}")
            cs = pymupdf.csGRAY if grayscale else pymupdf.csRGB
            pix = page.get_pixmap(dpi=dpi, clip=rect, colorspace=cs)
            mode = "L" if grayscale else "RGB"
            img = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
            del pix
            ok, reason, metrics = check_image_clarity(img)
            crops.append(
                {
                    "page_number": page_num,
                    "rect_pt": (round(rect.x0, 2), round(rect.y0, 2), round(rect.x1, 2), round(rect.y1, 2)),
                    "image": img,
                    "clarity_ok": ok,
                    "clarity_reason": reason,
                    "clarity_metrics": metrics,
                }
            )
    return crops


UNDERLINE_QUERY_RE = re.compile(
    r"\b(?:underlined\s+(?:sentence|word|phrase|part)|word\s+['\"“”]?[a-z]+['\"“”]?\s+in\s+paragraph)\b",
    re.I,
)
PARAGRAPH_REF_RE = re.compile(r"\bparagraph\s+(\d{1,2})\b", re.I)
DIRECTION_LINE_RE = re.compile(r"^(?:read\s+the\s+following|mark\s+the\s+letter|questions?\s+\d+)", re.I)
TERMINAL_PUNCT_RE = re.compile(r"[.?!][\"'”’)\]]*$")


def needs_passage_visual(question) -> bool:
    """Return True when resolving the question requires seeing visual emphasis in its passage."""
    if not getattr(question, "passage_by_page", None):
        return False
    if ambiguous_reference(question):
        return True
    return bool(UNDERLINE_QUERY_RE.search(getattr(question, "question_text", "") or ""))


def segment_passage_paragraphs(
    ordered_lines: list[tuple[int, str, tuple[float, float, float, float]]],
) -> list[list[tuple[int, str, tuple[float, float, float, float]]]]:
    """Segment passage lines into paragraphs using combined layout + punctuation signals.

    A new paragraph starts when:
    - Vertical gap between consecutive lines on the same page > 1.35 * median line height, OR
    - Left margin is indented (> 10 pt) AND the previous line ended with sentence punctuation
      or ended noticeably short of the right margin (prevents false splits on jittery scan wraps).
    """
    if not ordered_lines:
        return []
    left_margins: dict[int, float] = {}
    right_margins: dict[int, float] = {}
    for pnum, _, box in ordered_lines:
        left_margins[pnum] = min(left_margins.get(pnum, box[0]), box[0])
        right_margins[pnum] = max(right_margins.get(pnum, box[2]), box[2])
    heights = [max(4.0, b[3] - b[1]) for _, _, b in ordered_lines]
    med_h = sorted(heights)[len(heights) // 2]

    paragraphs: list[list[tuple[int, str, tuple[float, float, float, float]]]] = []
    for i, item in enumerate(ordered_lines):
        if i == 0:
            paragraphs.append([item])
            continue
        pnum, _, box = item
        prev_pnum, prev_text, prev_box = ordered_lines[i - 1]
        is_gap = (pnum == prev_pnum) and ((box[1] - prev_box[3]) > 1.35 * med_h)
        is_indented = (box[0] - left_margins[pnum]) > 10.0
        prev_ended_sentence = bool(TERMINAL_PUNCT_RE.search(prev_text.strip()))
        prev_short_line = (right_margins[prev_pnum] - prev_box[2]) > 28.0
        # Require indentation to be corroborated by sentence end or short previous line
        if is_gap or (is_indented and (prev_ended_sentence or prev_short_line)):
            paragraphs.append([item])
        else:
            paragraphs[-1].append(item)
    return paragraphs


def _boxes_to_page_regions(
    lines: list[tuple[int, str, tuple[float, float, float, float]]],
) -> dict[int, tuple[float, float, float, float]]:
    regions: dict[int, tuple[float, float, float, float]] = {}
    for pnum, _, box in lines:
        if pnum not in regions:
            regions[pnum] = box
        else:
            x0, y0, x1, y1 = regions[pnum]
            regions[pnum] = (min(x0, box[0]), min(y0, box[1]), max(x1, box[2]), max(y1, box[3]))
    return regions


def find_passage_regions(pages: list, question, *, context_level: int = 2) -> dict[int, tuple[float, float, float, float]]:
    """Locate bounding boxes for a question's passage using progressive context expansion.

    - Level 1: Isolated target paragraph N (only if segmentation is high-confidence & ends on sentence boundary).
    - Level 2 (default): Target paragraph + full neighboring paragraphs (or full relevant half/page) to avoid cut-offs.
    - Level 3: Full passage region across its page(s).
    """
    page_map = {p.number: p for p in pages}
    passage_by_page = getattr(question, "passage_by_page", None) or {}
    ordered_lines: list[tuple[int, str, tuple[float, float, float, float]]] = []
    for page_num in sorted(passage_by_page):
        passage_text = passage_by_page[page_num]
        page = page_map.get(page_num)
        if not page or not page.lines:
            continue
        wanted = {line.strip() for line in passage_text.splitlines() if line.strip()}
        page_lines = page.text.splitlines()
        in_directions = True
        for idx, raw_line in enumerate(page_lines):
            stripped = raw_line.strip()
            if idx < len(page.lines) and page.lines[idx] and stripped in wanted:
                if in_directions and DIRECTION_LINE_RE.match(stripped):
                    continue
                if in_directions and re.search(r"indicate the (?:best|correct) answer|answer sheet", stripped, re.I):
                    continue
                in_directions = False
                ordered_lines.append((page_num, stripped, tuple(page.lines[idx]["box"])))

    if not ordered_lines:
        return {}

    if context_level >= 3:
        return _boxes_to_page_regions(ordered_lines)

    m = PARAGRAPH_REF_RE.search(getattr(question, "question_text", "") or "")
    if m:
        target_para = int(m.group(1))
        paragraphs = segment_passage_paragraphs(ordered_lines)
        high_conf = (
            1 <= target_para <= len(paragraphs)
            and len(paragraphs[target_para - 1]) >= 2
            and bool(TERMINAL_PUNCT_RE.search(paragraphs[target_para - 1][-1][1].strip()))
        )
        if context_level == 1 and high_conf:
            return _boxes_to_page_regions(paragraphs[target_para - 1])

        if high_conf:
            # Level 2: include preceding and following paragraph to guarantee no mid-paragraph cut-off
            start_p = max(0, target_para - 2)
            end_p = min(len(paragraphs), target_para + 1)
            selected = [line for p in paragraphs[start_p:end_p] for line in p]
            return _boxes_to_page_regions(selected)

        # Fallback to Level 3 (full passage region) when paragraph boundaries are uncertain
        return _boxes_to_page_regions(ordered_lines)

    return _boxes_to_page_regions(ordered_lines)


def build_question_crops(
    pdf_bytes: bytes,
    pages: list,
    question,
    *,
    dpi: int = 180,
    include_passage: bool | None = None,
) -> list[dict[str, Any]]:
    """Extract minimal cropped image regions for a question (and its passage if underline/reference needed)."""
    crops: list[dict[str, Any]] = []
    q_regions = dict(getattr(question, "regions", None) or {})
    if q_regions:
        q_crops = crop_pdf_regions(
            pdf_bytes,
            q_regions,
            dpi=dpi,
            pad_pt=(12.0, 3.0, 12.0, 3.0),
            grayscale=True,
        )
        for c in q_crops:
            c["role"] = "question"
            crops.append(c)

    want_passage = needs_passage_visual(question) if include_passage is None else include_passage
    if want_passage:
        p_regions = find_passage_regions(pages, question)
        if p_regions:
            p_crops = crop_pdf_regions(
                pdf_bytes,
                p_regions,
                dpi=min(dpi, 180),
                pad_pt=(10.0, 6.0, 10.0, 6.0),
                grayscale=True,
            )
            for c in p_crops:
                c["role"] = "passage"
                crops.append(c)
    return crops


def _extract_json_block(raw_text: str) -> str:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        return fence.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def validate_vision_json(raw_text: str, *, default_page: int | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate structured Vision transcription output before using it."""
    errors: list[str] = []
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None, ["empty_response"]
    block = _extract_json_block(raw_text)
    try:
        data = json.loads(block)
    except ValueError as exc:
        return None, [f"invalid_json: {exc}"]
    if not isinstance(data, dict):
        return None, ["json_not_object"]

    required = [
        "question_number",
        "question_text",
        "options",
        "underlined_spans",
        "unreadable_regions",
        "source_page",
        "transcription",
    ]
    for key in required:
        if key not in data:
            errors.append(f"missing_field:{key}")

    qnum = data.get("question_number")
    if qnum is not None:
        if isinstance(qnum, int):
            qnum = str(qnum)
        elif isinstance(qnum, str):
            qnum = qnum.strip().rstrip(".)") or None
        else:
            errors.append("invalid_question_number_type")
            qnum = None

    qtext = data.get("question_text", "")
    if not isinstance(qtext, str):
        errors.append("invalid_question_text_type")
        qtext = ""
    else:
        qtext = qtext.strip()

    raw_options = data.get("options")
    clean_options: dict[str, str] = {}
    if not isinstance(raw_options, dict):
        errors.append("invalid_options_type")
    else:
        for k, v in raw_options.items():
            key_norm = str(k).strip().upper().rstrip(".)")
            if key_norm not in LETTERS:
                errors.append(f"unexpected_option_key:{k}")
                continue
            if v is None:
                continue
            if not isinstance(v, str):
                errors.append(f"invalid_option_value:{key_norm}")
                continue
            val = v.strip()
            if val:
                clean_options[key_norm] = val

    raw_underlined = data.get("underlined_spans")
    clean_underlined: list[dict[str, Any]] = []
    if not isinstance(raw_underlined, list):
        errors.append("invalid_underlined_spans_type")
    else:
        for item in raw_underlined:
            if isinstance(item, str) and item.strip():
                clean_underlined.append({"text": " ".join(item.split()), "occurrence": None, "context": ""})
            elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                occ = item.get("occurrence")
                if occ is not None and not isinstance(occ, int):
                    occ = None
                ctx = item.get("context", "")
                clean_underlined.append(
                    {
                        "text": " ".join(item["text"].split()),
                        "occurrence": occ,
                        "context": " ".join(ctx.split()) if isinstance(ctx, str) else "",
                    }
                )
            else:
                errors.append("invalid_underlined_span_item")

    raw_unreadable = data.get("unreadable_regions")
    clean_unreadable: list[str] = []
    if not isinstance(raw_unreadable, list):
        errors.append("invalid_unreadable_regions_type")
    else:
        for item in raw_unreadable:
            if isinstance(item, str) and item.strip():
                clean_unreadable.append(item.strip())

    source_page = data.get("source_page", default_page)
    if isinstance(source_page, str) and source_page.isdigit():
        source_page = int(source_page)
    elif isinstance(source_page, list) and all(isinstance(p, int) for p in source_page):
        pass
    elif source_page is not None and not isinstance(source_page, int):
        errors.append("invalid_source_page_type")
        source_page = default_page

    transcription = data.get("transcription", "")
    if not isinstance(transcription, str):
        errors.append("invalid_transcription_type")
        transcription = ""
    else:
        transcription = transcription.strip()

    if not transcription and not qtext and not clean_options:
        errors.append("empty_transcription_content")

    validated = {
        "question_number": qnum,
        "question_text": qtext,
        "options": clean_options,
        "underlined_spans": clean_underlined,
        "unreadable_regions": clean_unreadable,
        "source_page": source_page,
        "transcription": transcription,
    }
    if errors:
        return None, errors
    return validated, []


@dataclass
class VisionClient:
    """Counted, zero-retry Vision client reusing the project's Vilao config."""

    config: LLMConfig = field(default_factory=get_config)
    max_posts: int = DEFAULT_BUDGET
    log_path: Path | None = None
    timeout: tuple[int, int] = (10, 60)

    def __post_init__(self):
        existing = 0
        if self.log_path and self.log_path.is_file():
            existing = sum(1 for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip())
        self.adapter = CountedHTTPAdapter(max_posts=self.max_posts, initial_posts=existing)
        self.session = requests.Session()
        self.session.mount("https://", self.adapter)
        self.session.mount("http://", self.adapter)

    @property
    def post_count(self) -> int:
        return self.adapter.post_count

    def transcribe_images(
        self,
        images: list[tuple[int, Image.Image]],
        *,
        label: str,
        user_instruction: str,
        max_tokens: int = 1024,
        img_format: str = "JPEG",
        adaptive_max_bytes: int | None = 95_000,
    ) -> dict[str, Any]:
        """Send one or more cropped images in a single Vision POST request."""
        if not self.config.api_key and self.config.provider == "vilao":
            raise FatalVisionAPIError("Missing VILAO_API_KEY.")

        content_parts: list[dict[str, Any]] = [{"type": "text", "text": user_instruction}]
        dims: list[list[int]] = []
        orig_dims: list[list[int]] = []
        opt_metas: list[dict[str, Any]] = []
        image_bytes_total = 0
        base64_bytes_total = 0
        pages: list[int] = []
        per_image_budget = (
            max(20_000, adaptive_max_bytes // max(1, len(images)))
            if adaptive_max_bytes
            else None
        )
        t_opt_start = time.perf_counter()
        for page_num, img in images:
            orig_dims.append([img.width, img.height])
            if per_image_budget is not None:
                data_url, meta = optimize_image_for_vision(
                    img, max_bytes=per_image_budget, fmt=img_format
                )
                w, h = meta["final_dimensions"]
                nbytes = meta["encoded_bytes"]
                b64_n = meta["base64_bytes"]
                opt_metas.append(meta)
            else:
                data_url, (w, h), nbytes = encode_image_data_url(img, fmt=img_format)
                b64_n = len(data_url.split(",", 1)[1])
            dims.append([w, h])
            image_bytes_total += nbytes
            base64_bytes_total += b64_n
            pages.append(page_num)
            content_parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": data_url},
                }
            )
        opt_elapsed = round(time.perf_counter() - t_opt_start, 4)

        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": VISION_SYSTEM_PROMPT},
                {"role": "user", "content": content_parts},
            ],
            "max_tokens": max_tokens,
            "temperature": 0,
            "stream": False,
        }
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self.config.api_key}",
        }

        url = f"{self.config.base_url}/chat/completions"
        started = time.perf_counter()
        record: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "label": label,
            "pages": pages,
            "model": self.config.model,
            "original_dimensions": orig_dims,
            "image_dimensions": dims,
            "image_bytes": image_bytes_total,
            "base64_bytes": base64_bytes_total,
            "payload_bytes": len(body_bytes),
            "optimization_s": opt_elapsed,
            "optimization_meta": opt_metas,
            "timeout_config": list(self.timeout),
            "post_index": self.post_count + 1,
        }
        try:
            resp = self.session.post(
                url,
                headers=headers,
                data=body_bytes,
                timeout=self.timeout,
                allow_redirects=False,
            )
            latency = round(time.perf_counter() - started, 3)
            record["latency_s"] = latency
            record["status_code"] = resp.status_code
        except BudgetExceededError:
            raise
        except requests.RequestException as exc:
            record["latency_s"] = round(time.perf_counter() - started, 3)
            record["status_code"] = None
            record["error"] = f"request_exception:{type(exc).__name__}"
            self._append_log(record)
            return record

        if resp.status_code != 200:
            snippet = resp.text[:400]
            record["error"] = f"http_{resp.status_code}"
            record["error_snippet"] = snippet
            self._append_log(record)
            if resp.status_code in FATAL_STATUS_CODES:
                raise FatalVisionAPIError(f"Fatal HTTP {resp.status_code} from Vision API.")
            return record

        try:
            body = resp.json()
        except ValueError:
            record["error"] = "non_json_http_response"
            self._append_log(record)
            return record

        usage = body.get("usage") or {}
        in_tok = int(usage.get("prompt_tokens") or 0)
        out_tok = int(usage.get("completion_tokens") or 0)
        record["input_tokens"] = in_tok
        record["output_tokens"] = out_tok
        record["total_tokens"] = int(usage.get("total_tokens") or (in_tok + out_tok))
        record["estimated_cost_vnd"] = estimate_cost_vnd(in_tok, out_tok)
        actual_cost = (
            usage.get("cost")
            or body.get("cost")
            or resp.headers.get("x-cost")
            or resp.headers.get("x-request-cost")
        )
        record["actual_cost"] = actual_cost
        record["response_model"] = body.get("model")

        choices = body.get("choices") or []
        raw_content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            raw_content = msg.get("content") or ""
            record["finish_reason"] = choices[0].get("finish_reason")
        record["raw_content"] = raw_content

        default_page = pages[0] if len(pages) == 1 else pages
        parsed, val_errors = validate_vision_json(raw_content, default_page=default_page)
        record["validated"] = parsed
        record["validation_errors"] = val_errors
        self._append_log(record)
        return record

    def _append_log(self, record: dict[str, Any]) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_synthetic_probe_image(secret_code: str = "KQX-7942-VNP") -> tuple[Image.Image, dict[str, Any]]:
    """Create a small synthetic exam image for Vision API verification."""
    img = Image.new("RGB", (980, 420), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=24)
    small_font = ImageFont.load_default(size=18)

    lines = [
        f"Code: {secret_code}",
        "Question 41. The manager reviewed the report before sending the",
        "report to the board of directors on Friday.",
        "A. draft",
        "B. summary",
        "C. schedule",
        "D. invoice",
    ]
    y = 28
    draw.text((40, y), lines[0], fill="black", font=small_font)
    y += 46
    draw.text((40, y), lines[1], fill="black", font=font)
    y += 40
    draw.text((40, y), lines[2], fill="black", font=font)
    bbox = draw.textbbox((40, y), "report", font=font)
    draw.line([(bbox[0], bbox[3] + 3), (bbox[2], bbox[3] + 3)], fill="black", width=3)
    y += 56
    for opt in lines[3:]:
        draw.text((60, y), opt, fill="black", font=font)
        y += 42

    expected = {
        "secret_code": secret_code,
        "question_number": "41",
        "question_text": "The manager reviewed the report before sending the report to the board of directors on Friday.",
        "options": {"A": "draft", "B": "summary", "C": "schedule", "D": "invoice"},
        "underlined_word": "report",
        "underlined_occurrence": 2,
    }
    return img, expected
