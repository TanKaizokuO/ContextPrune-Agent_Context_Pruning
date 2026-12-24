"""Vector and lexical retrieval with reciprocal rank fusion and reranking."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from .store import Store
from .text import query_terms, tokenize
from .types import Reranker, SearchHit

if TYPE_CHECKING:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

# Tests and docs repeat the words of the code they cover and would crowd it out of the results.
_TEST_OR_DOC_FACTOR = 0.5
# "doc" is absent because Go projects keep source packages under that name.
_TEST_OR_DOC_DIRS = {"test", "tests", "__tests__", "testdata", "docs"}
_TEST_FILE = re.compile(r"^test_|_test\.|\.test\.|\.spec\.|^conftest\.")
_DOC_SUFFIXES = {".md", ".mdx", ".rst", ".txt", ".adoc"}
# A query with any of these as a whole word wants tests or docs, so they keep their full score.
_TEST_OR_DOC_WORDS = frozenset(
    {"test", "tests", "testing", "doc", "docs", "documentation", "readme", "changelog"}
)

# A cross-encoder scores every hit it gets, so its time grows with this number.
_RERANK_LIMIT = 100


def is_test_or_doc(path: str) -> bool:
    """Tell from a repository-relative path whether a file is a test or documentation."""
    file = PurePosixPath(path.casefold())
    return (
        any(part in _TEST_OR_DOC_DIRS or part.startswith("test-") for part in file.parts[:-1])
        or _TEST_FILE.search(file.name) is not None
        or file.suffix in _DOC_SUFFIXES
    )


def rrf(
    rank_lists: Sequence[Sequence[SearchHit]],
    k: int = 60,
    *,
    weights: Sequence[float] | None = None,
) -> list[SearchHit]:
    """Fuse ranked lists, counting a span at most once in each list."""
    if k < 0:
        raise ValueError("k must be non-negative")
    if weights is None:
        weights = [1.0] * len(rank_lists)
    scores: dict[tuple[str, int, int], float] = {}
    chunks: dict[tuple[str, int, int], SearchHit] = {}
    for ranking, weight in zip(rank_lists, weights, strict=True):
        seen: set[tuple[str, int, int]] = set()
        for rank, hit in enumerate(ranking, 1):
            chunk = hit.chunk
            key = (chunk.path, chunk.start_line, chunk.end_line)
            if key in seen:
                continue
            seen.add(key)
            chunks.setdefault(key, hit)
            scores[key] = scores.get(key, 0.0) + weight / (k + rank)
    return [
        SearchHit(chunk=chunks[key].chunk, score=score, source="rrf")
        for key, score in sorted(scores.items(), key=lambda item: -item[1])
    ]


def naive_vector(store: Store, query: str, k: int) -> list[SearchHit]:
    if k <= 0:
        return []
    return store.vector_search(query, k)


def hybrid(
    store: Store,
    query: str,
    k: int,
    *,
    reranker: Reranker | None = None,
    fetch_k: int = 200,
    rrf_k: int = 60,
    bm25_weight: float = 1.0,
    vector_weight: float = 1.0,
) -> list[SearchHit]:
    if k <= 0 or fetch_k <= 0:
        return []
    hits = rrf(
        [store.bm25(query, fetch_k), store.vector_search(query, fetch_k)],
        k=rrf_k,
        weights=(bm25_weight, vector_weight),
    )
    if _TEST_OR_DOC_WORDS.isdisjoint(re.findall(r"\w+", query.casefold())):
        hits = [
            replace(hit, score=hit.score * _TEST_OR_DOC_FACTOR)
            if is_test_or_doc(hit.chunk.path)
            else hit
            for hit in hits
        ]
        hits.sort(key=lambda hit: -hit.score)
    if reranker is not None:
        return reranker.rerank(query, hits[: max(k, _RERANK_LIMIT)], k)[:k]
    return hits[:k]


class LexicalReranker:
    """Refine the incoming order with BM25-style evidence, favouring exact symbol names.

    IDF and average length come from the candidates themselves. The incoming rank is a prior
    large enough that, exact symbol matches aside, the first hit stays within the top five.
    """

    k1 = 1.2
    b = 0.75
    symbol_weight = 3
    path_weight = 2
    lexical_weight = 0.5
    rank_decay = 5
    exact_bonus = 2.0

    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> list[SearchHit]:
        if top_k <= 0 or not hits:
            return []
        terms = query_terms(query)
        documents = [Counter(tokenize(hit.chunk.text)) for hit in hits]
        lengths = [document.total() for document in documents]
        average = sum(lengths) / len(lengths) or 1.0
        for hit, document in zip(hits, documents, strict=True):
            for term in tokenize(hit.chunk.symbol):
                document[term] += self.symbol_weight
            for term in tokenize(hit.chunk.path):
                document[term] += self.path_weight
        idf: dict[str, float] = {}
        for term in terms:
            found = sum(term in document for document in documents)
            # A term no candidate has cannot separate them; counting it only dilutes the rest.
            if found:
                idf[term] = math.log(1 + (len(documents) - found + 0.5) / (found + 0.5))
        total = sum(idf.values())
        query_name = query.strip().casefold()
        ranked: list[SearchHit] = []
        for rank, (hit, document, length) in enumerate(zip(hits, documents, lengths, strict=True)):
            norm = self.k1 * (1 - self.b + self.b * length / average)
            matched = sum(weight * document[t] / (document[t] + norm) for t, weight in idf.items())
            score = self.rank_decay / (self.rank_decay + rank)
            if total:
                score += self.lexical_weight * matched / total
            symbol = hit.chunk.symbol.casefold()
            if query_name and query_name in (symbol, symbol.rsplit(".", 1)[-1]):
                score += self.exact_bonus
            ranked.append(SearchHit(chunk=hit.chunk, score=score, source="rerank"))
        ranked.sort(key=lambda hit: -hit.score)
        return ranked[:top_k]


class CrossEncoderReranker:
    """Load the optional cross-encoder model only when reranking is requested."""

    def __init__(self, model: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        self.model = model
        self._encoder: TextCrossEncoder | None = None

    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> list[SearchHit]:
        if top_k <= 0 or not hits:
            return []
        if self._encoder is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._encoder = TextCrossEncoder(model_name=self.model)
        scores = self._encoder.rerank(query, [hit.chunk.text for hit in hits])
        ranked = [
            SearchHit(chunk=hit.chunk, score=float(score), source="rerank")
            for hit, score in zip(hits, scores, strict=True)
        ]
        ranked.sort(key=lambda hit: -hit.score)
        return ranked[:top_k]
