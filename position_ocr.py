"""Optional TSV adapter for the same Tesseract engine, used inside the OCR worker."""
from difflib import SequenceMatcher
from collections import Counter
from statistics import mean
import re
import time
import base64
from io import BytesIO

from PIL import Image, ImageOps
from tesserocr import PSM, RIL, iterate_level

from page_layout import Word, bounds, from_tsv, normalize_rows, reading_order, text, HEADER

MAX_REGIONS = 44
MAX_RETRY_SECONDS = 7
MAX_RETRY_PIXELS = 4_000_000


def recognize(api, image, sx, sy, mode):
    api.SetPageSegMode(mode)
    api.SetImage(image)
    api.Recognize()
    words = from_tsv(api.GetTSVText(0), sx, sy)
    iterator = api.GetIterator()
    if iterator and words:
        info = [(w.GetUTF8Text(RIL.WORD), w.WordIsFromDictionary())
                for w in iterate_level(iterator, RIL.WORD)]
        if len(words) == len(info):
            for word, (token, known) in zip(words, info):
                if token == word.text:
                    word.known = known
    return words


def letters(value):
    return "".join(c for c in value.casefold() if c.isalpha())


def suspicious(word):
    token = letters(word.text)
    risky = ("l" in token and len(token) >= 4 and word.confidence < 96) or (
        len(token) == 2 and word.confidence < 88)
    return (len(token) >= 2 and (word.confidence < 55 or not word.known or risky)
            and not re.fullmatch(r"[-—–a-eA-D.,:]+", word.text))


def repair_word(api, piece, word, vocabulary, deadline):
    """Only accept a new spelling read from the same pixels by Tesseract."""
    votes = Counter()
    boundaries = Counter()
    scores = {}
    original = letters(word.text)
    count = 0
    variants = [(2, 1.3, 110), (1.55, .89, 60), (2, 1, 150), (1.3, 1.1, 180),
                (2, 1.3, 110), (1.55, .89, 60)]
    if word.known and word.confidence > 80:
        variants = variants[:4]
    for scale, stretch, threshold in variants:
        if time.monotonic() >= deadline:
            break
        source = piece
        if count >= 4 and piece.width > 6 and piece.height > 4:
            source = piece.crop((2, 1, piece.width - 2, piece.height - 1))
        size = (max(1, round(source.width * scale)), max(1, round(source.height * stretch)))
        variant = source.resize(size, Image.Resampling.BICUBIC)
        if threshold:
            variant = variant.point(lambda v: 255 if v > threshold else 0)
        count += 1
        mode = PSM.SINGLE_LINE if count <= 4 else PSM.SINGLE_WORD
        alt = recognize(api, ImageOps.expand(variant, 8, 255), 1, 1, mode)
        if (len(alt) == 2 and all(part.confidence >= 85 for part in alt)
                and letters(text(alt)) == original and all(part.text.isalpha() for part in alt)):
            split = len(alt[0].text)
            boundaries[split] += 1
            if boundaries[split] >= 2:
                match = re.search(r"[^\W\d_]+", word.text)
                pos = match.start() + split
                word.text = word.text[:pos] + " " + word.text[pos:]
                word.known = True
                break
        if len(alt) != 1:
            continue
        candidate = alt[0]
        value = letters(candidate.text)
        if not value or re.search(r"\d", candidate.text):
            continue
        if not candidate.known and vocabulary[value] < 2:
            continue
        if SequenceMatcher(None, original, value).ratio() < (.5 if len(original) == 2 else .68):
            continue
        votes[value] += 1
        scores[value] = max(scores.get(value, 0), candidate.confidence)
        if votes[value] >= 2 and scores[value] >= 90 and value != original:
            break
    if votes and " " not in word.text:
        choice = max(votes, key=lambda value: (votes[value], scores[value]))
        # Lowercase l / uppercase I can be indistinguishable to the recognizer.
        # Prefer a strong exact crop reading to a weak truncated token.
        best = max(scores, key=scores.get)
        if scores[best] >= 93 and scores[choice] < 80 and len(best) == len(original):
            choice = best
        support = votes[choice]
        certain = support >= 2 and scores[choice] >= 70
        single = (len(votes) == 1 or all(n == choice or scores[n] < 80 for n in votes))
        single = single and len(choice) >= 4 and scores[choice] >= 88 and not word.known
        # A second reading of a visually ambiguous glyph must also occur in
        # other words on this page before page-level evidence can break a tie.
        corroborated = [v for v in votes if v != original and scores[v] >= 86
                        and vocabulary[v] > vocabulary[original]
                        and v.replace("l", "i") == original.replace("l", "i")]
        if len(corroborated) == 1:
            choice = corroborated[0]
        if choice != original and (len(corroborated) == 1 or
                                   votes[original] < support and (certain or single)):
            replacement = choice.capitalize() if word.text.istitle() else choice
            word.text = re.sub(r"[^\W\d_]+", replacement, word.text, count=1)
            word.confidence = scores[choice]
            word.known = True
    return count


def retry_rows(api, image, rows, sx, sy):
    deadline = time.monotonic() + MAX_RETRY_SECONDS
    remaining = MAX_RETRY_PIXELS
    vocabulary = Counter(letters(w.text) for row in rows for w in row)
    pending = []
    attempts = 0
    in_question = False
    for row in rows:
        if HEADER.match(text(row)):
            in_question = True
        elif re.match("^(Read |Mark )", text(row)):
            in_question = False
        for w in row:
            if not suspicious(w) or not re.fullmatch(r"[^\w]*[^\W\d_]{2,24}[^\w]*", w.text):
                continue
            if vocabulary[letters(w.text)] >= 3:
                continue
            pending.append((in_question, w))
    def priority(item):
        question, word = item
        token = letters(word.text)
        ambiguous = vocabulary[token.replace("l", "i")] > vocabulary[token]
        return not question, not ambiguous, word.known is not False, word.confidence

    pending.sort(key=priority)
    for _, w in pending[:MAX_REGIONS]:
        if time.monotonic() >= deadline:
            break
        box = (max(0, round(w.x / sx) - 4), max(0, round(w.y / sy) - 3),
               min(image.width, round(w.right / sx) + 4), min(image.height, round(w.bottom / sy) + 3))
        pixels = (box[2] - box[0]) * (box[3] - box[1])
        if pixels * 16 > remaining or pixels < 10:
            continue
        remaining -= pixels * 16
        attempts += repair_word(api, image.crop(box), w, vocabulary, deadline)
    return attempts


def recover_blanks(image, rows, sx, sy):
    """Restore printed rules omitted by OCR, never the missing word itself."""
    # Index the text baselines so a horizontal stroke can only belong to a
    # neighbouring word, not the whole page or a different column.
    baselines = {}
    for row in rows:
        for word in row:
            y = round(word.bottom)
            for offset in range(-3, 4):
                baselines.setdefault(y + offset, []).append((word, row))

    mask = image.point(lambda v: 1 if v < 190 else 0).tobytes()
    minimum = max(12, round(16 / sx))
    runs = re.compile(b"\\x01{%d,}" % minimum)
    width = image.width
    seen = set()
    for match in runs.finditer(mask):
        y, x = divmod(match.start(), width)
        length = match.end() - match.start()
        if length * sx > 105 or x + length >= width:
            continue
        baseline = round(y * sy)
        if baseline not in baselines:
            continue
        # Require white space above the rule. Ignore thick bars and underlined text.
        stop = match.start() - width * max(1, round(1.5 / sy))
        if stop < 0 or any(mask[stop:stop + length]):
            continue
        left, right = x * sx, (x + length) * sx
        for word, row in baselines[baseline]:
            if min(abs(word.right - left), abs(word.x - right)) > 9:
                continue
            if any(w.x < right - 1 and w.right > left + 1 for w in row):
                continue
            if id(row) in seen:
                break
            seen.add(id(row))
            row.append(Word(left, baseline - 1, right, baseline, "____", 100, word.line))
            row.sort(key=lambda w: w.x)
            break


def extract_layout(api, page):
    import pymupdf
    area = max(1, page.rect.width * page.rect.height)
    dpi = max(1, min(220, int(72 * (8_000_000 / area) ** .5)))
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    del pix
    sx, sy = page.rect.width / image.width, page.rect.height / image.height
    words = recognize(api, image, sx, sy, PSM.SINGLE_BLOCK)
    raw = api.GetUTF8Text() if words else ""
    rows = reading_order(words, page.rect.width)
    if len(raw) > 30000:
        raise ValueError("Oversized OCR output")
    attempts = retry_rows(api, image, rows, sx, sy)
    recover_blanks(image, rows, sx, sy)
    normalized = [re.sub(r"_{3,}", "____", line) for line in normalize_rows(rows)]
    counts = Counter(letters(w.text) for w in words)

    def uncertain(w):
        # Unknown technical words alone are not sufficient evidence of an error.
        token = w.text.strip(".,?!:;")
        if not token.isalpha() or len(token) < 3 or counts[letters(token)] > 2:
            return False
        if (w.text.islower() and "l" in token and
                counts[token.replace("l", "i")] > counts[token]):
            return True
        return ((w.confidence < 10 and len(token) <= 4) or (w.known is False and
                (w.confidence < 65 or re.search(r"(?:[a-z]l[a-z]|[a-z]m$|[a-z][A-Z]|[^\x00-\x7F])", token))))

    # A small session-only preview avoids opening PyMuPDF on a Streamlit thread.
    image.thumbnail((1250, 1750))
    preview = BytesIO()
    image.save(preview, format="JPEG", quality=88)
    return dict(text="\n".join(normalized), original=raw, attempts=attempts,
                preview=base64.b64encode(preview.getvalue()).decode("ascii"),
                size=(page.rect.width, page.rect.height),
                words=[[w.x, w.y, w.right, w.bottom, w.text] for w in words],
                lines=[dict(box=bounds(row), confidence=round(mean(w.confidence for w in row), 1),
                            unknown=[w.text for w in row if uncertain(w)]) for row in rows])
