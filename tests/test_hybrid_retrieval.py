"""Offline deterministic unit tests for V1.3 Phase B Hybrid Retrieval (0 network)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from embedding_index import (
    EmbeddingIndex,
    compute_index_fingerprint,
    l2_normalize,
    stable_chunk_id,
)
from hybrid_retriever import (
    HybridConfig,
    HybridRetriever,
    build_retriever,
    score_gated_weighted_rrf,
)
from retriever import Chunk, Retriever, SearchHit
from semantic_retriever import SemanticRetriever, is_semantic_enabled


SAMPLE_CHUNKS = [
    Chunk("16-mau-dong-tu.md", None, "Look forward to + V-ing nghĩa là mong đợi.", heading="Look forward to"),
    Chunk("18-thoi-gian.md", None, "By nhấn mạnh hạn chót deadline. Until chỉ kéo dài.", heading="By và Until"),
    Chunk("04-toeic-parts.pdf", 2, "TOEIC Part 5 Incomplete Sentences tests grammar and word forms.", heading="Part 5"),
]


class _FakeEmbedder:
    model_name = "fake-test-embedder"
    dimension = 4

    def embed_documents(self, texts):
        vecs = []
        for t in texts:
            tl = t.lower()
            v = [
                1.0 if ("look forward" in tl or "mong đợi" in tl) else 0.0,
                1.0 if ("deadline" in tl or "hạn chót" in tl or "until" in tl) else 0.0,
                1.0 if ("part 5" in tl or "grammar" in tl) else 0.0,
                0.1,
            ]
            vecs.append(v)
        return np.asarray(vecs, dtype=np.float32)

    def embed_query(self, query):
        return self.embed_documents([query])[0]


class TestHybridRetrievalV13B(unittest.TestCase):
    def test_embedding_index_atomic_persistence_and_invalidation(self):
        emb = _FakeEmbedder()
        idx = EmbeddingIndex(emb.model_name, emb.dimension)
        vecs = emb.embed_documents([c.text for c in SAMPLE_CHUNKS])
        idx.build(SAMPLE_CHUNKS, vecs)
        self.assertEqual(idx.vectors.shape, (3, 4))

        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "sem_idx"
            idx.save_atomic(cdir)
            self.assertTrue((cdir / "vectors.npz").exists())
            self.assertTrue((cdir / "metadata.json").exists())

            reloaded = EmbeddingIndex(emb.model_name, emb.dimension)
            self.assertTrue(reloaded.load(cdir, SAMPLE_CHUNKS, expected_fingerprint=idx.fingerprint))
            self.assertEqual(len(reloaded.chunks), 3)

            # Deleted document -> fingerprint mismatch & missing chunk rejected
            self.assertFalse(reloaded.load(cdir, SAMPLE_CHUNKS[:2], expected_fingerprint=idx.fingerprint))

            # Model mismatch rejected
            wrong_model = EmbeddingIndex("other-model", emb.dimension)
            self.assertFalse(wrong_model.load(cdir, SAMPLE_CHUNKS))

            # Corrupt JSON rejected safely
            (cdir / "metadata.json").write_text("{bad json", encoding="utf-8")
            self.assertFalse(reloaded.load(cdir, SAMPLE_CHUNKS))

            # Invalidation cleans disk & memory
            idx.invalidate(cdir)
            self.assertEqual(len(idx.chunks), 0)
            self.assertFalse((cdir / "vectors.npz").exists())

    def test_empty_corpus_and_duplicate_chunks(self):
        emb = _FakeEmbedder()
        idx = EmbeddingIndex(emb.model_name, emb.dimension)
        idx.build([], np.zeros((0, 4), dtype=np.float32))
        self.assertEqual(idx.search(np.ones(4, dtype=np.float32)), [])

        dup_chunks = [SAMPLE_CHUNKS[0], SAMPLE_CHUNKS[0], SAMPLE_CHUNKS[1]]
        idx.build(dup_chunks, emb.embed_documents([c.text for c in dup_chunks]))
        self.assertEqual(len(idx.chunks), 2)

    def test_score_gated_weighted_rrf_and_oos_gating(self):
        c1, c2, c3 = SAMPLE_CHUNKS
        cfg = HybridConfig(min_semantic_score=0.58, min_lexical_score=0.08, strong_lexical_threshold=0.45)

        # Weak semantic below gate (0.40) and no lexical -> OOS empty result
        oos = score_gated_weighted_rrf([], [SearchHit(c1, 0.40)], config=cfg, top_k=3)
        self.assertEqual(oos, [])

        # Strong lexical top-1 protected from displacement
        fused = score_gated_weighted_rrf(
            [SearchHit(c2, 0.70), SearchHit(c1, 0.20)],
            [SearchHit(c1, 0.90), SearchHit(c3, 0.85)],
            config=cfg,
            top_k=3,
        )
        self.assertEqual(fused[0].chunk.filename, "18-thoi-gian.md")
        self.assertEqual(len(fused), 3)

        # Paraphrase recovery: semantic strong (>=0.58), lexical empty -> semantic hit returned
        para = score_gated_weighted_rrf([], [SearchHit(c1, 0.88)], config=cfg, top_k=3)
        self.assertEqual(len(para), 1)
        self.assertEqual(para[0].chunk.filename, "16-mau-dong-tu.md")

    def test_feature_flag_default_off_and_safe_fallback(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ENABLE_SEMANTIC_RETRIEVAL", None)
            self.assertFalse(is_semantic_enabled())
            ret = build_retriever(SAMPLE_CHUNKS)
            self.assertIsInstance(ret, Retriever)

        # Missing fastembed when enabled -> gracefully returns plain TF-IDF Retriever
        with patch("hybrid_retriever.is_available", return_value=False):
            ret = build_retriever(SAMPLE_CHUNKS, enable_semantic=True)
            self.assertIsInstance(ret, Retriever)

        # Runtime error in semantic search -> falls back to TF-IDF without crashing
        class _BrokenSemantic(SemanticRetriever):
            def search_semantic(self, query, top_k=5, min_score=0.0):
                raise RuntimeError("onnx crash")

        lexical = Retriever(SAMPLE_CHUNKS)
        hyb = HybridRetriever(
            lexical,
            _BrokenSemantic(SAMPLE_CHUNKS, embedder=_FakeEmbedder()),
            config=HybridConfig(conditional_lexical_fast_path=False),
        )
        hits = hyb.search("Look forward to", top_k=2)
        self.assertEqual(hyb.last_mode, "tfidf_fallback")
        self.assertTrue(len(hits) >= 1)

    def test_conditional_lexical_fast_path_and_oos_abstention(self):
        lexical = Retriever(SAMPLE_CHUNKS)

        class _CountingSemantic(SemanticRetriever):
            calls = 0

            def search_semantic(self, query, top_k=5, min_score=0.0):
                self.calls += 1
                return []

        sem = _CountingSemantic(SAMPLE_CHUNKS, embedder=_FakeEmbedder())
        hyb = HybridRetriever(lexical, sem, config=HybridConfig())

        # Strong lexical match -> lexical_fast_path skips semantic inference (0 calls)
        fast_hits = hyb.search("Look forward to V-ing mong đợi", top_k=2)
        self.assertEqual(hyb.last_mode, "lexical_fast_path")
        self.assertEqual(sem.calls, 0)
        self.assertTrue(len(fast_hits) >= 1)

        # OOS query -> intentional abstention returns empty list, never weak lexical hits
        oos_hits = hyb.search("quantum entanglement physics xyzzy", top_k=2)
        self.assertEqual(hyb.last_mode, "abstain_no_relevant_source")
        self.assertEqual(oos_hits, [])


if __name__ == "__main__":
    unittest.main()
