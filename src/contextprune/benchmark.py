"""Evaluate retrieval configurations against labelled repository queries."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .embeddings import get_embedder
from .indexer import index_repo
from .pruner import _default_counter, prune
from .retrieval import LexicalReranker, hybrid, naive_vector
from .store import Store
from .types import SearchHit


class QueryFileError(ValueError):
    """The query file is empty or contains an invalid record."""


@dataclass(frozen=True)
class ConfigResult:
    config: str
    n_queries: int
    hit_at_5: float
    mrr: float
    avg_tokens: float
    token_reduction_vs_naive: float


@dataclass(frozen=True)
class _Query:
    text: str
    expected: list[tuple[str, str | None]]


def _load_queries(path: Path) -> list[_Query]:
    queries: list[_Query] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if not isinstance(item, dict) or not isinstance(item.get("query"), str):
                raise QueryFileError("query must be a string")
            expected = item.get("expected")
            if not isinstance(expected, list) or not expected:
                raise QueryFileError("expected must be a non-empty list")
            labels: list[tuple[str, str | None]] = []
            for label in expected:
                if not isinstance(label, dict) or not isinstance(label.get("path"), str):
                    raise QueryFileError("each expected item must have a path")
                symbol = label.get("symbol")
                if symbol is not None and not isinstance(symbol, str):
                    raise QueryFileError("symbol must be a string or null")
                labels.append((label["path"], symbol))
            queries.append(_Query(item["query"], labels))
        except (ValueError, TypeError) as exc:
            raise QueryFileError(f"{path}:{line_number}: {exc}") from exc
    if not queries:
        raise QueryFileError(f"{path}: no queries")
    return queries


def _rank(hits: Sequence[SearchHit], expected: Sequence[tuple[str, str | None]]) -> int:
    for rank, hit in enumerate(hits, 1):
        if any(
            hit.chunk.path == path and (symbol is None or hit.chunk.symbol == symbol)
            for path, symbol in expected
        ):
            return rank
    return 0


def run_benchmark(
    repo: Path,
    queries_path: Path,
    *,
    configs: Sequence[str] = ("naive", "hybrid", "hybrid_rerank"),
    k: int = 5,
    budget: int = 2000,
    embedder: str = "hashing",
    threads: int | None = None,
) -> list[ConfigResult]:
    """Score the actual returned context, using naive top-k as the token baseline.

    Reduction is a fraction, not a percentage. A zero-token baseline has reduction zero.
    MRR considers all returned hits; hit@5 considers only the first five.
    """
    if k <= 0 or budget <= 0:
        raise ValueError("k and budget must be positive")
    if any(config not in {"naive", "hybrid", "hybrid_rerank"} for config in configs):
        raise ValueError("unknown benchmark configuration")
    queries = _load_queries(queries_path)
    counter = _default_counter()
    reranker = LexicalReranker()
    totals: dict[str, list[float]] = {
        config: [0.0, 0.0, 0.0] for config in set(configs) | {"naive"}
    }
    with Store(embedder=get_embedder(embedder, threads)) as store:
        index_repo(repo, store)
        for query in queries:
            for config, total in totals.items():
                if config == "naive":
                    hits = naive_vector(store, query.text, k)
                    tokens = sum(counter(hit.chunk.text) for hit in hits)
                else:
                    hits = hybrid(
                        store,
                        query.text,
                        k,
                        reranker=reranker if config == "hybrid_rerank" else None,
                    )
                    pruned = prune(hits, budget, count_tokens=counter)
                    hits, tokens = pruned.hits, pruned.tokens_used
                rank = _rank(hits, query.expected)
                total[0] += float(0 < rank <= 5)
                total[1] += 1 / rank if rank else 0
                total[2] += tokens
    baseline = totals["naive"][2]
    n = len(queries)
    return [
        ConfigResult(
            config=config,
            n_queries=n,
            hit_at_5=totals[config][0] / n,
            mrr=totals[config][1] / n,
            avg_tokens=totals[config][2] / n,
            token_reduction_vs_naive=(1 - totals[config][2] / baseline) if baseline else 0.0,
        )
        for config in configs
    ]


def render_markdown(results: Sequence[ConfigResult]) -> str:
    lines = [
        "| Configuration | Queries | Hit@5 | MRR | Avg tokens | Reduction vs naive |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines.extend(
        f"| {r.config} | {r.n_queries} | {r.hit_at_5:.3f} | {r.mrr:.3f} | "
        f"{r.avg_tokens:.1f} | {r.token_reduction_vs_naive:.1%} |"
        for r in results
    )
    return "\n".join(lines)
