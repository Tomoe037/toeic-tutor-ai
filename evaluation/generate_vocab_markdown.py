"""Deterministic, idempotent Markdown generator from knowledge/vocabulary/*.json -> data/39..45.

Each generated ## section is kept <= 135 words so retriever.py keeps every unit intact in 1 chunk.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOCAB_DIR = ROOT / "knowledge" / "vocabulary"
DATA_DIR = ROOT / "data"


def _chunk_list(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def generate_all() -> list[str]:
    lexemes = json.loads((VOCAB_DIR / "lexemes.json").read_text(encoding="utf-8"))["lexemes"]
    wfs = json.loads((VOCAB_DIR / "word_families.json").read_text(encoding="utf-8"))["word_families"]
    cols = json.loads((VOCAB_DIR / "collocations.json").read_text(encoding="utf-8"))["collocations"]
    cws = json.loads((VOCAB_DIR / "confusing_words.json").read_text(encoding="utf-8"))["groups"]
    paras = json.loads((VOCAB_DIR / "paraphrases.json").read_text(encoding="utf-8"))["pairs"]

    generated: list[str] = []

    # 39 & 40 & 41: Lexemes grouped cleanly (4 lexemes per ## section -> ~90-120 words/section)
    lex_splits = [
        ("39-tu-vung-tuyen-dung-van-phong-hop.md", "Từ vựng TOEIC: Tuyển dụng, Văn phòng, Cuộc họp & Đào tạo", lexemes[:24]),
        ("40-tu-vung-kinh-doanh-tai-chinh-hop-dong.md", "Từ vựng TOEIC: Kinh doanh, Tài chính, Ngân hàng & Hợp đồng", lexemes[24:48]),
        ("41-tu-vung-van-chuyen-du-lich-cong-nghe.md", "Từ vựng TOEIC: Vận chuyển, Du lịch, Khách sạn, CNTT & Bảo trì", lexemes[48:]),
    ]
    for fname, title, subset in lex_splits:
        lines = [f"# {title}\n"]
        for bi, batch in enumerate(_chunk_list(subset, 4), 1):
            head_list = ", ".join(x["headword"] for x in batch)
            lines.append(f"## Nhóm {bi}: {head_list}")
            for x in batch:
                s0 = x["senses"][0]
                extra = f" | Nghĩa 2: {x['senses'][1]['vi_meaning']}." if len(x["senses"]) > 1 else ""
                lines.append(
                    f"- **{x['headword']}** ({x['pos']}): {s0['vi_meaning']}.{extra} "
                    f"VD: *{s0['example']}* ({s0['vi_translation']})"
                )
            lines.append("")
        (DATA_DIR / fname).write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        generated.append(fname)

    # 42: Word families (3 per ## section)
    lines = ["# Họ Từ Trọng tâm TOEIC (Word Families)\n"]
    for bi, batch in enumerate(_chunk_list(wfs, 3), 1):
        roots = ", ".join(x["root"] for x in batch)
        lines.append(f"## Họ từ {bi}: {roots}")
        for x in batch:
            mems = ", ".join(f"**{m['word']}** ({m['pos']}: {m['vi']})" for m in x["members"])
            lines.append(f"- Gốc *{x['root']}*: {mems}. VD: *{x['example']}* ({x['vi_translation']})")
        lines.append("")
    (DATA_DIR / "42-ho-tu-word-families-toeic.md").write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    generated.append("42-ho-tu-word-families-toeic.md")

    # 43: Collocations (4 per ## section)
    lines = ["# Cụm Từ Cố định TOEIC (Collocations & Verb Patterns)\n"]
    for bi, batch in enumerate(_chunk_list(cols, 4), 1):
        exprs = ", ".join(x["expression"] for x in batch)
        lines.append(f"## Cụm từ {bi}: {exprs}")
        for x in batch:
            lines.append(f"- **{x['expression']}** ({x['vi_meaning']}): *{x['example']}* ({x['vi_translation']})")
        lines.append("")
    (DATA_DIR / "43-collocations-toeic.md").write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    generated.append("43-collocations-toeic.md")

    # 44: Confusing words (3 per ## section)
    lines = ["# Các Nhóm Từ Dễ Nhầm Trong TOEIC (Confusing Words)\n"]
    for bi, batch in enumerate(_chunk_list(cws, 3), 1):
        pairs = ", ".join(x["pair"] for x in batch)
        lines.append(f"## Phân biệt {bi}: {pairs}")
        for x in batch:
            lines.append(f"- **{x['pair']}**: {x['difference']}. VD: *{x['example']}* ({x['vi_translation']})")
        lines.append("")
    (DATA_DIR / "44-tu-de-nham-toeic-nang-cao.md").write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    generated.append("44-tu-de-nham-toeic-nang-cao.md")

    # 45: Paraphrases (4 per ## section)
    lines = ["# Paraphrase Trọng tâm TOEIC Listening & Reading Part 7\n"]
    for bi, batch in enumerate(_chunk_list(paras, 4), 1):
        keys = ", ".join(x["original"] for x in batch)
        lines.append(f"## Paraphrase {bi}: {keys}")
        for x in batch:
            lines.append(
                f"- **{x['original']} → {x['equivalent']}** ({x['vi_meaning']}): "
                f"*{x['original_sentence']}* = *{x['paraphrased_sentence']}*"
            )
        lines.append("")
    (DATA_DIR / "45-paraphrase-toeic-part7.md").write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    generated.append("45-paraphrase-toeic-part7.md")

    return generated


if __name__ == "__main__":
    files = generate_all()
    print(f"Generated {len(files)} deterministic RAG Markdown files: {files}")
