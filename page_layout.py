"""Reading order, OCR label recovery and source coordinates in page points."""
from dataclasses import dataclass
from itertools import groupby
import re
from statistics import median


@dataclass
class Word:
    x: float
    y: float
    right: float
    bottom: float
    text: str
    confidence: float | None = None
    line: tuple = ()
    known: bool | None = None

    @property
    def height(self):
        return max(1, self.bottom - self.y)


def from_tsv(tsv, width_ratio, height_ratio):
    """Tesseract's word TSV is the same data used by image_to_data."""
    words = []
    for line in tsv.splitlines():
        row = line.split("\t", 11)
        if len(row) != 12 or row[0] != "5" or not row[-1].strip():
            continue
        x, y, width, height = map(int, row[6:10])
        words.append(Word(x * width_ratio, y * height_ratio, (x + width) * width_ratio,
                          (y + height) * height_ratio, row[-1], float(row[10]), tuple(row[2:5])))
    return words


def bounds(words):
    return (min(w.x for w in words), min(w.y for w in words),
            max(w.right for w in words), max(w.bottom for w in words))


def text(row):
    return " ".join(w.text for w in row)


HEADER = re.compile(r"^(?:[Q@O]uest[iIl1]on|Câu)\s*(\d{1,3}|[?‘’])(?=[.,:)\s]|$)", re.I)
ANCHOR = re.compile(r"^(?:question|câu|[0-9]{1,3}[.)])$", re.I)
LABEL = re.compile(r"^\(?([A-D])(?:[.):,;]|$)")


FOOTNOTE = re.compile(r"unauthori[sz]ed copying|go on to the next page", re.I)


def reading_order(words, width):
    """Keep full-width directions above a pair of aligned question columns."""
    rows = [sorted(line, key=lambda w: w.x) for _, line in groupby(words, key=lambda w: w.line)]
    rows.sort(key=lambda row: median(w.y + w.bottom for w in row))
    starts = [w for row in rows for i, w in enumerate(row) if ANCHOR.fullmatch(w.text)
              and (not i or row[i-1].text.lower() not in ("question", "câu"))]
    left = [w for w in starts if w.x < width * .32]
    right = [w for w in starts if width * .45 < w.x < width * .72]
    if len(left) < 2 or not right or abs(left[0].y - right[0].y) > left[0].height:
        return rows
    cut = min(w.x for w in right) - 3
    if max(w.x for w in right) - cut > width * .05:
        return rows
    first = next(i for i, row in enumerate(rows) if left[0] in row or right[0] in row)
    body = [row for row in rows[first:] if not FOOTNOTE.search(text(row))]
    if any(w.x < cut < w.right for row in body for w in row):
        return rows
    columns = [[w for w in row if (w.x < cut) == on_left]
               for on_left in (True, False) for row in body]
    return rows[:first] + [row for row in columns if row]


def split_cells(row):
    # A large horizontal gap is a potential cell boundary, not a word separator.
    scale = median(w.height for w in row)
    cells = []
    for i, word in enumerate(row):
        if not i or word.x - row[i - 1].right > 1.65 * scale:
            cells.append([])
        cells[-1].append(word)
    return cells


def label_match(cell, letter):
    return bool(re.match(rf"^[^a-zA-Z]{{0,2}}{letter}(?:[.,;:)>-]|$)", cell[0].text))


def relabel(cell, letter):
    """Change only a damaged marker, never synthesize an option's text."""
    value = text(cell)
    marker = cell[0].text
    if len(cell) > 1 and re.fullmatch(r"[\W\d_A-Z]{1,4}[a-z]?|[a-z][A-Z][.]?", marker):
        content = text(cell[1:])
        if not marker.isalnum() and re.match(r"^\d[a-z]{3}", content) and cell[1].confidence is not None and cell[1].confidence < 55:
            # A second merged mark can overlap the label in the same cell.
            content = content[1:]
    elif re.match(r"^.[.,:;)>-]\S", marker):
        content = value[2:]
    elif re.match(r"^[A-D][^a-zA-Z]?[a-e][-—–]", marker):
        content = value[1:].lstrip(".,:;")
    elif re.match(r"^[A-D][^a-e][a-e][-—–]", marker):
        content = value[2:]
    else:
        return None
    if not re.search(r"\w", content):
        return None
    return f"{letter}. {content}"


def grid(row):
    """Infer four labels from four occupied cells and at least two matching anchors."""
    cells = split_cells(row)
    if len(cells) != 4:
        return None
    prefix = ""
    if HEADER.match(text(row)):
        if len(cells[0]) < 3 or not re.match(r"^\d", cells[0][1].text):
            return None
        number = cells[0][1].text
        prefix = f"Question {HEADER.match(text(row))[1]}. "
        cells[0] = cells[0][2:]
        if re.fullmatch(r"\d{1,3}[.]\d[.]", number):
            # Merged number/marker. The following word is still required.
            cells[0] = [Word(0, 0, 0, 0, number.split(".")[1] + ".")] + cells[0]
    if sum(label_match(cell, k) for k, cell in zip("ABCD", cells)) < 2:
        return None
    if any(re.fullmatch("[A-D][.)]", c[0].text) and c[0].text[0] != k
           for k, c in zip("ABCD", cells)):
        return None
    values = [relabel(c, k) for k, c in zip("ABCD", cells)]
    if all(values):
        # Bracketed insertion positions can use Roman numerals. Only normalize
        # visually similar strokes when the entire set is unambiguous.
        markers = [re.fullmatch(r"[A-D]\. \[([Il1V]+)\]", value) for value in values]
        if all(markers):
            numerals = [m[1].replace("1", "I").replace("l", "I") for m in markers]
            if set(numerals) == {"I", "II", "III", "IV"}:
                values = [f"{k}. [{num}]" for k, num in zip("ABCD", numerals)]
        return prefix + " ".join(values)
    return None


def normalize_rows(rows):
    rows = [r[1:] if len(r) > 2 and not re.search(r"\w", r[0].text) and
            LABEL.match(r[1].text) and r[1].x - r[0].right > 30 else r for r in rows]
    normalized = []
    for row in rows:
        value = grid(row) or text(row)
        value = HEADER.sub(lambda m: "Question " + (m[1] if m[1].isdigit() else "?"), value)
        value = re.sub(r"^Question (\d+)\.\.+(?=A\.)", r"Question \1. ", value)
        value = re.sub(r"(^|\s)[‘’'“.]?([A-D]);\s", r"\1\2. ", value)
        if re.search(r"THE END", value, re.I) and re.match(r"^\W{2,}", value):
            value = "THE END"
        normalized.append(value)
    # Bracketed choices may wrap across rows. Require four aligned markers
    # and two literal anchors. A second explicit (A) must remain a duplicate.
    for i, row in enumerate(rows):
        if not re.match(r"^\(A\)\s", text(row)):
            continue
        indices = []
        for j in range(i, min(i + 10, len(rows))):
            line = rows[j]
            if j > i and (HEADER.match(text(line)) or ANCHOR.fullmatch(line[0].text)):
                break
            if len(line) > 1 and re.fullmatch(r"\([ABCD8O©]\)?|\(\)", line[0].text):
                indices.append(j)
                if len(indices) == 4:
                    break
        if len(indices) != 4 or any(abs(rows[j][0].x - row[0].x) > 4 for j in indices):
            continue
        labels = [rows[j][0].text.strip("()") for j in indices]
        if sum(a == b for a, b in zip(labels, "ABCD")) < 2:
            continue
        if any(a and a in "ABCD" and a != b for a, b in zip(labels, "ABCD")):
            continue
        for j, k in zip(indices, "ABCD"):
            normalized[j] = f"{k}. " + text(rows[j][1:])

    # A long choice may wrap. Only inspect rows beginning with a marker.
    for i, row in enumerate(rows):
        if not HEADER.match(text(row)):
            continue
        markers = []
        for j in range(i + 1, min(i + 14, len(rows))):
            line = rows[j]
            if HEADER.match(text(line)) or re.match(r"^(?:Read |Mark |Trang |Part )", text(line), re.I):
                break
            if len(line) >= 2 and re.match(r"^[A-D8©€§&4é1G3][.,:-]", line[0].text):
                markers.append(j)
        if len(markers) != 4:
            continue
        starts = [rows[j][0].x for j in markers]
        if max(starts) - min(starts) > 5:
            continue
        matches = sum(label_match(rows[j], k) for j,k in zip(markers, "ABCD"))
        if matches < 2:
            continue
        for j, k in zip(markers, "ABCD"):
            if not label_match(rows[j], k) and not LABEL.match(rows[j][0].text):
                normalized[j] = relabel(rows[j], k) or normalized[j]

    # Vertical options: four aligned first tokens, including questions starting
    # immediately before A. Reject ordinary prose and explicit duplicate labels.
    for i in range(len(rows) - 3):
        lines = rows[i:i+4]
        if any(HEADER.match(text(r)) for r in lines[1:]):
            continue
        prefix = ""
        if HEADER.match(text(lines[0])):
            prefix = "Question " + HEADER.match(text(lines[0]))[1] + ". "
            lines[0] = lines[0][2:]
        if any(len(r) < 2 for r in lines):
            continue
        if max(r[0].x for r in lines) - min(r[0].x for r in lines) > 5:
            continue
        if any(re.fullmatch("[A-D][.)]", r[0].text) and r[0].text[0] != k
               for r, k in zip(lines, "ABCD")):
            continue
        anchors = sum(label_match(r, k) for r, k in zip(lines, "ABCD"))
        if anchors < 2:
            # Four damaged markers are only candidates when both their marker
            # column and body column align under a separate question stem.
            if not i or not HEADER.match(text(rows[i-1])):
                continue
            if not all(re.fullmatch(r"[A-D8©€§&4é13][.,]", r[0].text) for r in lines):
                continue
            if max(r[1].x for r in lines) - min(r[1].x for r in lines) > 4:
                continue
        fixed = [relabel(r, k) for r, k in zip(lines, "ABCD")]
        if all(fixed):
            fixed[0] = prefix + fixed[0]
            normalized[i:i+4] = fixed
    return normalized



def native_columns(page, plain):
    """Handle interleaved text layers only when both columns contain numbered stems."""
    if len(re.findall(r"(?i)(?:question\s*)?\b\d{1,3}[.)]\s", plain)) < 3:
        return plain
    try:
        lines = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False).splitlines()
    except (TypeError, KeyError, ValueError, IndexError, NotImplementedError):
        return plain
    anchors = re.compile(r"(?i)(?:^|(?<=\s))(?:question\s*)?\d{1,3}[.)]\s")
    pairs = [[m.start() for m in anchors.finditer(line)] for line in lines]
    starts = [p[1] for p in pairs if len(p) == 2 and p[1] - p[0] >= 16]
    if not starts or max(starts) - min(starts) > 3:
        return plain
    first = next(i for i, p in enumerate(pairs) if len(p) == 2 and p[1] in starts)
    if sum(bool(p) and p[0] < min(starts) - 10 for p in pairs[first:]) < 2:
        return plain
    cut = min(x for p in pairs[first:] for x in p if abs(x - min(starts)) <= 3)
    lines = lines[:first] + [line for line in lines[first:] if not FOOTNOTE.search(line)]
    if any(line[cut-2:cut].strip() for line in lines[first:]):
        return plain
    if lines[-1].strip().isdigit() and len(lines[-1].strip()) <= 3:
        lines.pop()
    left = [line[:cut].strip() for line in lines[first:]]
    right = [line[cut:].strip() for line in lines[first:]]
    return "\n".join(line for line in lines[:first] + left + right if line)
