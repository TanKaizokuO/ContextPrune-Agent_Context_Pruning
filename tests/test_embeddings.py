import math

import pytest

from contextprune.embeddings import FastEmbedEmbedder, HashingEmbedder, get_embedder


def test_hashing_is_deterministic_normalized_and_offline() -> None:
    embedder = HashingEmbedder(dim=64)
    vectors = embedder.embed(["alpha beta alpha", "", "ALPHA beta alpha"])
    assert vectors == embedder.embed(["alpha beta alpha", "", "ALPHA beta alpha"])
    assert vectors[0] == vectors[2]
    assert math.sqrt(sum(value * value for value in vectors[0])) == pytest.approx(1.0)
    assert vectors[1] == [0.0] * 64


def test_embedder_selection() -> None:
    assert isinstance(get_embedder("hashing"), HashingEmbedder)
    assert isinstance(get_embedder("fastembed"), FastEmbedEmbedder)
    with pytest.raises(ValueError):
        get_embedder("unknown")
    with pytest.raises(ValueError):
        HashingEmbedder(0)


def test_threads_reach_the_fastembed_model(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    class FakeModel:
        def __init__(self, **kwargs: object) -> None:
            calls.append(kwargs)

        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("fastembed.TextEmbedding", FakeModel)
    get_embedder("fastembed", threads=3).embed(["text"])
    get_embedder("fastembed").embed(["text"])
    assert [call["threads"] for call in calls] == [3, None]
    with pytest.raises(ValueError):
        get_embedder("fastembed", threads=0)
