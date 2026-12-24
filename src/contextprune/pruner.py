"""Prune ranked retrieval results to a token budget."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

from .types import SearchHit, TokenCounter


@dataclass(frozen=True)
class PrunedResult:
    hits: list[SearchHit]
    tokens_used: int
    dropped: int


@lru_cache(maxsize=1)
def _default_counter() -> TokenCounter:
    try:
        import tiktoken

        encoding = tiktoken.get_encoding("cl100k_base")
    except (ImportError, OSError, ValueError):
        return lambda text: len(text) // 4
    return lambda text: len(encoding.encode(text, disallowed_special=()))


def _trim(text: str, budget: int, count_tokens: TokenCounter) -> tuple[str, int] | None:
    """Find a fitting prefix, including the cost of the ellipsis line."""
    low, high = 1, len(text)
    best: tuple[str, int] | None = None
    while low <= high:
        mid = (low + high) // 2
        prefix = text[:mid].rstrip()
        if not prefix:
            low = mid + 1
            continue
        candidate = prefix + "\n..."
        cost = count_tokens(candidate)
        if cost <= budget:
            best = candidate, cost
            low = mid + 1
        else:
            high = mid - 1
    return best


def prune(
    hits: Sequence[SearchHit], budget: int, count_tokens: TokenCounter | None = None
) -> PrunedResult:
    """Keep the hits that fit, in rank order, skipping any that do not.

    If at least a quarter of the budget is left, the best skipped hit is trimmed to fill it.
    """
    if budget <= 0 or not hits:
        return PrunedResult(hits=[], tokens_used=0, dropped=len(hits))
    counter = count_tokens if count_tokens is not None else _default_counter()
    kept: list[SearchHit] = []
    used = 0
    skipped: tuple[int, SearchHit] | None = None
    for hit in hits:
        chunk = hit.chunk
        if any(
            prior.chunk.path == chunk.path
            and prior.chunk.start_line <= chunk.start_line
            and prior.chunk.end_line >= chunk.end_line
            for prior in kept
        ):
            continue
        cost = counter(chunk.text)
        if cost <= budget - used:
            kept.append(hit)
            used += cost
        elif skipped is None:
            skipped = len(kept), hit
    remaining = budget - used
    if skipped is not None and remaining * 4 >= budget:
        position, hit = skipped
        chunk = hit.chunk
        trimmed = _trim(chunk.text, remaining, counter)
        if trimmed is not None:
            text, cost = trimmed
            # The ellipsis is a marker, not a line from the indexed file.
            prefix = text.removesuffix("\n...")
            end_line = min(chunk.end_line, chunk.start_line + prefix.count("\n"))
            kept.insert(position, replace(hit, chunk=replace(chunk, text=text, end_line=end_line)))
            used += cost
    return PrunedResult(hits=kept, tokens_used=used, dropped=len(hits) - len(kept))
