"""Shared data structures and interfaces for code retrieval."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Chunk:
    path: str
    language: str
    kind: str
    symbol: str
    start_line: int
    end_line: int
    text: str


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float
    source: str


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, chunks: Sequence[Chunk]) -> list[list[float]]:
        """Return one L2-normalized vector for each chunk."""
        ...

    def embed_query(self, query: str) -> list[float]:
        """Return the L2-normalized vector for a search query."""
        ...


class Reranker(Protocol):
    def rerank(self, query: str, hits: Sequence[SearchHit], top_k: int) -> list[SearchHit]:
        """Return reranked hits for the query."""
        ...


TokenCounter = Callable[[str], int]
