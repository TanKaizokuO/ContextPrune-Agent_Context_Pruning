import sqlite3
from collections.abc import Sequence
from pathlib import Path

import pytest

from contextprune.embeddings import HashingEmbedder
from contextprune.store import Store
from contextprune.types import Chunk


def chunk(path: str, symbol: str, text: str) -> Chunk:
    return Chunk(path, "python", "function", symbol, 1, 1, text)


def test_search_symbols_imports_and_removal() -> None:
    with Store(embedder=HashingEmbedder()) as store:
        store.replace_file(
            "a.py", "a", [chunk("a.py", "Thing.render", "render render widget")], [("b", "b.py")]
        )
        store.replace_file("b.py", "b", [chunk("b.py", "other", "render unrelated")])
        assert store.bm25("render", 2)[0].chunk.path == "a.py"
        assert store.bm25("render(foo)::", 2)
        assert store.bm25("::()", 2) == []
        assert store.vector_search("widget render render", 1)[0].chunk.path == "a.py"
        assert store.by_symbol("render")[0].symbol == "Thing.render"
        assert store.by_symbol("Thing.render")[0].path == "a.py"
        assert store.imports_of("a.py") == ["b.py"]
        assert store.importers_of("b.py") == ["a.py"]
        assert store.stats() == {"files": 2, "chunks": 2}
        store.remove_file("a.py")
        assert store.bm25("widget", 2) == []
        assert store.importers_of("b.py") == []
        assert store.file_hashes() == {"b.py": "b"}


@pytest.mark.parametrize(
    "query", ["how is the header MAC verified?", "header_mac", "verifying headers"]
)
def test_query_words_find_camel_case_symbol(query: str) -> None:
    with Store(embedder=HashingEmbedder()) as store:
        store.replace_file("a.py", "a", [chunk("a.py", "verifyHeaderMAC", "return ok")])
        store.replace_file("b.py", "b", [chunk("b.py", "other", "how is the weather")])
        assert [hit.chunk.path for hit in store.bm25(query, 5)] == ["a.py"]


@pytest.mark.parametrize(
    "query",
    ['"', 'say "needle', "needle*", "NEAR(needle, 2)", "-needle", "text:needle AND", "^ ( ) +"],
)
def test_fts_syntax_characters_in_a_query_do_not_fail(query: str) -> None:
    with Store(embedder=HashingEmbedder()) as store:
        store.replace_file("a.py", "a", [chunk("a.py", "needle", "needle")])
        hits = store.bm25(query, 5)
        assert bool(hits) == ("needle" in query)


def test_stopword_only_query_still_searches() -> None:
    with Store(embedder=HashingEmbedder()) as store:
        store.replace_file("a.py", "a", [chunk("a.py", "f", "for this")])
        assert store.bm25("for the", 5)[0].chunk.path == "a.py"


@pytest.mark.parametrize("version", [0, 2])
def test_index_with_old_schema_is_refused(tmp_path: Path, version: int) -> None:
    path = tmp_path / "index.sqlite3"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE chunks (id INTEGER PRIMARY KEY, text TEXT)")
    old.execute(f"PRAGMA user_version = {version}")
    old.commit()
    old.close()
    with pytest.raises(ValueError, match="run 'contextprune index' again"):
        Store(path, HashingEmbedder())


def test_current_index_reopens_with_its_content(tmp_path: Path) -> None:
    path = tmp_path / "index.sqlite3"
    with Store(path, HashingEmbedder()) as store:
        store.replace_file("a.py", "a", [chunk("a.py", "needle", "needle")])
    with Store(path, HashingEmbedder()) as store:
        assert store.bm25("needle", 1)[0].chunk.path == "a.py"


def test_replace_file_rolls_back_all_index_changes_on_error() -> None:
    class FailingEmbedder(HashingEmbedder):
        fail = False

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            vectors = super().embed(texts)
            if self.fail:
                vectors[-1][0] = 1e100
            return vectors

    embedder = FailingEmbedder()
    with Store(embedder=embedder) as store:
        original = chunk("a.py", "old", "old content")
        store.replace_file("a.py", "oldhash", [original], [("old", "b.py")])
        embedder.fail = True
        with pytest.raises(OverflowError):
            store.replace_file(
                "a.py",
                "newhash",
                [
                    chunk("a.py", "first", "first content"),
                    chunk("a.py", "new", "new content"),
                ],
            )
        assert store.file_hashes() == {"a.py": "oldhash"}
        assert store.by_symbol("old") == [original]
        assert store.bm25("old", 1)[0].chunk == original
        assert store.by_symbol("first") == []
        assert store.imports_of("a.py") == ["b.py"]
