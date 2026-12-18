"""Structural validation script for TOEIC Tutor AI Knowledge Base & Practice Dataset (V1.4 Phase A)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import retriever


def validate_all() -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    manifest_path = ROOT / "evaluation" / "knowledge-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("entries", [])

    seen_ids: set[str] = set()
    for e in entries:
        kid = e.get("knowledge_id", "")
        if not kid or kid in seen_ids:
            errors.append(f"Duplicate or missing knowledge_id: {kid}")
        seen_ids.add(kid)
        fpath = ROOT / "data" / e["filename"]
        if not fpath.exists():
            errors.append(f"Missing knowledge file: {fpath.name}")
            continue
        raw = fpath.read_text(encoding="utf-8")
        if not raw.strip():
            errors.append(f"Empty file: {fpath.name}")
        if not raw.lstrip().startswith("# "):
            warnings.append(f"Missing H1 title in {fpath.name}")
        sections = re.split(r"(?m)^## ", raw)[1:]
        if not sections:
            errors.append(f"No H2 sections in {fpath.name}")
        for idx, sec in enumerate(sections, 1):
            lines = sec.strip().splitlines()
            if len(lines) < 2:
                errors.append(f"Empty section #{idx} in {fpath.name}")

    # Validate chunking on full data/
    chunks = retriever.load_directory(ROOT / "data")
    oversized = [c.filename for c in chunks if len(c.text) > 1500]
    if oversized:
        warnings.append(f"Oversized chunks (>1500 chars): {len(oversized)}")

    # Ensure no practice answer keys leaked into data/
    for p in (ROOT / "data").iterdir():
        if "practice" in p.name.lower() or "answer-key" in p.name.lower() or "official-key" in p.name.lower():
            errors.append(f"Answer key / practice file found in data/: {p.name}")

    # Validate 40-question practice dataset
    practice_path = ROOT / "evaluation" / "practice-v14a-40.json"
    practice = json.loads(practice_path.read_text(encoding="utf-8"))
    ex_ids: set[str] = set()
    for ex in practice.get("exercises", []):
        eid = ex.get("exercise_id", "")
        if not eid or eid in ex_ids:
            errors.append(f"Duplicate/missing exercise_id: {eid}")
        ex_ids.add(eid)
        opts = ex.get("options", {})
        if set(opts.keys()) != {"A", "B", "C", "D"}:
            errors.append(f"{eid}: options must be A-D")
        if len(set(opts.values())) != 4:
            errors.append(f"{eid}: duplicate option text")
        if ex.get("correct_answer") not in {"A", "B", "C", "D"}:
            errors.append(f"{eid}: invalid correct_answer")
        if not (ex.get("explanation") or "").strip():
            errors.append(f"{eid}: missing explanation")
        if ex.get("related_knowledge_id") not in seen_ids:
            errors.append(f"{eid}: unknown related_knowledge_id {ex.get('related_knowledge_id')}")

    return {
        "structural_pass": len(errors) == 0,
        "manifest_entries": len(entries),
        "total_data_files": len([p for p in (ROOT / "data").iterdir() if p.is_file()]),
        "total_chunks": len(chunks),
        "practice_exercises": len(practice.get("exercises", [])),
        "errors": errors,
        "warnings": warnings,
    }


if __name__ == "__main__":
    res = validate_all()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    sys.exit(0 if res["structural_pass"] else 1)
