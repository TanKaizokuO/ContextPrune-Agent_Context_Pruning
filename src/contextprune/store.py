"""SQLite-backed lexical and vector index."""

import math
import sqlite3
import struct
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Self

from .chunking import detect_language
from .embeddings import HashingEmbedder
from .text import query_terms, tokenize
from .types import Chunk, Embedder, SearchHit

# Bump when stored data changes meaning. 2: FTS holds tokenizer terms, and bge vectors are
# computed with a path/symbol header. 3: chunks include leading comments, name arrow functions,
# and leave methods out of long classes.
_SCHEMA_VERSION = 3
# BM25 column weights, in the order of the chunks_fts columns: text, symbol, path.
_FTS_WEIGHTS = "1.0, 4.0, 2.0"


class Store:
    def __init__(self, db_path: Path | str = ":memory:", embedder: Embedder | None = None):
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.row_factory = sqlite3.Row
        self.embedder = embedder if embedder is not None else HashingEmbedder()
        if self.db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name = 'chunks'").fetchone():
                self.db.close()
                raise ValueError(
                    f"index {db_path} was built by an incompatible ContextPrune version; "
                    "delete it and run 'contextprune index' again"
                )
            self.db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY, sha256 TEXT NOT NULL, language TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY, path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
                language TEXT NOT NULL, kind TEXT NOT NULL, symbol TEXT NOT NULL,
                start_line INTEGER NOT NULL, end_line INTEGER NOT NULL, text TEXT NOT NULL,
                vector BLOB NOT NULL
            );
            CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
            CREATE INDEX IF NOT EXISTS chunks_symbol ON chunks(symbol);
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                text, symbol, path, tokenize = "unicode61 tokenchars '_'"
            );
            CREATE TABLE IF NOT EXISTS imports (
                path TEXT NOT NULL REFERENCES files(path) ON DELETE CASCADE,
                spec TEXT NOT NULL, resolved_path TEXT
            );
            CREATE INDEX IF NOT EXISTS imports_path ON imports(path);
            CREATE INDEX IF NOT EXISTS imports_resolved ON imports(resolved_path);
        """)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self.db.close()

    def file_hashes(self) -> dict[str, str]:
        return {row[0]: row[1] for row in self.db.execute("SELECT path, sha256 FROM files")}

    def _delete(self, path: str) -> None:
        self.db.execute(
            "DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE path = ?)",
            (path,),
        )
        self.db.execute("DELETE FROM files WHERE path = ?", (path,))

    def replace_file(
        self,
        path: str,
        sha256: str,
        chunks: Sequence[Chunk],
        imports: Sequence[tuple[str, str | None]] = (),
    ) -> None:
        vectors = self.embedder.embed_documents(chunks) if chunks else []
        if len(vectors) != len(chunks):
            raise ValueError("embedder returned an unexpected number of vectors")
        if any(len(vector) != self.embedder.dim for vector in vectors):
            raise ValueError("embedder returned an unexpected vector dimension")
        if any(chunk.path != path for chunk in chunks):
            raise ValueError("chunk path does not match file path")
        with self.db:
            self._delete(path)
            language = detect_language(path) or "text"
            self.db.execute("INSERT INTO files VALUES (?, ?, ?)", (path, sha256, language))
            for chunk, vector in zip(chunks, vectors, strict=True):
                blob = struct.pack(f"<{len(vector)}f", *vector)
                cursor = self.db.execute(
                    "INSERT INTO chunks(path, language, kind, symbol, start_line, end_line, "
                    "text, vector) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        path,
                        chunk.language,
                        chunk.kind,
                        chunk.symbol,
                        chunk.start_line,
                        chunk.end_line,
                        chunk.text,
                        blob,
                    ),
                )
                self.db.execute(
                    "INSERT INTO chunks_fts(rowid, text, symbol, path) VALUES (?, ?, ?, ?)",
                    (
                        cursor.lastrowid,
                        " ".join(tokenize(chunk.text)),
                        " ".join(tokenize(chunk.symbol)),
                        " ".join(tokenize(path)),
                    ),
                )
            self.db.executemany(
                "INSERT INTO imports(path, spec, resolved_path) VALUES (?, ?, ?)",
                ((path, spec, resolved) for spec, resolved in imports),
            )

    def remove_file(self, path: str) -> None:
        with self.db:
            self._delete(path)

    @staticmethod
    def _chunk(row: sqlite3.Row) -> Chunk:
        return Chunk(
            path=row["path"],
            language=row["language"],
            kind=row["kind"],
            symbol=row["symbol"],
            start_line=row["start_line"],
            end_line=row["end_line"],
            text=row["text"],
        )

    def bm25(self, query: str, k: int) -> list[SearchHit]:
        terms = query_terms(query)
        if not terms or k <= 0:
            return []
        # Terms are word characters only, so quoting them cannot produce FTS5 syntax.
        expression = " OR ".join(f'"{term}"' for term in terms)
        rows = self.db.execute(
            f"SELECT c.*, bm25(chunks_fts, {_FTS_WEIGHTS}) AS rank FROM chunks_fts "
            "JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? "
            "ORDER BY rank, c.id LIMIT ?",
            (expression, k),
        )
        return [SearchHit(self._chunk(row), -float(row["rank"]), "bm25") for row in rows]

    def vector_search(self, query: str, k: int) -> list[SearchHit]:
        if k <= 0:
            return []
        query_vector = self.embedder.embed_query(query)
        query_norm = math.sqrt(sum(x * x for x in query_vector))
        hits = []
        for row in self.db.execute("SELECT * FROM chunks ORDER BY id"):
            blob = row["vector"]
            vector = struct.unpack(f"<{len(blob) // 4}f", blob)
            if len(vector) != len(query_vector):
                raise ValueError("stored vector dimension does not match embedder")
            norm = math.sqrt(sum(x * x for x in vector)) * query_norm
            dot = sum(a * b for a, b in zip(query_vector, vector, strict=True))
            score = dot / norm if norm else 0.0
            hits.append(SearchHit(self._chunk(row), score, "vector"))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:k]

    def by_symbol(self, name: str) -> list[Chunk]:
        if not name:
            return []
        rows = self.db.execute(
            "SELECT * FROM chunks WHERE symbol = ? OR substr(symbol, -length(?)-1) = '.' || ? "
            "ORDER BY path, start_line",
            (name, name, name),
        )
        return [self._chunk(row) for row in rows]

    def imports_of(self, path: str) -> list[str]:
        return [
            row[0]
            for row in self.db.execute(
                "SELECT DISTINCT resolved_path FROM imports WHERE path = ? AND resolved_path IS NOT NULL "
                "ORDER BY resolved_path",
                (path,),
            )
        ]

    def importers_of(self, path: str) -> list[str]:
        return [
            row[0]
            for row in self.db.execute(
                "SELECT DISTINCT path FROM imports WHERE resolved_path = ? ORDER BY path",
                (path,),
            )
        ]

    def stats(self) -> dict[str, int]:
        files = self.db.execute("SELECT count(*) FROM files").fetchone()[0]
        chunks = self.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        return {"files": files, "chunks": chunks}

    def refresh_imports(self, known_paths: set[str]) -> None:
        from .chunking.imports import resolve_import

        rows = self.db.execute("SELECT rowid, path, spec FROM imports").fetchall()
        with self.db:
            self.db.executemany(
                "UPDATE imports SET resolved_path = ? WHERE rowid = ?",
                (
                    (resolve_import(row["path"], row["spec"], known_paths), row["rowid"])
                    for row in rows
                ),
            )
