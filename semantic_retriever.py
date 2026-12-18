"""Optional CPU-only Semantic Retriever for TOEIC Tutor AI (V1.3 Phase B).

Lazy-loaded, zero network calls at import time, and completely inactive unless
ENABLE_SEMANTIC_RETRIEVAL=true.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Protocol, Sequence

from embedding_index import (
    EmbeddingIndex,
    chunk_embed_text,
    compute_index_fingerprint,
)
from retriever import Chunk, SearchHit

LOGGER = logging.getLogger(__name__)

DEFAULT_SEMANTIC_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_CACHE_ROOT = Path(".cache")


def is_semantic_enabled() -> bool:
    """Feature flag: default OFF so Render Free 512MB RAM and TF-IDF baseline stay untouched."""
    val = (os.getenv("ENABLE_SEMANTIC_RETRIEVAL") or "false").strip().lower()
    return val in {"1", "true", "yes", "on"}


def configured_model_name() -> str:
    return (os.getenv("SEMANTIC_MODEL_NAME") or DEFAULT_SEMANTIC_MODEL).strip() or DEFAULT_SEMANTIC_MODEL


def is_available() -> bool:
    """Return True if optional CPU-only embedding dependencies (numpy + fastembed) are importable."""
    try:
        import fastembed  # noqa: F401
        import numpy  # noqa: F401

        return True
    except Exception:
        return False


class EmbedderProtocol(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]): ...

    def embed_query(self, query: str): ...


class FastEmbedCPUProvider:
    """Lazy-loaded CPU-only ONNX provider via fastembed."""

    def __init__(
        self,
        model_name: str = DEFAULT_SEMANTIC_MODEL,
        cache_dir: str | Path | None = None,
    ):
        from fastembed import TextEmbedding  # type: ignore

        self.model_name = model_name
        self._is_e5 = "e5" in model_name.lower()
        kwargs = {"model_name": model_name}
        if cache_dir is not None:
            kwargs["cache_dir"] = str(cache_dir)
        self._model = TextEmbedding(**kwargs)
        probe = next(self._model.embed(["probe"]))
        self.dimension = int(len(probe))

    def embed_documents(self, texts: Sequence[str]):
        import numpy as np

        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        inputs = [f"passage: {t}" if self._is_e5 else t for t in texts]
        return np.asarray(list(self._model.embed(inputs)), dtype=np.float32)

    def embed_query(self, query: str):
        import numpy as np

        cleaned = (query or "").strip()
        if not cleaned:
            return np.zeros(self.dimension, dtype=np.float32)
        q = f"query: {cleaned}" if self._is_e5 else cleaned
        return np.asarray(next(self._model.embed([q])), dtype=np.float32)


class SemanticRetriever:
    """Semantic search over Chunk lists with persistent local EmbeddingIndex."""

    def __init__(
        self,
        chunks: Sequence[Chunk],
        *,
        embedder: EmbedderProtocol | None = None,
        model_name: str | None = None,
        cache_dir: str | Path | None = None,
        model_cache_dir: str | Path | None = None,
    ):
        self.chunks = list(chunks)
        self.model_name = embedder.model_name if embedder is not None else (model_name or configured_model_name())
        self._embedder = embedder
        self.cache_dir = Path(cache_dir) if cache_dir is not None else (DEFAULT_CACHE_ROOT / "semantic-index-v13")
        self.model_cache_dir = (
            Path(model_cache_dir) if model_cache_dir is not None else (DEFAULT_CACHE_ROOT / "fastembed-v13")
        )
        self._index: EmbeddingIndex | None = None

    def _ensure_embedder(self) -> EmbedderProtocol:
        if self._embedder is None:
            self._embedder = FastEmbedCPUProvider(
                model_name=self.model_name,
                cache_dir=self.model_cache_dir,
            )
        return self._embedder

    def build_or_load_index(self) -> EmbeddingIndex:
        """Load valid persisted index if fingerprint matches; otherwise build and save atomically."""
        if self._index is not None:
            return self._index

        emb = self._ensure_embedder()
        idx = EmbeddingIndex(model_name=emb.model_name, dimension=emb.dimension)
        expected_fp = compute_index_fingerprint(self.chunks, emb.model_name, emb.dimension)

        if idx.load(self.cache_dir, self.chunks, expected_fingerprint=expected_fp):
            self._index = idx
            return idx

        texts = [chunk_embed_text(ch) for ch in self.chunks]
        vecs = emb.embed_documents(texts)
        idx.build(self.chunks, vecs)
        try:
            idx.save_atomic(self.cache_dir)
        except OSError as exc:
            LOGGER.warning("Could not persist semantic index: %s", type(exc).__name__)
        self._index = idx
        return idx

    def search_semantic(self, query: str, top_k: int = 5, min_score: float = 0.0) -> list[SearchHit]:
        """Return top-k semantic SearchHit results preserving original Chunk metadata."""
        if not query or not query.strip() or not self.chunks or top_k <= 0:
            return []
        idx = self.build_or_load_index()
        emb = self._ensure_embedder()
        q_vec = emb.embed_query(query)
        raw = idx.search(q_vec, top_k=top_k, min_score=min_score)
        return [SearchHit(chunk=ch, score=sc) for ch, sc, _ in raw]
