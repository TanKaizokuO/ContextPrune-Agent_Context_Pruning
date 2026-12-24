import math
import os

import pytest

from contextprune.embeddings import FastEmbedEmbedder, HashingEmbedder, get_embedder
from contextprune.types import Chunk


def test_hashing_is_deterministic_normalized_and_offline() -> None:
    embedder = HashingEmbedder(dim=64)
    vectors = embedder.embed(["alpha beta alpha", "", "ALPHA beta alpha"])
    assert vectors == embedder.embed(["alpha beta alpha", "", "ALPHA beta alpha"])
    assert vectors[0] == vectors[2]
    assert math.sqrt(sum(value * value for value in vectors[0])) == pytest.approx(1.0)
    assert vectors[1] == [0.0] * 64


def test_bge_query_and_document_inputs_differ(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    class FakeModel:
        def __init__(self, **kwargs: object) -> None:
            pass

        def embed(self, texts: list[str]) -> list[list[float]]:
            seen.extend(texts)
            return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("fastembed.TextEmbedding", FakeModel)
    embedder = FastEmbedEmbedder()
    embedder.embed_query("read header")
    embedder.embed_documents([Chunk("a.py", "python", "function", "load", 1, 1, "read header")])
    assert seen == [
        "Represent this sentence for searching relevant passages: read header",
        "a.py load\nread header",
    ]


def test_hashing_query_and_document_inputs_match() -> None:
    embedder = HashingEmbedder()
    document = Chunk("a.py", "python", "function", "load", 1, 1, "read header")
    assert embedder.embed_query("read header") == embedder.embed_documents([document])[0]


def test_embedder_selection() -> None:
    assert isinstance(get_embedder("hashing"), HashingEmbedder)
    assert isinstance(get_embedder("fastembed"), FastEmbedEmbedder)
    with pytest.raises(ValueError):
        get_embedder("unknown")
    with pytest.raises(ValueError):
        HashingEmbedder(0)


def test_threads_cap_the_model_and_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    pinned: list[list[int]] = []
    monkeypatch.setattr(os, "sched_getaffinity", lambda pid: {7, 4, 6, 5}, raising=False)
    monkeypatch.setattr(
        os, "sched_setaffinity", lambda pid, cpus: pinned.append(list(cpus)), raising=False
    )

    class FakeModel:
        def __init__(self, **kwargs: object) -> None:
            calls.append(kwargs)

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("fastembed.TextEmbedding", FakeModel)
    get_embedder("fastembed", threads=3).embed(["text"])
    get_embedder("fastembed").embed(["text"])
    assert [call["threads"] for call in calls] == [3, None]
    assert pinned == [[4, 5, 6]]
    with pytest.raises(ValueError):
        get_embedder("fastembed", threads=0)
