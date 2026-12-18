"""Vocabulary structural & deduplication validator (V1.4 Phase C)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOCAB_DIR = ROOT / "knowledge" / "vocabulary"


def validate_vocabulary() -> dict:
    errors: list[str] = []
    topics = json.loads((VOCAB_DIR / "topics.json").read_text(encoding="utf-8"))["topics"]
    valid_tids = {t["topic_id"] for t in topics}

    lexemes = json.loads((VOCAB_DIR / "lexemes.json").read_text(encoding="utf-8"))["lexemes"]
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str]] = set()
    total_senses = 0
    for x in lexemes:
        lid = x.get("lexeme_id", "")
        if not lid or lid in seen_ids:
            errors.append(f"Duplicate/missing lexeme_id: {lid}")
        seen_ids.add(lid)
        key = (x.get("lemma", "").strip().lower(), x.get("pos", "").strip().lower())
        if not key[0] or not key[1] or key in seen_keys:
            errors.append(f"Invalid/duplicate (lemma, pos): {key}")
        seen_keys.add(key)
        for tid in x.get("topic_ids", []):
            if tid not in valid_tids:
                errors.append(f"{lid}: invalid topic_id {tid}")
        senses = x.get("senses", [])
        if not senses:
            errors.append(f"{lid}: no senses")
        total_senses += len(senses)
        for s in senses:
            if not s.get("vi_meaning") or not s.get("example") or not s.get("vi_translation"):
                errors.append(f"{lid}: incomplete sense {s.get('sense_id')}")

    cols = json.loads((VOCAB_DIR / "collocations.json").read_text(encoding="utf-8"))["collocations"]
    col_exprs = set()
    for c in cols:
        ex_norm = c["expression"].strip().lower()
        if ex_norm in col_exprs:
            errors.append(f"Duplicate collocation: {c['expression']}")
        col_exprs.add(ex_norm)

    wfs = json.loads((VOCAB_DIR / "word_families.json").read_text(encoding="utf-8"))["word_families"]
    cws = json.loads((VOCAB_DIR / "confusing_words.json").read_text(encoding="utf-8"))["groups"]
    paras = json.loads((VOCAB_DIR / "paraphrases.json").read_text(encoding="utf-8"))["pairs"]

    # Ensure no JSON source files are inside data/
    for p in (ROOT / "data").iterdir():
        if p.suffix.lower() == ".json":
            errors.append(f"JSON file leaked into data/: {p.name}")

    return {
        "structural_pass": len(errors) == 0,
        "topics": len(topics),
        "unique_lexemes": len(lexemes),
        "total_senses": total_senses,
        "word_families": len(wfs),
        "collocations": len(cols),
        "confusing_groups": len(cws),
        "paraphrases": len(paras),
        "errors": errors,
    }


if __name__ == "__main__":
    res = validate_vocabulary()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    sys.exit(0 if res["structural_pass"] else 1)
