"""Safe, atomic NumPy (.npz) + JSON persistence for semantic embeddings (V1.3 Phase B).

No pickle is used anywhere (allow_pickle=False). NumPy is imported lazily so the
default TF-IDF application works even if optional embedding dependencies are absent.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Sequence

from retriever import Chunk

INDEX_SCHEMA_VERSION = 1
PREPROCESSING_VERSION = "title_plus_content_v1"


def stable_chunk_id(chunk: Chunk) -> str:
    """Deterministic chunk identifier independent of list order."""
    h = hashlib.sha256()
    h.update(f"{chunk.filename}|{chunk.page}|{chunk.heading or ''}|".encode("utf-8"))
    h.update(chunk.text.encode("utf-8"))
    return h.hexdigest()[:16]


def chunk_embed_text(chunk: Chunk) -> str:
    """Format chunk for embedding: preserve section heading + full UTF-8 content."""
    if chunk.heading:
        return f"{chunk.heading}\n{chunk.text}"
    return chunk.text


def compute_index_fingerprint(
    chunks: Sequence[Chunk],
    model_name: str,
    dimension: int,
    model_revision: str = "default",
) -> str:
    """SHA-256 fingerprint covering schema, model, dimension, preprocessing, and chunk contents."""
    h = hashlib.sha256()
    header = (
        f"schema={INDEX_SCHEMA_VERSION}|prep={PREPROCESSING_VERSION}|"
        f"model={model_name}|rev={model_revision}|dim={dimension}|norm=l2"
    )
    h.update(header.encode("utf-8"))
    for ch in chunks:
        h.update(f"|{stable_chunk_id(ch)}:{len(ch.text)}".encode("utf-8"))
    return h.hexdigest()


def l2_normalize(vectors):
    """L2-normalize 1D or 2D float32 numpy arrays safely (zero vectors remain zero)."""
    import numpy as np

    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return (arr / norm).astype(np.float32) if norm > 1e-12 else np.zeros_like(arr)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe = np.where(norms > 1e-12, norms, 1.0)
    return np.where(norms > 1e-12, arr / safe, 0.0).astype(np.float32)


class EmbeddingIndex:
    """In-memory + disk-persisted NumPy exact cosine search index."""

    def __init__(self, model_name: str, dimension: int, model_revision: str = "default"):
        import numpy as np

        self.model_name = model_name
        self.model_revision = model_revision
        self.dimension = int(dimension)
        self.chunk_ids: list[str] = []
        self.chunks: list[Chunk] = []
        self.vectors = np.zeros((0, self.dimension), dtype=np.float32)
        self.fingerprint: str = ""

    def build(self, chunks: Sequence[Chunk], vectors) -> None:
        """Populate index with deduplicated chunks and L2-normalized float32 vectors."""
        import numpy as np

        arr = np.asarray(vectors, dtype=np.float32)
        if len(chunks) == 0:
            self.chunks = []
            self.chunk_ids = []
            self.vectors = np.zeros((0, self.dimension), dtype=np.float32)
            self.fingerprint = compute_index_fingerprint([], self.model_name, self.dimension, self.model_revision)
            return

        if arr.ndim != 2 or arr.shape[0] != len(chunks) or arr.shape[1] != self.dimension:
            raise ValueError(
                f"Vector shape {arr.shape} does not match ({len(chunks)}, {self.dimension})"
            )

        dedup_chunks: list[Chunk] = []
        dedup_ids: list[str] = []
        keep_rows: list[int] = []
        seen: set[str] = set()
        for idx, ch in enumerate(chunks):
            cid = stable_chunk_id(ch)
            if cid in seen:
                continue
            seen.add(cid)
            dedup_chunks.append(ch)
            dedup_ids.append(cid)
            keep_rows.append(idx)

        self.chunks = dedup_chunks
        self.chunk_ids = dedup_ids
        self.vectors = l2_normalize(arr[keep_rows])
        self.fingerprint = compute_index_fingerprint(
            self.chunks, self.model_name, self.dimension, self.model_revision
        )

    def search(self, query_vec, top_k: int = 5, min_score: float = 0.0) -> list[tuple[Chunk, float, str]]:
        """Exact cosine similarity search using NumPy matrix-vector product."""
        import numpy as np

        if len(self.chunks) == 0 or top_k <= 0:
            return []
        q = l2_normalize(query_vec)
        if q.ndim != 1 or q.shape[0] != self.dimension or float(np.linalg.norm(q)) <= 1e-12:
            return []

        scores = self.vectors @ q
        k = min(int(top_k), len(self.chunks))
        order = np.argsort(-scores)[:k]
        results: list[tuple[Chunk, float, str]] = []
        for idx in order:
            sc = float(scores[idx])
            if sc < min_score:
                continue
            i = int(idx)
            results.append((self.chunks[i], round(sc, 6), self.chunk_ids[i]))
        return results

    def save_atomic(self, cache_dir: str | Path) -> tuple[Path, Path]:
        """Atomically persist vectors (.npz) and metadata (.json) without pickle."""
        import numpy as np

        out_dir = Path(cache_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        tmp_vec = out_dir / f"vectors.{pid}.tmp.npz"
        tmp_meta = out_dir / f"metadata.{pid}.tmp.json"
        vec_path = out_dir / "vectors.npz"
        meta_path = out_dir / "metadata.json"

        np.savez_compressed(tmp_vec, vectors=self.vectors.astype(np.float32))
        meta = {
            "schema_version": INDEX_SCHEMA_VERSION,
            "preprocessing_version": PREPROCESSING_VERSION,
            "model_name": self.model_name,
            "model_revision": self.model_revision,
            "dimension": self.dimension,
            "fingerprint": self.fingerprint,
            "chunk_count": len(self.chunks),
            "chunk_ids": self.chunk_ids,
        }
        tmp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_vec, vec_path)
        os.replace(tmp_meta, meta_path)
        return vec_path, meta_path

    def load(
        self,
        cache_dir: str | Path,
        chunks: Sequence[Chunk],
        expected_fingerprint: str | None = None,
    ) -> bool:
        """Load persisted vectors if valid, non-corrupt, and matching chunks + fingerprint."""
        import numpy as np

        in_dir = Path(cache_dir)
        vec_path = in_dir / "vectors.npz"
        meta_path = in_dir / "metadata.json"
        if not vec_path.exists() or not meta_path.exists():
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("schema_version") != INDEX_SCHEMA_VERSION:
                return False
            if meta.get("model_name") != self.model_name:
                return False
            if int(meta.get("dimension", -1)) != self.dimension:
                return False
            if expected_fingerprint and meta.get("fingerprint") != expected_fingerprint:
                return False

            chunk_map = {stable_chunk_id(ch): ch for ch in chunks}
            saved_ids = meta.get("chunk_ids", [])
            if not isinstance(saved_ids, list) or any(cid not in chunk_map for cid in saved_ids):
                return False

            with np.load(vec_path, allow_pickle=False) as data:
                if "vectors" not in data:
                    return False
                vecs = np.asarray(data["vectors"], dtype=np.float32)

            if vecs.ndim != 2 or vecs.shape != (len(saved_ids), self.dimension):
                return False

            self.chunk_ids = list(saved_ids)
            self.chunks = [chunk_map[cid] for cid in self.chunk_ids]
            self.vectors = l2_normalize(vecs)
            self.fingerprint = str(meta.get("fingerprint", ""))
            return True
        except Exception:
            return False

    def invalidate(self, cache_dir: str | Path) -> None:
        """Clear in-memory state and remove persisted cache files."""
        import numpy as np

        self.chunks = []
        self.chunk_ids = []
        self.vectors = np.zeros((0, self.dimension), dtype=np.float32)
        self.fingerprint = ""
        in_dir = Path(cache_dir)
        for name in ("vectors.npz", "metadata.json"):
            p = in_dir / name
            if p.exists():
                p.unlink()
