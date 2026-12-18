"""Offline Phase F experiment. Does not send requests."""
import re


def preview(buffer):
    """Wait for a complete paragraph and defer citations to final rendering."""
    head, boundary, _ = buffer.rpartition("\n\n")
    if not boundary:
        return ""
    head = re.sub(r"\[S\d+(?:\s*,\s*S\d+)*(?:\|[^\]\n]*)?\]", "", head)
    if "[" in head or re.search(r"\bS\d+\b", head) or head.count(chr(96) * 3) % 2:
        return ""
    return head.strip()
