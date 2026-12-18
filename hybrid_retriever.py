"""Score-Gated Weighted Reciprocal Rank Fusion (RRF) Hybrid Retriever (V1.3 Phase B).

Combines production TF-IDF (retriever.Retriever) with optional CPU-only SemanticRetriever.
Falls back gracefully to TF-IDF whenever semantic retrieval is disabled, unavailable, or errors.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence

from embedding_index import stable_chunk_id
from retriever import Chunk, Retriever, SearchHit
from semantic_retriever import SemanticRetriever, is_available, is_semantic_enabled

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class HybridConfig:
    """Frozen, explainable defaults tuned on V1.3 dev/audit (never tuned on acceptance)."""

    w_lexical: float = 0.7
    w_semantic: float = 0.3
    rrf_k: int = 40
    candidate_k: int = 10
    min_semantic_score: float = 0.58
    min_lexical_score: float = 0.22
    strong_lexical_threshold: float = 0.45
    conditional_lexical_fast_path: bool = True
    lightweight_rerank: bool = True


def _lightweight_rerank_bonus(question: str, chunk: Chunk) -> float:
    """Zero-model lightweight reranking bonus based on normalized title/heading term coverage."""
    from retriever import normalized_words, topic_terms

    q_terms = topic_terms(normalized_words(question))
    if not q_terms or not chunk.heading:
        return 0.0
    h_terms = topic_terms(normalized_words(chunk.heading))
    overlap = len(q_terms & h_terms)
    if overlap == 0:
        return 0.0
    # Small bounded tie-breaker (max +0.004) so it refines close RRF ranks without overriding strong signals
    return round(min(0.004, 0.002 * (overlap / max(len(q_terms), 1))), 6)


def score_gated_weighted_rrf(
    lexical_hits: Sequence[SearchHit],
    semantic_hits: Sequence[SearchHit],
    config: HybridConfig = HybridConfig(),
    top_k: int = 3,
) -> list[SearchHit]:
    """Fuse lexical and semantic hits with pre-fusion score gating and weighted RRF.

    - Semantic hits below `min_semantic_score` are dropped BEFORE RRF so weak semantic
      matches never inflate out-of-scope queries.
    - Lexical hits below `min_lexical_score` are dropped BEFORE RRF.
    - Only documents present in a list receive that list's RRF term (rank starts at 1).
    - If lexical top-1 is very strong (>= `strong_lexical_threshold`) and semantic top-1
      is absent or weak, lexical top-1 is protected from being displaced.
    """
    if top_k <= 0:
        return []

    gated_lex = [h for h in lexical_hits if h.score >= config.min_lexical_score]
    gated_sem = [h for h in semantic_hits if h.score >= config.min_semantic_score]

    if not gated_lex and not gated_sem:
        return []
    if not gated_sem:
        return list(gated_lex[:top_k])

    rrf_scores: dict[str, float] = {}
    hit_by_id: dict[str, SearchHit] = {}

    for rank, hit in enumerate(gated_lex, start=1):
        cid = stable_chunk_id(hit.chunk)
        if cid not in hit_by_id:
            hit_by_id[cid] = hit
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + config.w_lexical / (config.rrf_k + rank)

    seen_sem: set[str] = set()
    for rank, hit in enumerate(gated_sem, start=1):
        cid = stable_chunk_id(hit.chunk)
        if cid in seen_sem:
            continue
        seen_sem.add(cid)
        hit_by_id.setdefault(cid, hit)
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + config.w_semantic / (config.rrf_k + rank)

    # Protect strong exact lexical top-1 from displacement
    if gated_lex and gated_lex[0].score >= config.strong_lexical_threshold:
        top_lex_id = stable_chunk_id(gated_lex[0].chunk)
        rrf_scores[top_lex_id] = max(rrf_scores.get(top_lex_id, 0.0), max(rrf_scores.values()) + 1e-6)

    # Deterministic tie-breaking by (-score, chunk_id)
    ordered = sorted(rrf_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
    return [SearchHit(chunk=hit_by_id[cid].chunk, score=round(score, 6)) for cid, score in ordered]


class HybridRetriever:
    """Drop-in Retriever wrapper supporting opt-in Score-Gated Weighted RRF with TF-IDF fallback."""

    def __init__(
        self,
        lexical: Retriever,
        semantic: SemanticRetriever | None = None,
        config: HybridConfig = HybridConfig(),
    ):
        self.lexical = lexical
        self.semantic = semantic
        self.config = config
        self.chunks: list[Chunk] = lexical.chunks
        self.last_mode: str = "tfidf"

    def search(self, question: str, top_k: int = 3) -> list[SearchHit]:
        """Conditional Score-Gated Weighted RRF with intentional OOS abstention & TF-IDF fallback."""
        if self.semantic is None:
            self.last_mode = "tfidf"
            return self.lexical.search(question, top_k=top_k)

        cand_k = max(top_k, self.config.candidate_k)
        lex_hits = self.lexical.search(question, top_k=cand_k)
        gated_lex = [h for h in lex_hits if h.score >= self.config.min_lexical_score]

        # Conditional Hybrid fast path: skip ONNX inference when lexical top-1 is already strong
        if (
            self.config.conditional_lexical_fast_path
            and gated_lex
            and gated_lex[0].score >= self.config.strong_lexical_threshold
        ):
            self.last_mode = "lexical_fast_path"
            return gated_lex[:top_k]

        try:
            sem_hits = self.semantic.search_semantic(
                question,
                top_k=cand_k,
                min_score=self.config.min_semantic_score,
            )
        except Exception as exc:
            LOGGER.warning("Semantic retrieval failed (%s); falling back to TF-IDF.", type(exc).__name__)
            self.last_mode = "tfidf_fallback"
            return lex_hits[:top_k]

        if not gated_lex and not sem_hits:
            self.last_mode = "abstain_no_relevant_source"
            return []

        if not sem_hits:
            self.last_mode = "lexical_only_after_gate"
            return gated_lex[:top_k]

        self.last_mode = "hybrid_rrf"
        fused = score_gated_weighted_rrf(gated_lex, sem_hits, config=self.config, top_k=top_k)
        if self.config.lightweight_rerank and len(fused) > 1:
            reranked = [
                SearchHit(
                    chunk=h.chunk,
                    score=round(h.score + _lightweight_rerank_bonus(question, h.chunk), 6),
                )
                for h in fused
            ]
            reranked.sort(key=lambda h: (-h.score, stable_chunk_id(h.chunk)))
            return reranked
        return fused


def build_retriever(
    chunks: list[Chunk],
    *,
    lexical: Retriever | None = None,
    enable_semantic: bool | None = None,
    config: HybridConfig = HybridConfig(),
) -> Retriever | HybridRetriever:
    """Factory used by app.py: returns plain TF-IDF Retriever when feature flag is OFF."""
    lex = lexical if lexical is not None else Retriever(chunks)
    use_sem = is_semantic_enabled() if enable_semantic is None else enable_semantic
    if not use_sem:
        return lex
    if not is_available():
        LOGGER.warning("ENABLE_SEMANTIC_RETRIEVAL=true but fastembed/numpy unavailable; using TF-IDF.")
        return lex
    try:
        sem = SemanticRetriever(chunks)
        return HybridRetriever(lex, sem, config=config)
    except Exception as exc:
        LOGGER.warning("Failed to initialize SemanticRetriever (%s); using TF-IDF.", type(exc).__name__)
        return lex
