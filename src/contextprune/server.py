"""MCP tools for searching an indexed repository."""

from fastmcp import FastMCP
from typing_extensions import TypedDict

from .pruner import prune
from .retrieval import LexicalReranker, hybrid
from .store import Store
from .types import Chunk, Reranker, SearchHit


class CodeResult(TypedDict):
    path: str
    symbol: str
    kind: str
    start_line: int
    end_line: int
    score: float
    text: str


class RelatedResult(TypedDict):
    path: str
    reason: str
    score: float


def _code_result(chunk: Chunk, score: float) -> CodeResult:
    return {
        "path": chunk.path,
        "symbol": chunk.symbol,
        "kind": chunk.kind,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "score": score,
        "text": chunk.text,
    }


def create_server(store: Store, *, reranker: Reranker | None = None) -> FastMCP:
    """Create an MCP server backed by an already-open index."""
    server = FastMCP("ContextPrune")
    ranker = reranker if reranker is not None else LexicalReranker()

    @server.tool()
    async def search_code(query: str, budget: int = 2000, k: int = 10) -> list[CodeResult]:
        """Find relevant code within a token budget."""
        if budget <= 0 or k <= 0:
            return []
        hits = hybrid(store, query, k, reranker=ranker)
        return [_code_result(hit.chunk, hit.score) for hit in prune(hits, budget).hits]

    @server.tool()
    async def get_symbol(name: str) -> list[CodeResult]:
        """Find a symbol by its qualified name or its suffix."""
        return [_code_result(chunk, 1.0) for chunk in store.by_symbol(name)]

    @server.tool()
    async def related_files(path: str) -> list[RelatedResult]:
        """Find imports, importers and files with similar indexed code."""
        results: list[RelatedResult] = []
        results.extend(
            {"path": related, "reason": "imports", "score": 1.0}
            for related in store.imports_of(path)
            if related != path
        )
        results.extend(
            {"path": related, "reason": "imported_by", "score": 1.0}
            for related in store.importers_of(path)
            if related != path
        )
        rows = store.db.execute(
            "SELECT text FROM chunks WHERE path = ? ORDER BY start_line LIMIT 5", (path,)
        )
        query = "\n".join(row[0] for row in rows)[:1000]
        if query:
            seen: set[str] = {path}
            hits: list[SearchHit] = hybrid(store, query, 20, reranker=LexicalReranker())
            for hit in hits:
                related = hit.chunk.path
                if related not in seen:
                    seen.add(related)
                    results.append({"path": related, "reason": "co_retrieved", "score": hit.score})
        return results

    return server
