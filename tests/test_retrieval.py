import math
from unittest.mock import patch

import pytest

from contextprune.embeddings import HashingEmbedder
from contextprune.retrieval import LexicalReranker, hybrid, is_test_or_doc, naive_vector, rrf
from contextprune.store import Store
from contextprune.types import Chunk, SearchHit


def chunk(path: str, symbol: str, text: str, start: int = 1) -> Chunk:
    return Chunk(
        path=path,
        language="python",
        kind="function",
        symbol=symbol,
        start_line=start,
        end_line=start,
        text=text,
    )


def hit(item: Chunk) -> SearchHit:
    return SearchHit(chunk=item, score=1.0, source="vector")


@pytest.fixture
def store() -> Store:
    db = Store(":memory:", HashingEmbedder())
    db.replace_file("target.py", "1", [chunk("target.py", "UniqueNeedle", "pass")])
    distractor = "UniqueNeedle " + "filler " * 100
    db.replace_file("other.py", "2", [chunk("other.py", "other", distractor)])
    return db


def test_rrf_math_and_span_deduplication() -> None:
    a = chunk("a.py", "a", "a")
    b = chunk("b.py", "b", "b")
    same_span = chunk("a.py", "different", "different text")
    result = rrf([[hit(a), hit(b), hit(same_span)], [hit(b), hit(a)]], k=10)
    assert [item.chunk for item in result] == [a, b]
    assert math.isclose(result[0].score, 1 / 11 + 1 / 12)
    assert math.isclose(result[1].score, 1 / 12 + 1 / 11)
    assert all(item.source == "rrf" for item in result)


def test_hybrid_rerank_finds_exact_symbol_over_vector(store: Store) -> None:
    query = "UniqueNeedle"
    assert naive_vector(store, query, 1)[0].chunk.path == "other.py"
    assert hybrid(store, query, 1)[0].chunk.path == "target.py"
    result = hybrid(store, query, 1, reranker=LexicalReranker())
    assert result[0].chunk.path == "target.py"
    assert result[0].source == "rerank"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/helpers.py", True),
        ("pkg/__tests__/a.js", True),
        ("test-d/types.ts", True),
        ("src/test_cache.py", True),
        ("cmd/cache_test.go", True),
        ("src/cache.test.ts", True),
        ("src/cache.spec.tsx", True),
        ("docs/conf.py", True),
        ("README.md", True),
        ("guide/intro.rst", True),
        ("src/cache.py", False),
        ("src/latest.py", False),
        ("src/contest.py", False),
        ("src/testing.py", False),
        ("doc/man_docs.go", False),
    ],
)
def test_test_and_documentation_paths(path: str, expected: bool) -> None:
    assert is_test_or_doc(path) is expected


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("evict cache", "src/cache.py"),
        ("evict latest cache", "src/cache.py"),
        ("Tests: evict cache", "tests/test_cache.py"),
    ],
)
def test_source_outranks_tests_unless_the_query_asks_for_them(query: str, first: str) -> None:
    with Store(embedder=HashingEmbedder()) as db:
        source = "evict cache " + "filler " * 100
        db.replace_file("src/cache.py", "1", [chunk("src/cache.py", "evict", source)])
        test = chunk("tests/test_cache.py", "test_evict", "evict cache")
        db.replace_file("tests/test_cache.py", "2", [test])
        assert naive_vector(db, query, 1)[0].chunk == test
        assert hybrid(db, query, 1)[0].chunk.path == first


def test_lexical_reranker_promotes_exact_qualified_symbol() -> None:
    distractor = hit(chunk("a.py", "other", "needle"))
    target = hit(chunk("b.py", "Thing.needle", "unrelated"))
    result = LexicalReranker().rerank("needle", [distractor, target], 1)
    assert result[0].chunk == target.chunk
    assert result[0].source == "rerank"


def test_limits_and_fetch_size(store: Store) -> None:
    with (
        patch.object(store, "bm25", wraps=store.bm25) as bm25,
        patch.object(store, "vector_search", wraps=store.vector_search) as vector,
    ):
        result = hybrid(store, "UniqueNeedle", 1, fetch_k=2)
        assert len(result) == 1
        bm25.assert_called_once_with("UniqueNeedle", 2)
        vector.assert_called_once_with("UniqueNeedle", 2)
    assert len(hybrid(store, "UniqueNeedle", 10, fetch_k=1)) <= 2
    assert hybrid(store, "UniqueNeedle", 0) == []
    assert hybrid(store, "UniqueNeedle", 1, fetch_k=0) == []
    assert naive_vector(store, "UniqueNeedle", 0) == []
    assert LexicalReranker().rerank("x", [], 0) == []


def test_short_relevant_chunk_beats_long_chunk_of_common_words() -> None:
    padded = hit(chunk("a.py", "misc", "# how does the of and to it is\n" * 40))
    relevant = hit(chunk("b.py", "load", "read header from socket"))
    result = LexicalReranker().rerank("how does the server read the header", [padded, relevant], 2)
    assert [item.chunk for item in result] == [relevant.chunk, padded.chunk]


def test_reranker_keeps_strong_vector_hit_without_lexical_overlap() -> None:
    semantic = hit(chunk("a.py", "evict", "drop_oldest(entries)"))
    lexical = [hit(chunk(f"m{i}.py", "f", "cache limit cache limit", i + 1)) for i in range(20)]
    result = LexicalReranker().rerank("cache limit", [semantic, *lexical], 5)
    assert semantic.chunk in [item.chunk for item in result]


def test_rrf_weights_shift_the_fused_order(store: Store) -> None:
    query = "UniqueNeedle"
    lexical = hybrid(store, query, 1, bm25_weight=2.0)
    semantic = hybrid(store, query, 1, vector_weight=2.0)
    assert lexical[0].chunk.path == "target.py"
    assert semantic[0].chunk.path == "other.py"
