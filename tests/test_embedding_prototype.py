"""Offline deterministic unit tests for evaluation/embedding_prototype.py (0 network)."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from evaluation.embedding_prototype import (
    DeterministicHashEmbedder,
    SearchHit,
    SemanticIndex,
    compute_corpus_fingerprint,
    hybrid_search_with_fallback,
    l2_normalize,
    reciprocal_rank_fusion,
)


SAMPLE_CHUNKS = [
    {
        "chunk_id": "c1",
        "source": "16-mau-dong-tu.md",
        "page": None,
        "section": "Used to, be used to và get used to",
        "text": "Used to + V0 diễn tả thói quen quá khứ. Be used to + V-ing nghĩa là đã quen với.",
        "metadata": {"lang": "vi"},
    },
    {
        "chunk_id": "c2",
        "source": "18-thoi-gian.md",
        "page": None,
        "section": "By và Until",
        "text": "By nhấn mạnh hạn chót deadline phải hoàn thành trước mốc thời gian. Until chỉ hành động kéo dài.",
        "metadata": {"lang": "vi"},
    },
    {
        "chunk_id": "c3",
        "source": "04-toeic-parts.pdf",
        "page": 2,
        "section": "Part 5 Incomplete Sentences",
        "text": "TOEIC Part 5 tests grammar, word forms, nouns, verbs, adjectives, and business vocabulary.",
        "metadata": {"lang": "en"},
    },
]


class TestEmbeddingPrototype(unittest.TestCase):
    def setUp(self):
        self.embedder = DeterministicHashEmbedder(dimension=64)
        self.index = SemanticIndex(self.embedder)
        self.index.build_index(SAMPLE_CHUNKS)

    def test_dimensions_and_l2_normalization(self):
        self.assertEqual(self.index.vectors.shape, (3, 64))
        norms = np.linalg.norm(self.index.vectors, axis=1)
        for n in norms:
            self.assertAlmostEqual(float(n), 1.0, places=5)
        zero = l2_normalize(np.zeros(64, dtype=np.float32))
        self.assertEqual(float(np.linalg.norm(zero)), 0.0)

    def test_empty_query_returns_no_hits(self):
        self.assertEqual(self.index.search(""), [])
        self.assertEqual(self.index.search("   "), [])

    def test_vietnamese_unicode_and_english_queries(self):
        vi_hits = self.index.search("thói quen quá khứ đã quen với", top_k=2)
        self.assertTrue(len(vi_hits) >= 1)
        self.assertEqual(vi_hits[0].chunk_id, "c1")
        self.assertEqual(vi_hits[0].source, "16-mau-dong-tu.md")

        en_hits = self.index.search("TOEIC Part 5 grammar word forms", top_k=2)
        self.assertTrue(len(en_hits) >= 1)
        self.assertEqual(en_hits[0].chunk_id, "c3")
        self.assertEqual(en_hits[0].page, 2)

    def test_duplicate_chunk_ids_handled_stably(self):
        dup_chunks = [
            {"chunk_id": "dup", "source": "a.md", "text": "alpha beta"},
            {"chunk_id": "dup", "source": "b.md", "text": "gamma delta"},
        ]
        idx = SemanticIndex(self.embedder)
        idx.build_index(dup_chunks)
        ids = [c["chunk_id"] for c in idx.chunks]
        self.assertEqual(len(set(ids)), 2)

    def test_persistence_fingerprint_invalidation_and_corrupt_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "idx"
            self.index.save_index(cache_dir)
            self.assertTrue((cache_dir / "vectors.npz").exists())
            self.assertTrue((cache_dir / "metadata.json").exists())

            reloaded = SemanticIndex(self.embedder)
            ok = reloaded.load_index(cache_dir, expected_fingerprint=self.index.fingerprint)
            self.assertTrue(ok)
            self.assertEqual(len(reloaded.chunks), 3)

            # Fingerprint mismatch rejected
            self.assertFalse(reloaded.load_index(cache_dir, expected_fingerprint="wrong_fp"))

            # Corrupt cache handled safely
            (cache_dir / "metadata.json").write_text("{corrupt json", encoding="utf-8")
            self.assertFalse(reloaded.load_index(cache_dir))

            # Invalidation removes files and clears memory
            self.index.invalidate_index(cache_dir)
            self.assertEqual(len(self.index.chunks), 0)
            self.assertFalse((cache_dir / "vectors.npz").exists())

    def test_fingerprint_changes_on_content_or_model_change(self):
        fp1 = compute_corpus_fingerprint(SAMPLE_CHUNKS, "model-a")
        fp2 = compute_corpus_fingerprint(SAMPLE_CHUNKS, "model-b")
        self.assertNotEqual(fp1, fp2)

    def test_rrf_fusion_and_fallback(self):
        h1 = SearchHit("c1", "16-mau-dong-tu.md", "txt1", 0.9)
        h2 = SearchHit("c2", "18-thoi-gian.md", "txt2", 0.5)
        h3 = SearchHit("c3", "04-toeic-parts.pdf", "txt3", 0.8, page=2)
        fused = reciprocal_rank_fusion([h1, h2], [h3, h1], k=60, top_k=3)
        # c1 appears in both lists so must rank first
        self.assertEqual(fused[0].chunk_id, "c1")
        self.assertEqual(len(fused), 3)

        # Fallback when semantic index raises error
        class BrokenIndex(SemanticIndex):
            def search(self, query, top_k=5, min_score=0.0):
                raise RuntimeError("boom")

        broken = BrokenIndex(self.embedder)
        hits, mode = hybrid_search_with_fallback(
            "test",
            lambda q, k: [h1, h2],
            broken,
            top_k=2,
        )
        self.assertEqual(mode, "tfidf_fallback_semantic_error")
        self.assertEqual([h.chunk_id for h in hits], ["c1", "c2"])

    def test_min_score_no_result_handling(self):
        hits = self.index.search("completely unrelated xyzzy", top_k=3, min_score=0.99)
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
