"""Read documents, split them into chunks and rank relevant passages locally."""

import math
import re
import unicodedata
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from pdf_ocr import OcrError, open_ocr


class EmptyDocumentError(ValueError):
    """The file was readable but contained no indexable text."""


@dataclass(frozen=True)
class Chunk:
    filename: str
    page: int | None
    text: str
    excerpt: str | None = None
    heading: str | None = None

    @property
    def source_label(self) -> str:
        if self.page is None:
            return self.filename
        return f"{self.filename} · Trang {self.page}"


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float


STOPWORDS = set(
    "toi ban minh ho cho va la cua co nhung cac duoc nay do thi gi "
    "nao bao nhieu the nao mot trong den khi can phai ve voi o "
    "tai tu theo xin cong ty nhan vien se khong nhu neu "
    "a an and did do does how i is it should the use what you".split()
)
PART_NUMBER = re.compile(r"\bpart\s+([1-7])\b")
PART_HEADING = re.compile(r"(?im)(?=^part[ \t]+[1-7][ \t]+\S)")
MARKDOWN_HEADING = re.compile(r"(?m)(?=^#{1,6}[ \t]+\S)")
NUMBERED_TEXT_HEADING = re.compile(r"(?m)(?=^\[\d+\][ \t]+\S)")
PART_SECTION = re.compile(r"^(?:#{1,6}\s+(?:\d+\.\s+)?)?part\s+([1-7])\b", re.IGNORECASE)
TEXT_TOPIC = re.compile(r"\n[ \t]*\n([^\n.!?]{3,95})\n(?=\S[^\n]{23})")


def normalized_words(text: str) -> list[str]:
    """Make matching work even when Vietnamese questions omit accents."""
    normalized = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    plain = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    plain = PART_NUMBER.sub(r"toeicpart\1", plain)
    return re.findall(r"[^\W_]+", plain)


def tokenize(text: str) -> list[str]:
    return [token for token in normalized_words(text) if token not in STOPWORDS]


def split_text(text: str, size: int = 150, overlap: int = 25) -> list[str]:
    return [" ".join(passage.split()) for passage in _split_passages(text, size, overlap)]


def _split_passages(text: str, size: int = 150, overlap: int = 25) -> list[str]:
    if not 0 <= overlap < size:
        raise ValueError("overlap must be between 0 and size - 1")

    words = list(re.finditer(r"\S+", text))
    passages = []
    for start in range(0, len(words), size - overlap):
        end = min(start + size, len(words))
        passages.append(text[words[start].start():words[end - 1].end()])
        if end == len(words):
            break
    return passages


def _section_heading(section: str, extension: str) -> str | None:
    first_line = section.lstrip().split("\n", 1)[0].strip()
    if extension == ".md":
        match = re.match(r"^#{1,6}\s+(.+?)\s*#*$", first_line)
        return match[1] if match else None
    if extension == ".pdf":
        return first_line if PART_SECTION.match(first_line) else None
    match = re.match(r"^\[\d+\]\s+(.+)$", first_line)
    return match[1] if match else None


def pdf_pages(content, on_progress):
    reader = PdfReader(BytesIO(content))
    total = len(reader.pages)
    with ExitStack() as resources:
        recognize = None
        for number, page in enumerate(reader.pages, 1):
            if on_progress:
                on_progress(number, total, "Đang đọc")
            text = page.extract_text() or ""
            if not text.strip() and page.get("/Contents"):
                if on_progress:
                    on_progress(number, total, "Đang OCR")
                if recognize is None:
                    recognize = resources.enter_context(open_ocr(content))
                try:
                    text = recognize(number)
                except OcrError as exc:
                    raise OcrError(f"Trang {number}/{total}. {exc}") from exc
            yield text


def text_sections(text):
    """Keep unnumbered topic lines and their following paragraph together."""
    if NUMBERED_TEXT_HEADING.search(text):
        return [(section, None) for section in NUMBERED_TEXT_HEADING.split(text)]
    topics = list(TEXT_TOPIC.finditer(text))
    if len(topics) < 2:
        return [(text, None)]
    # The introductory lines belong to the first section.
    starts = [0] + [m.start(1) for m in topics[1:]] + [len(text)]
    return [(text[starts[i]:starts[i+1]], match[1]) for i, match in enumerate(topics)]


def section_passages(section, heading):
    # A short tail often contains the answer or a limit on the rule above it.
    if heading and len(section.split()) <= 180:
        return [section.strip()]
    return _split_passages(section)


def read_document(filename: str, content: bytes, on_progress=None) -> list[Chunk]:
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        pages = pdf_pages(content, on_progress)
    elif extension in {".txt", ".md"}:
        pages = [content.decode("utf-8-sig")]
    else:
        raise ValueError("Định dạng hỗ trợ: PDF, TXT và MD.")

    chunks = []
    for page_number, text in enumerate(pages, start=1):
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        page = page_number if extension == ".pdf" else None
        if extension == ".md":
            sections = [(s, None) for s in MARKDOWN_HEADING.split(text)]
        elif extension == ".pdf":
            sections = [(s, None) for s in PART_HEADING.split(text)]
        else:
            sections = text_sections(text)
        for section, label in sections:
            heading = label or _section_heading(section, extension)
            for excerpt in section_passages(section, heading):
                topic = TEXT_TOPIC.search(excerpt) if extension == ".txt" and heading is None else None
                title = heading or (topic[1] if topic else None)
                chunks.append(Chunk(filename, page, " ".join(excerpt.split()), excerpt, title))

    if not chunks:
        raise EmptyDocumentError(f"{filename}: không tìm thấy văn bản có thể lập chỉ mục.")
    return chunks


def load_directory(directory: Path) -> list[Chunk]:
    chunks = []
    for path in sorted(directory.iterdir()):
        if path.suffix.lower() in {".pdf", ".txt", ".md"} and path.is_file():
            chunks.extend(read_document(path.name, path.read_bytes()))
    return chunks


def phrases(words):
    """Keep function words in phrases such as 'do you mind' and 'used to'."""
    return {tuple(words[i:i+n]) for n in (2, 3, 4) for i in range(len(words)-n+1)}


def topic_terms(words):
    # Common query framing is weak evidence for a particular lesson.
    generic = {"cach", "dung", "hay", "phan", "biet", "giai", "thich", "cau", "hoi",
               "nghia", "giup", "em", "nao", "tieng", "anh", "toi", "or", "of",
               "in", "on", "to", "for", "at", "with", "from", "vs", "can", "please"}
    generic.update({"quy", "tac", "cau", "truc", "ngu", "toeic", "huong", "dan",
                    "loai", "which", "this", "how", "sao", "compare", "directly", "form"})
    return {w for w in words if w not in STOPWORDS and w not in generic and len(w) > 1}


class Retriever:
    """Term-based retrieval using TF-IDF and cosine similarity."""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        headings = (PART_SECTION.match(chunk.text) for chunk in chunks)
        self.section_parts = [f"toeicpart{heading[1]}" if heading else None for heading in headings]
        words = [normalized_words(c.text) for c in chunks]
        counts = [Counter(w for w in line if w not in STOPWORDS) for line in words]
        self.topics = [topic_terms(line) for line in words]
        titles = [normalized_words(c.heading or "") for c in chunks]
        self.title_terms = [topic_terms(title) for title in titles]
        self.title_phrases = [phrases(title) for title in titles]
        frequencies = Counter()
        for counter in counts:
            frequencies.update(counter.keys())

        self.idf = {
            term: 1 + math.log((1 + len(chunks)) / (1 + count))
            for term, count in frequencies.items()
        }
        self.vectors = [self._vector(counter) for counter in counts]

    def _vector(self, counts: Counter) -> dict[str, float]:
        return {
            term: (1 + math.log(count)) * self.idf[term]
            for term, count in counts.items()
            if term in self.idf
        }

    @staticmethod
    def _similarity(left: dict, right: dict) -> float:
        norm = math.sqrt(sum(v * v for v in left.values()))
        norm *= math.sqrt(sum(v * v for v in right.values()))
        if not norm:
            return 0.0
        return sum(v * right.get(k, 0.0) for k, v in left.items()) / norm

    def search(self, question: str, top_k: int = 3) -> list[SearchHit]:
        words = normalized_words(question)
        tokens = [word for word in words if word not in STOPWORDS]
        vector = self._vector(Counter(tokens))
        requested_parts = {token for token in tokens if token.startswith("toeicpart")}
        terms = topic_terms(words)
        spans = phrases(words)
        hits = []
        seen = set()
        for i, (chunk, chunk_vector, section_part) in enumerate(zip(self.chunks, self.vectors, self.section_parts)):
            if chunk.text in seen:
                continue
            cosine = self._similarity(vector, chunk_vector)
            if not cosine:
                continue
            shared = terms & self.topics[i]
            titles = terms & self.title_terms[i]
            longest = max((len(s) for s in spans & self.title_phrases[i]
                           if topic_terms(s)), default=0)
            bonus = .05 * min(3, len(titles)) + .09 * max(0, longest - 1)
            # Cosine ignores terms outside the vocabulary. Do not let generic
            # words alone match a question whose subject is unknown.
            if terms and not shared and not longest and section_part not in requested_parts:
                continue
            if len(terms) >= 4 and len(shared) < min(3, math.ceil(len(terms) / 3)) and not longest and not requested_parts:
                continue
            if not titles and not longest and len(shared) < 2 and len(terms) >= 3 and cosine < .15:
                continue
            priority = 2 if section_part in requested_parts else int(not requested_parts.isdisjoint(chunk_vector))
            hits.append((priority, SearchHit(chunk, cosine + bonus)))
            seen.add(chunk.text)
        hits.sort(key=lambda ranked: (ranked[0], ranked[1].score), reverse=True)
        return [hit for _, hit in hits[:top_k]]
