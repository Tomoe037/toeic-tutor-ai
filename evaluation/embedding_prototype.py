"""Experimental Semantic & Hybrid RRF Retrieval Prototype (V1.3 Phase A).

Standalone prototype under evaluation/ — NOT imported by production app.py or retriever.py.
Uses NumPy exact cosine similarity over L2-normalized vectors and safe NPZ+JSON persistence
(no pickle).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol, Sequence

import numpy as np


class EmbeddingProvider(Protocol):
    """Minimal interface for pluggable embedding backends."""

    model_name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        """Return float32 array of shape (len(texts), dimension)."""
        ...

    def embed_query(self, query: str) -> np.ndarray:
        """Return float32 array of shape (dimension,)."""
        ...


def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """L2-normalize 1D or 2D float32 arrays safely (zero vectors stay zero)."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 1e-12 else np.zeros_like(arr)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    safe_norms = np.where(norms > 1e-12, norms, 1.0)
    return np.where(norms > 1e-12, arr / safe_norms, 0.0).astype(np.float32)


def compute_corpus_fingerprint(
    chunks: Sequence[dict[str, Any]],
    model_name: str,
) -> str:
    """Deterministic SHA-256 fingerprint of corpus content + model_name."""
    h = hashlib.sha256()
    h.update(model_name.encode("utf-8"))
    for idx, ch in enumerate(chunks):
        cid = str(ch.get("chunk_id", idx))
        src = str(ch.get("source", ""))
        page = str(ch.get("page", ""))
        txt = str(ch.get("text", ""))
        h.update(f"{cid}|{src}|{page}|{len(txt)}|".encode("utf-8"))
        h.update(txt.encode("utf-8"))
    return h.hexdigest()


class DeterministicHashEmbedder:
    """Offline deterministic bag-of-ngrams embedder for unit tests (0 network)."""

    def __init__(self, dimension: int = 128, model_name: str = "deterministic-hash-v1"):
        self.dimension = int(dimension)
        self.model_name = model_name

    def _encode_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimension, dtype=np.float32)
        cleaned = re.sub(r"\s+", " ", (text or "").strip().lower())
        if not cleaned:
            return vec
        tokens = re.findall(r"[^\W_]+", cleaned, flags=re.UNICODE)
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
            # Character 3-grams for partial/morphological overlap
            if len(tok) >= 3:
                for i in range(len(tok) - 2):
                    ng = tok[i : i + 3]
                    d2 = hashlib.blake2b(ng.encode("utf-8"), digest_size=8).digest()
                    i2 = int.from_bytes(d2[:4], "little") % self.dimension
                    s2 = 0.25 if (d2[4] & 1) == 0 else -0.25
                    vec[i2] += s2
        return l2_normalize(vec)

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        mat = np.vstack([self._encode_one(t) for t in texts])
        return l2_normalize(mat)

    def embed_query(self, query: str) -> np.ndarray:
        return self._encode_one(query)


class FastEmbedProvider:
    """Optional CPU-only ONNX provider via fastembed (imported lazily)."""

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-small",
        cache_dir: str | Path | None = None,
        is_e5: bool | None = None,
    ):
        from fastembed import TextEmbedding  # type: ignore

        self.model_name = model_name
        self.is_e5 = ("e5" in model_name.lower()) if is_e5 is None else is_e5
        kwargs: dict[str, Any] = {"model_name": model_name}
        if cache_dir is not None:
            kwargs["cache_dir"] = str(cache_dir)
        self._model = TextEmbedding(**kwargs)
        probe = next(self._model.embed(["probe"]))
        self.dimension = int(len(probe))

    def embed_documents(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        prefixed = [f"passage: {t}" if self.is_e5 else t for t in texts]
        vecs = list(self._model.embed(prefixed))
        return l2_normalize(np.asarray(vecs, dtype=np.float32))

    def embed_query(self, query: str) -> np.ndarray:
        cleaned = (query or "").strip()
        if not cleaned:
            return np.zeros(self.dimension, dtype=np.float32)
        q = f"query: {cleaned}" if self.is_e5 else cleaned
        vec = next(self._model.embed([q]))
        return l2_normalize(np.asarray(vec, dtype=np.float32))


@dataclass
class SearchHit:
    chunk_id: str
    source: str
    text: str
    score: float
    page: int | None = None
    section: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class SemanticIndex:
    """NumPy exact cosine search index with safe JSON + NPZ persistence."""

    def __init__(self, provider: EmbeddingProvider):
        self.provider = provider
        self.chunks: list[dict[str, Any]] = []
        self.vectors: np.ndarray = np.zeros((0, provider.dimension), dtype=np.float32)
        self.fingerprint: str = ""
        self.model_name: str = provider.model_name

    def build_index(self, chunks: Sequence[dict[str, Any]]) -> None:
        """Build L2-normalized vector index from chunk dicts."""
        normalized_chunks: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, ch in enumerate(chunks):
            cid = str(ch.get("chunk_id") or f"chunk_{idx:05d}")
            if cid in seen_ids:
                cid = f"{cid}__dup_{idx}"
            seen_ids.add(cid)
            normalized_chunks.append(
                {
                    "chunk_id": cid,
                    "source": str(ch.get("source", "")),
                    "page": ch.get("page"),
                    "section": str(ch.get("section", "")),
                    "text": str(ch.get("text", "")),
                    "metadata": dict(ch.get("metadata") or {}),
                }
            )
        self.chunks = normalized_chunks
        texts = [c["text"] for c in self.chunks]
        self.vectors = l2_normalize(self.provider.embed_documents(texts))
        self.model_name = self.provider.model_name
        self.fingerprint = compute_corpus_fingerprint(self.chunks, self.model_name)

    def search(
        self,
        query: str,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[SearchHit]:
        """Exact cosine similarity search using NumPy matrix-vector product."""
        if not query or not query.strip() or len(self.chunks) == 0 or top_k <= 0:
            return []
        q_vec = l2_normalize(self.provider.embed_query(query))
        if float(np.linalg.norm(q_vec)) <= 1e-12:
            return []
        scores = self.vectors @ q_vec
        k = min(top_k, len(self.chunks))
        order = np.argsort(-scores)[:k]
        hits: list[SearchHit] = []
        for idx in order:
            sc = float(scores[idx])
            if sc < min_score:
                continue
            ch = self.chunks[int(idx)]
            hits.append(
                SearchHit(
                    chunk_id=ch["chunk_id"],
                    source=ch["source"],
                    text=ch["text"],
                    score=round(sc, 6),
                    page=ch.get("page"),
                    section=ch.get("section", ""),
                    metadata=dict(ch.get("metadata") or {}),
                )
            )
        return hits

    def save_index(self, cache_dir: str | Path) -> tuple[Path, Path]:
        """Persist vectors (.npz) and metadata (.json) safely without pickle."""
        out_dir = Path(cache_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        vec_path = out_dir / "vectors.npz"
        meta_path = out_dir / "metadata.json"
        np.savez_compressed(vec_path, vectors=self.vectors.astype(np.float32))
        meta = {
            "version": 1,
            "model_name": self.model_name,
            "dimension": int(self.vectors.shape[1]) if self.vectors.ndim == 2 else self.provider.dimension,
            "fingerprint": self.fingerprint,
            "chunk_count": len(self.chunks),
            "chunks": self.chunks,
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return vec_path, meta_path

    def load_index(
        self,
        cache_dir: str | Path,
        expected_fingerprint: str | None = None,
    ) -> bool:
        """Load persisted index; returns False if missing, corrupt, or fingerprint mismatch."""
        in_dir = Path(cache_dir)
        vec_path = in_dir / "vectors.npz"
        meta_path = in_dir / "metadata.json"
        if not vec_path.exists() or not meta_path.exists():
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("model_name") != self.provider.model_name:
                return False
            if expected_fingerprint and meta.get("fingerprint") != expected_fingerprint:
                return False
            with np.load(vec_path, allow_pickle=False) as data:
                if "vectors" not in data:
                    return False
                vecs = np.asarray(data["vectors"], dtype=np.float32)
            chunks = meta.get("chunks", [])
            if not isinstance(chunks, list) or vecs.ndim != 2 or vecs.shape[0] != len(chunks):
                return False
            self.chunks = chunks
            self.vectors = l2_normalize(vecs)
            self.fingerprint = str(meta.get("fingerprint", ""))
            self.model_name = str(meta.get("model_name", self.provider.model_name))
            return True
        except Exception:
            return False

    def invalidate_index(self, cache_dir: str | Path) -> None:
        """Clear in-memory index and remove persisted cache files."""
        self.chunks = []
        self.vectors = np.zeros((0, self.provider.dimension), dtype=np.float32)
        self.fingerprint = ""
        in_dir = Path(cache_dir)
        for name in ("vectors.npz", "metadata.json"):
            p = in_dir / name
            if p.exists():
                p.unlink()


def reciprocal_rank_fusion(
    tfidf_hits: Sequence[SearchHit],
    semantic_hits: Sequence[SearchHit],
    k: int = 60,
    tfidf_weight: float = 1.0,
    semantic_weight: float = 1.0,
    top_k: int = 5,
) -> list[SearchHit]:
    """Combine TF-IDF and Semantic rankings via Reciprocal Rank Fusion (1 / (k + rank))."""
    if top_k <= 0:
        return []
    rrf_scores: dict[str, float] = {}
    hit_by_id: dict[str, SearchHit] = {}

    for rank, hit in enumerate(tfidf_hits, start=1):
        rrf_scores[hit.chunk_id] = rrf_scores.get(hit.chunk_id, 0.0) + tfidf_weight / (k + rank)
        hit_by_id.setdefault(hit.chunk_id, hit)

    for rank, hit in enumerate(semantic_hits, start=1):
        rrf_scores[hit.chunk_id] = rrf_scores.get(hit.chunk_id, 0.0) + semantic_weight / (k + rank)
        hit_by_id.setdefault(hit.chunk_id, hit)

    ordered = sorted(rrf_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
    merged: list[SearchHit] = []
    for cid, score in ordered:
        base = hit_by_id[cid]
        merged.append(
            SearchHit(
                chunk_id=base.chunk_id,
                source=base.source,
                text=base.text,
                score=round(score, 6),
                page=base.page,
                section=base.section,
                metadata=dict(base.metadata),
            )
        )
    return merged


def hybrid_search_with_fallback(
    query: str,
    tfidf_search_fn: Callable[[str, int], list[SearchHit]],
    semantic_index: SemanticIndex | None,
    top_k: int = 5,
    rrf_k: int = 60,
    min_semantic_score: float = 0.0,
) -> tuple[list[SearchHit], str]:
    """Run Hybrid RRF search; gracefully fall back to TF-IDF if semantic is unavailable or fails."""
    tfidf_hits = tfidf_search_fn(query, max(top_k * 2, 10))
    if semantic_index is None:
        return tfidf_hits[:top_k], "tfidf_fallback_no_index"
    try:
        sem_hits = semantic_index.search(query, top_k=max(top_k * 2, 10), min_score=min_semantic_score)
    except Exception:
        return tfidf_hits[:top_k], "tfidf_fallback_semantic_error"
    if not sem_hits:
        return tfidf_hits[:top_k], "tfidf_fallback_empty_semantic"
    merged = reciprocal_rank_fusion(tfidf_hits, sem_hits, k=rrf_k, top_k=top_k)
    return merged, "hybrid_rrf"
