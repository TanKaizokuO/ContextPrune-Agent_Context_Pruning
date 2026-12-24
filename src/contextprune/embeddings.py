"""Embedding backends, including an offline deterministic backend for testing."""

import hashlib
import math
import os
import re
from collections.abc import Sequence
from typing import Any

from .types import Chunk, Embedder

_BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class HashingEmbedder:
    name = "hashing"

    def __init__(self, dim: int = 256) -> None:
        if dim <= 0:
            raise ValueError("embedding dimension must be positive")
        self.dim = dim

    def embed_documents(self, chunks: Sequence[Chunk]) -> list[list[float]]:
        return self.embed([chunk.text for chunk in chunks])

    def embed_query(self, query: str) -> list[float]:
        return self.embed([query])[0]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dim
            for token in re.findall(r"\w+", text.casefold()):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:8], "big") % self.dim
                vector[index] += 1.0 if digest[8] & 1 else -1.0
            norm = math.sqrt(sum(value * value for value in vector))
            if norm:
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors


class FastEmbedEmbedder:
    def __init__(self, model: str = "BAAI/bge-small-en-v1.5", threads: int | None = None) -> None:
        if threads is not None and threads <= 0:
            raise ValueError("threads must be positive")
        self.name = model
        # Only the English bge models document this instruction.
        self._bge = re.search(r"bge-(small|base|large)-en", model.casefold()) is not None
        self.threads = threads
        self._model: Any = None
        self._dim: int | None = None

    def _load(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding

            # FastEmbed passes `threads` only to ONNX Runtime; its tokenizer has its own pool,
            # sized by the CPUs available. Threads inherit the affinity set here, so this caps
            # both. Only Linux supports it.
            if self.threads is not None and hasattr(os, "sched_setaffinity"):
                cpus = sorted(os.sched_getaffinity(0))
                os.sched_setaffinity(0, cpus[: self.threads])
            self._model = TextEmbedding(model_name=self.name, threads=self.threads)
        return self._model

    @property
    def dim(self) -> int:
        if self._dim is None:
            self.embed(["dimension"])
        assert self._dim is not None
        return self._dim

    @dim.setter
    def dim(self, value: int) -> None:
        self._dim = value

    def embed_documents(self, chunks: Sequence[Chunk]) -> list[list[float]]:
        if not self._bge:
            return self.embed([chunk.text for chunk in chunks])
        # The header tells apart similar bodies and names the later parts of a split definition.
        return self.embed(
            [f"{f'{chunk.path} {chunk.symbol}'.rstrip()}\n{chunk.text}" for chunk in chunks]
        )

    def embed_query(self, query: str) -> list[float]:
        return self.embed([_BGE_QUERY_INSTRUCTION + query if self._bge else query])[0]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        result = []
        for vector in self._load().embed(list(texts)):
            values = [float(value) for value in vector]
            self._dim = len(values)
            norm = math.sqrt(sum(value * value for value in values))
            result.append([value / norm for value in values] if norm else values)
        return result


def get_embedder(name: str, threads: int | None = None) -> Embedder:
    """Build an embedder; `threads` caps FastEmbed's CPU use and hashing ignores it."""
    if name == "hashing":
        return HashingEmbedder()
    if name == "fastembed":
        return FastEmbedEmbedder(threads=threads)
    raise ValueError(f"unknown embedder: {name}")
