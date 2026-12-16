"""Read documents, split them into chunks and rank relevant passages locally."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader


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


def tokenize(text: str) -> list[str]:
    """Make matching work even when Vietnamese questions omit accents."""
    normalized = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    plain = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    plain = PART_NUMBER.sub(r"toeicpart\1", plain)
    return [
        token for token in re.findall(r"[^\W_]+", plain)
        if token not in STOPWORDS
    ]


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


def read_document(filename: str, content: bytes) -> list[Chunk]:
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        pages = [page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages]
    elif extension in {".txt", ".md"}:
        pages = [content.decode("utf-8-sig")]
    else:
        raise ValueError("Định dạng hỗ trợ: PDF, TXT và MD.")

    chunks = []
    for page_number, text in enumerate(pages, start=1):
        page = page_number if extension == ".pdf" else None
        if extension == ".md":
            sections = MARKDOWN_HEADING.split(text)
        elif extension == ".pdf":
            sections = PART_HEADING.split(text)
        else:
            sections = NUMBERED_TEXT_HEADING.split(text)
        for section in sections:
            heading = _section_heading(section, extension)
            for excerpt in _split_passages(section):
                topic = TEXT_TOPIC.search(excerpt) if extension == ".txt" and heading is None else None
                title = heading or (topic[1] if topic else None)
                chunks.append(Chunk(filename, page, " ".join(excerpt.split()), excerpt, title))

    if not chunks:
        raise ValueError(f"{filename}: chưa đọc được văn bản. PDF scan cần OCR.")
    return chunks


def load_directory(directory: Path) -> list[Chunk]:
    chunks = []
    for path in sorted(directory.iterdir()):
        if path.suffix.lower() in {".pdf", ".txt", ".md"} and path.is_file():
            chunks.extend(read_document(path.name, path.read_bytes()))
    return chunks


class Retriever:
    """Term-based retrieval using TF-IDF and cosine similarity."""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        headings = (PART_SECTION.match(chunk.text) for chunk in chunks)
        self.section_parts = [f"toeicpart{heading[1]}" if heading else None for heading in headings]
        counts = [Counter(tokenize(chunk.text)) for chunk in chunks]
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
        tokens = tokenize(question)
        vector = self._vector(Counter(tokens))
        requested_parts = {token for token in tokens if token.startswith("toeicpart")}
        hits = []
        for chunk, chunk_vector, section_part in zip(self.chunks, self.vectors, self.section_parts):
            score = self._similarity(vector, chunk_vector)
            if score > 0:
                matches_part = not requested_parts.isdisjoint(chunk_vector)
                # A section heading supplies stronger context than an overview mention.
                part_priority = 2 if section_part in requested_parts else int(matches_part)
                hits.append((part_priority, SearchHit(chunk, score)))
        hits.sort(key=lambda ranked: (ranked[0], ranked[1].score), reverse=True)
        return [hit for _, hit in hits[:top_k]]
