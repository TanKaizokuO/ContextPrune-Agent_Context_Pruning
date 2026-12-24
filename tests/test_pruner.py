from contextprune.pruner import prune
from contextprune.types import Chunk, SearchHit


def hit(path: str, start: int, end: int, text: str) -> SearchHit:
    return SearchHit(
        chunk=Chunk(
            path=path,
            language="python",
            kind="function",
            symbol="example",
            start_line=start,
            end_line=end,
            text=text,
        ),
        score=1.0,
        source="vector",
    )


def test_rank_order_budget_and_contained_spans() -> None:
    parent = hit("a.py", 1, 4, "abcdefgh")
    contained = hit("a.py", 2, 3, "bc")
    other_file = hit("b.py", 2, 3, "xyz")
    result = prune([parent, contained, other_file], 11, len)
    assert result.hits == [parent, other_file]
    assert result.tokens_used == 11
    assert result.dropped == 1


def test_skips_a_chunk_that_does_not_fit() -> None:
    first = hit("a.py", 1, 1, "1234")
    big = hit("b.py", 1, 1, "x" * 50)
    last = hit("c.py", 1, 1, "5678")
    result = prune([first, big, last], 10, len)
    assert result.hits == [first, last]
    assert result.tokens_used == 8
    assert result.dropped == 1


def test_trims_skipped_chunk_when_quarter_of_budget_remains() -> None:
    first = hit("a.py", 1, 1, "123456")
    second = hit("b.py", 1, 2, "abcdefgh\nijklmnop")
    third = hit("c.py", 1, 1, "z")
    result = prune([first, second, third], 12, len)
    assert [item.chunk.path for item in result.hits] == ["a.py", "b.py", "c.py"]
    assert result.hits[0] == first
    assert result.hits[2] == third
    trimmed = result.hits[1].chunk
    assert trimmed.text.endswith("\n...")
    assert second.chunk.text.startswith(trimmed.text.removesuffix("\n..."))
    assert trimmed.end_line == 1
    assert result.tokens_used == sum(len(item.chunk.text) for item in result.hits)
    assert result.tokens_used <= 12
    assert result.dropped == 0


def test_does_not_trim_when_less_than_quarter_remains() -> None:
    first = hit("a.py", 1, 1, "123456789")
    second = hit("b.py", 1, 1, "long text")
    result = prune([first, second], 10, len)
    assert result.hits == [first]
    assert result.tokens_used == 9
    assert result.dropped == 1


def test_empty_and_zero_budget() -> None:
    item = hit("a.py", 1, 1, "hello")
    assert prune([], 10, len).hits == []
    result = prune([item], 0, len)
    assert result.hits == []
    assert result.tokens_used == 0
    assert result.dropped == 1
