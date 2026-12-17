"""Original English worksheet fixtures. Generated in memory, including the marks."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont
import pymupdf


FIRST = """Part 5
101. The courier arrived ____ before lunch.
A. prompt
B. promptly
C. promptness
D. prompting
102. The office will close ____ Friday.
A. in
B. at
C. on
D. to"""
SECOND = """Part 5
103. The hotel offers ____ breakfast to all guests.
A. compulsory
B. crowded
C. frequent
D. complimentary"""
SIX = """Part 6
Questions 131-132 refer to the following email.
The office will close (131) ____ Friday.
Please (132) ____ your forms before noon.
131. Choose the missing word.
(A) on (B) by (C) of (D) with
132. Choose the missing verb.
A. submits
B. submit
C. submitted
D. submitting"""
SEVEN = """Part 7
Questions 147-148 refer to this notice.
The blue shuttle departs from Oak Pier at noon.
Tickets cost nine dollars at the booth.
147. Where does the shuttle leave?
A. Elm Street
B. Oak Pier
C. City Hall
D. Green Road
148. What is the fare?
A. Five dollars
B. Seven dollars
C. Nine dollars
D. Ten dollars"""


# Expected fields written independently of the question parser.
EXPECTED_FIELDS = {
    "101": ("The courier arrived ____ before lunch.", "prompt", "promptly", "promptness", "prompting"),
    "102": ("The office will close ____ Friday.", "in", "at", "on", "to"),
    "103": ("The hotel offers ____ breakfast to all guests.", "compulsory", "crowded", "frequent", "complimentary"),
    "131": ("Choose the missing word.", "on", "by", "of", "with"),
    "132": ("Choose the missing verb.", "submits", "submit", "submitted", "submitting"),
    "147": ("Where does the shuttle leave?", "Elm Street", "Oak Pier", "City Hall", "Green Road"),
    "148": ("What is the fare?", "Five dollars", "Seven dollars", "Nine dollars", "Ten dollars"),
}


def image_bytes(text, *, tilt=0, mark="", fmt="PNG"):
    image = Image.new("RGB", (1450, 130 + 72 * len(text.splitlines())), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=42)
    for number, line in enumerate(text.splitlines()):
        y = 50 + 72 * number
        draw.text((90, y), line, fill="black", font=font)
        if number == 3 and mark == "circle":
            draw.ellipse((74, y - 10, 141, y + 54), outline="black", width=5)
        if number == 3 and mark == "smudge":
            draw.line([(63, y), (145, y + 52), (90, y + 10), (164, y + 20)], fill="gray", width=15)
    if tilt:
        image = image.rotate(tilt, expand=True, fillcolor="white", resample=Image.Resampling.BICUBIC)
    buffer = BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def make_pdf(pages):
    with pymupdf.open() as document:
        for text, scan in pages:
            page = document.new_page(width=610, height=780)
            if scan:
                image = image_bytes(text)
                page.insert_image(pymupdf.Rect(15, 15, 595, 740), stream=image)
            else:
                page.insert_text((25, 40), text, fontsize=14, lineheight=1.6)
        return document.tobytes(deflate=True)


def fixtures():
    yield "text.pdf", make_pdf([(FIRST, False)]), [FIRST], ["101", "102"]
    yield "scan.pdf", make_pdf([(FIRST, True)]), [FIRST], ["101", "102"]
    yield "mixed.pdf", make_pdf([(FIRST, False), (SECOND, True)]), [FIRST, SECOND], ["101", "102", "103"]
    yield "clear.png", image_bytes(FIRST), [FIRST], ["101", "102"]
    yield "tilted.jpg", image_bytes(FIRST, tilt=4, fmt="JPEG"), [FIRST], ["101", "102"]
    yield "circle.jpeg", image_bytes(FIRST, mark="circle", fmt="JPEG"), [FIRST], ["101", "102"]
    yield "smudge.png", image_bytes(FIRST, mark="smudge"), [FIRST], ["101", "102"]
    yield "shared.pdf", make_pdf([(SIX, False), (SEVEN, False)]), [SIX, SEVEN], ["131", "132", "147", "148"]
    lines = SECOND.splitlines()
    split = ["\n".join(lines[:4]), "\n".join(lines[4:])]
    yield "split.pdf", make_pdf([(page, False) for page in split]), split, ["103"]
