"""Session-local worksheet extraction. These pages never enter the document index."""

import re
from contextlib import ExitStack
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from page_layout import FOOTNOTE, native_columns
from pdf_ocr import OcrError, open_ocr


MAX_MB = 12
MAX_PAGES = 12
MAX_PIXELS = 16_000_000
MAX_QUESTIONS = 200
LETTERS = "ABCD"
UNKNOWN = "Chưa xác nhận"
BLANK = "Bỏ trống"


@dataclass
class Page:
    number: int
    text: str
    method: str
    words: list = field(default_factory=list)
    original: str = ""
    lines: list = field(default_factory=list)
    preview: str = ""
    size: tuple = ()
    attempts: int = 0


@dataclass
class Question:
    question_id: str
    question_text: str
    options: dict[str, str]
    passage: str
    student_answer: str | None
    page_number: int
    end_page: int
    recognition_status: str
    bounding_box: tuple | None = None
    ocr_confidence: float | None = None
    part: int | None = None
    passage_by_page: dict[int, str] = field(default_factory=dict)
    repeated_options: set[str] = field(default_factory=set)
    regions: dict[int, tuple] = field(default_factory=dict)
    review_tokens: list[str] = field(default_factory=list)
    underlined_spans: list[dict] = field(default_factory=list)

    @property
    def needs_passage(self):
        if re.search(r"\b(?:passage|according to the text|paragraph \d|đoạn văn)\b", self.question_text, re.I):
            return True
        return bool(re.match(r"^read (?:the |this |each )?", self.passage, re.I))

    @property
    def passage_page(self):
        return next(iter(self.passage_by_page), None)


def deskew(gray):
    """Text lines make sharp horizontal peaks when the page is level."""
    sample = gray.copy()
    sample.thumbnail((600, 600))
    ink = ImageOps.invert(sample)

    def score(angle):
        rotated = ink.rotate(angle, expand=True)
        rows = rotated.resize((1, rotated.height), Image.Resampling.BOX).tobytes()
        return sum((a - b) ** 2 for a, b in zip(rows, rows[1:]))

    scores = {angle: score(angle) for angle in range(-6, 7)}
    best = max(scores, key=scores.get)
    if scores[best] > 1.3 * scores[0]:
        return gray.rotate(best, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC)
    return gray


def image_pdf(data, suffix):
    with Image.open(BytesIO(data)) as image:
        expected = "PNG" if suffix == ".png" else "JPEG"
        if image.format != expected or image.width * image.height > MAX_PIXELS:
            raise ValueError("Hãy kiểm tra định dạng ảnh và giảm ảnh xuống tối đa 16 megapixel.")
        image.thumbnail((2800, 2800))
        image = ImageOps.exif_transpose(image)
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba.getchannel("A"))
        image.thumbnail((2200, 2800))
        gray = deskew(ImageOps.autocontrast(image.convert("L")))
        buffer = BytesIO()
        gray.save(buffer, "PDF", resolution=180, quality=95)
        return buffer.getvalue()


def extract_pages(filename, data, progress=None):
    suffix = Path(filename).suffix.lower()
    if not data or len(data) > MAX_MB * 1024 * 1024:
        raise ValueError(f"Chọn tệp có nội dung và tối đa {MAX_MB} MB.")
    if suffix in (".jpg", ".jpeg", ".png"):
        data = image_pdf(data, suffix)
    elif suffix != ".pdf" or not data.startswith(b"%PDF-"):
        raise ValueError("Chọn đúng tệp PDF, JPG, JPEG hoặc PNG.")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("Hãy mở khóa PDF trên máy rồi đính kèm lại.")
        count = len(reader.pages)
    except PdfReadError as exc:
        raise ValueError("Không đọc được cấu trúc PDF. Hãy xuất lại tệp rồi thử lại.") from exc
    if not 1 <= count <= MAX_PAGES:
        raise ValueError(f"Hãy tách bài thành từng phần từ 1 đến {MAX_PAGES} trang.")
    pages = []
    with ExitStack() as resources:
        recognize = None
        for n, page in enumerate(reader.pages, 1):
            if progress:
                progress(n, count, "Đọc trang")
            try:
                text = page.extract_text() or ""
            except (PdfReadError, ValueError, TypeError, KeyError):
                text = ""
            result = {}
            words = []
            method = "Văn bản"
            # A printed page number alone does not make a scan searchable.
            if (not text.strip() or text.strip().isdigit()) and page.get("/Contents"):
                method = "OCR"
                if progress:
                    progress(n, count, method)
                if recognize is None:
                    recognize = resources.enter_context(open_ocr(data, layout=True))
                try:
                    result = recognize(n)
                except OcrError as exc:
                    raise OcrError(f"Trang {n}. {exc}") from exc
                text, words = result["text"], result["words"]
            elif text and len(text) <= 30000:
                result["original"] = text
                text = native_columns(page, text)
            if len(text) > 30000:
                raise ValueError(f"Trang {n} quá nhiều chữ. Hãy tách thành các trang ngắn hơn.")
            pages.append(Page(n, text.strip(), method, words, original=result.get("original", text),
                              lines=result.get("lines", []), preview=result.get("preview", ""),
                              size=tuple(result.get("size", ())), attempts=result.get("attempts", 0)))
    return pages


PART = re.compile(r"^part\s*([1-7])\b", re.I)
GROUP = re.compile(r"^(?:questions?|câu)\s*\d+\s*(?:[-–—]|to|đến)\s*\d+", re.I)
DIRECTIONS = re.compile(r"^(?:read (?:the |this |each )?(?:following |passage|text|article|notice|email)|mark the letter)", re.I)
FOOTER = re.compile(r"^(?:trang|page)\s*\d+\s*(?:/|of)\s*\d+", re.I)
START = re.compile(r"^(?:(?:question|câu|q)\s*(\d{1,3}|\?)(?=[\s.,):\-]|$)[.,):\-]?|(\d{1,3})[.):\-])\s*(.*)", re.I)
OPTION = re.compile(r"(?<!\S)(?:(?:\[[xX]\]|[✓✔☑])\s*)?(?:\(([A-D])\)|([A-D])[.,):>=])\s*")
ORDER_LINE = re.compile(r"^([A-D])[^a-zA-Z0-9\s]?([a-e](?:\s*[-–—]\s*[a-e]){2,})$")
ANSWER = re.compile(r"^(?:my answer|student answer|em chọn|tôi chọn)\s*[:=-]?\s*([A-D])\s*$", re.I)


def question_box(page, question_id):
    # A box for the number anchors the question even when it spans pages.
    for x0, y0, x1, y1, token in page.words:
        if token.rstrip(".):") == question_id:
            return x0, y0, x1, y1
    return None


def parse_questions(pages):
    """Keep page order and associate a passage with the following numbered group."""
    questions = []
    passage = {}
    marks = []
    current = None
    part = None
    active_option = None
    labelled = False
    confidences = []
    for page in pages:
        for position, raw in enumerate(page.text.splitlines()):
            line = raw.strip()
            if not line or FOOTER.match(line) or FOOTNOTE.search(line) or not any(c.isalnum() for c in line):
                continue
            if re.fullmatch(r"[-—–\s]*THE END[-—–\s]*", line, re.I):
                break
            if DIRECTIONS.match(line):
                current = None
                passage = {page.number: [line]}
                continue
            section = PART.match(line)
            if section and int(section[1]) == part and current and len(current.options) < 4:
                continue
            if section or GROUP.match(line) or re.match(r"^(?:passage|text|transcript|đoạn văn)\s*:", line, re.I):
                if section:
                    part = int(section[1])
                    # "Part 1: Grammar" in a general English exam is not TOEIC Listening.
                    if part < 5 and re.search(r"\b(grammar|vocabulary|reading|use of english)\b", line, re.I):
                        part = None
                current = None
                passage = {} if section or GROUP.match(line) else {page.number: [line]}
                continue
            # A label with no legible number is an independent review item.
            if re.match(r"^(?:Question|Câu)\s*[.:)]\s+", line, re.I):
                line = re.sub(r"^\w+\s*[.:)]", "Question ?", line)
            start = START.match(line)
            # In a consistently labelled exam, OCR can read B. as 8. or D. as 1.
            # Keep the damaged line for review instead of creating a new question.
            if start and start[2] and current and current.options and labelled:
                if current.question_id.isdigit() and int(start[2]) <= int(current.question_id):
                    start = None
            if start:
                numbered, bare, line = start.groups()
                if current and active_option and current.end_page < page.number and (
                        (numbered or bare) == current.question_id and
                        re.fullmatch(r"\(?continued\)?[.:]?", line, re.I)):
                    continue
                labelled = bool(numbered)
                qid = numbered or bare
                if qid == "?":
                    qid = f"?{page.number}-{len(questions) + 1}"
                if len(questions) >= MAX_QUESTIONS:
                    raise ValueError(f"Hãy tách bài thành nhóm tối đa {MAX_QUESTIONS} câu.")
                marks.append(set())
                confidences.append([])
                sections = {n: "\n".join(lines) for n, lines in passage.items()}
                current = Question(qid, "", {}, "\n".join(sections.values()), None, page.number,
                                   page.number, UNKNOWN, question_box(page, qid),
                                   passage_by_page=sections, part=part)
                questions.append(current)
                active_option = None
            if current is None:
                passage.setdefault(page.number, []).append(line)
                continue
            current.end_page = page.number
            if position < len(page.lines) and page.lines[position]:
                info = page.lines[position]
                left, top, right, bottom = info["box"]
                x, y, x2, y2 = current.regions.get(page.number, info["box"])
                current.regions[page.number] = (min(x, left), min(y, top), max(x2, right), max(y2, bottom))
                confidences[-1].append(info["confidence"])
                current.review_tokens.extend(info["unknown"])
            answer = ANSWER.fullmatch(line)
            if answer:
                marks[-1].add(answer[1].upper())
                continue
            # Lowercase a., b., ... are often sentences to reorder, not choices.
            # Accept a noisy separator only when the entire line is an ordering option.
            order = ORDER_LINE.fullmatch(line)
            if order:
                line = f"{order[1]}. {order[2]}"
            elif re.match(r"^[A-D]\s+\S", line) and (
                    active_option or "blank" in current.passage.lower() or f"({current.question_id})" in current.passage):
                expected = LETTERS[len(current.options)] if len(current.options) < 4 else ""
                if line[0] == expected:
                    line = line[0] + ". " + line[2:]
            elif (not re.search(r"arrangement|reorder|put .+ in order|sắp xếp", current.passage, re.I)
                  and not re.match(r"^a[.)]\s", current.question_text) and re.match(r"^[a-d][.)]\s", line)):
                line = re.sub(r"(?<!\S)([a-d])(?=[.)]\s)", lambda m: m[1].upper(), line)
            line = re.sub(r"^[._‘’'](?=[A-D][.)])", "", line)
            options = list(OPTION.finditer(line))
            leading = line[:options[0].start()] if options else line
            if active_option:
                current.options[active_option] = (current.options[active_option] + " " + leading).strip()
            else:
                current.question_text = (current.question_text + " " + leading).strip()
            for index, match in enumerate(options):
                active_option = (match[1] or match[2]).upper()
                end = options[index + 1].start() if index + 1 < len(options) else len(line)
                value = line[match.end():end].strip()
                if active_option in current.options:
                    current.repeated_options.add(active_option)
                    value = current.options[active_option] + " / " + value
                current.options[active_option] = value
                if match[0].lstrip().startswith(("[", "✓", "✔", "☑")):
                    marks[-1].add(active_option)
    for q, candidates, scores in zip(questions, marks, confidences):
        if scores:
            q.ocr_confidence = round(sum(scores) / len(scores), 1)
            q.bounding_box = q.regions.get(q.page_number)
        if len(candidates) == 1:
            q.student_answer = next(iter(candidates))
        identifier = re.escape(q.question_id)
        blank = re.search(rf"\(\s*{identifier}\s*\)", q.passage)
        if q.part == 6 and not blank:
            blank = re.search(rf"[-—_]+\s*{identifier}(?!\d)", q.passage)
        if not q.question_text and blank:
            q.question_text = f"Điền vào chỗ trống số {q.question_id}."
        if q.question_id.startswith("?"):
            q.recognition_status = "Không đọc được số câu"
        elif q.repeated_options or not q.question_text or not all(q.options.get(k) for k in LETTERS):
            q.student_answer = None
            q.recognition_status = "Thiếu đề hoặc lựa chọn"
        elif re.search(r"arrangement|reorder|put .+ in order|sắp xếp", q.passage, re.I):
            # Do not reconstruct a missing letter in a sequence from other options.
            labels = re.findall(r"(?:^|\s)([a-e])[.,]\s", q.question_text)
            if labels and any(sorted(re.findall("[a-e]", value)) != sorted(labels)
                              or re.search(r"[^a-e\s.\-–—]", value)
                              for value in q.options.values()):
                q.recognition_status = "Thứ tự lựa chọn chưa rõ"
        if q.recognition_status == UNKNOWN:
            # Do not send unreadable options, broken blanks, or low-quality OCR.
            choices = list(q.options.values())
            incomplete = any(not re.search(r"\w", v) or re.fullmatch(r"[_?.…-]+", v) for v in choices)
            if incomplete or len({v.strip().casefold() for v in choices}) < 4:
                q.recognition_status = "Lựa chọn trống hoặc giống nhau"
            elif scores and re.search(r"\bunderlined sentence\b", q.question_text, re.I):
                q.recognition_status = "Cần đối chiếu câu gạch chân"
            elif q.review_tokens or (scores and q.ocr_confidence < 60):
                q.recognition_status = "Cần đối chiếu chữ OCR"
            elif q.needs_passage and not q.passage.strip():
                q.recognition_status = "Thiếu đoạn đọc"
            elif scores and (re.search(r'\b\d+[%°"]', q.question_text) or
                             re.search(r"\[\s*[l1]+\s*\]", " ".join(choices))):
                q.recognition_status = "Cần đối chiếu ký hiệu"
    return questions
