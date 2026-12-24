"""The benchmark query sets and the scripts that fetch and validate them."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fetch_repos import DEFAULT_CACHE, MANIFEST, fetch
from validate_queries import validate

from contextprune.benchmark import _load_queries

SOURCE = "def alpha():\n    return 1\n\n\nclass Beta:\n    def gamma(self):\n        return 2\n"
# 153 lines: too long for the class chunk to hold its methods.
LONG_CLASS = "class Big:\n    size = 1\n\n" + "".join(
    f"    def m{i}(self):\n        return {i}\n\n" for i in range(50)
)


def _git(directory: Path, *args: str) -> str:
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    return subprocess.run(
        ["git", *identity, "-c", "commit.gpgsign=false", "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def upstream(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "upstream"
    (repo / "build").mkdir(parents=True)
    (repo / "a.py").write_text(SOURCE, encoding="utf-8")
    (repo / "b.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "big.py").write_text(LONG_CLASS + "\ny = 1\n", encoding="utf-8")
    (repo / "build" / "c.py").write_text("y = 1\n", encoding="utf-8")
    (repo / "LICENSE").write_text("MIT\n", encoding="utf-8")
    _git(repo, "init", "--quiet")
    _git(repo, "add", "-f", ".")
    _git(repo, "commit", "--quiet", "-m", "fixture")
    return repo, _git(repo, "rev-parse", "HEAD")


def _label(path: str = "a.py", symbol: str | None = "alpha", start: int = 1, end: int = 2) -> Any:
    return {"path": path, "symbol": symbol, "lines": [start, end]}


def _record(**changes: Any) -> dict[str, Any]:
    record = {
        "id": "repo-01",
        "difficulty": "easy",
        "query": "find alpha",
        "expected": [_label()],
        "rationale": "the only definition",
    }
    return {**record, **changes}


def _check(tmp_path: Path, upstream: tuple[Path, str], *records: Any, **repo: Any) -> list[str]:
    source, commit = upstream
    entry = {
        "name": "repo",
        "url": str(source),
        "commit": commit,
        "license": "MIT",
        "license_file": "LICENSE",
        "queries": "repo.jsonl",
        "split": "dev",
        **repo,
    }
    manifest = tmp_path / "repos.json"
    manifest.write_text(json.dumps([entry]), encoding="utf-8")
    (tmp_path / "repo.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
    )
    cache = tmp_path / "cache"
    fetch(str(source), commit, cache / "repo")
    return validate(manifest, cache)


def test_valid_labels_pass(tmp_path: Path, upstream: tuple[Path, str]) -> None:
    cross_file = _record(
        id="repo-02",
        difficulty="cross-file",
        query="find the method and x",
        expected=[_label(symbol="Beta.gamma", start=6, end=7), _label("b.py", None, 1, 1)],
    )
    assert _check(tmp_path, upstream, _record(), cross_file) == []


def test_label_may_span_a_class_split_into_methods(
    tmp_path: Path, upstream: tuple[Path, str]
) -> None:
    inside = _record(expected=[_label("big.py", "Big", 1, 152)])
    assert _check(tmp_path, upstream, inside) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"expected": [_label("missing.py")]}, "not a regular file"),
        ({"expected": [_label("build/c.py", None, 1, 1)]}, "indexer skips this directory"),
        ({"expected": [_label(symbol="missing")]}, "no symbol 'missing'"),
        ({"expected": [_label(end=99)]}, "past the end"),
        ({"expected": [_label(start=6, end=7)]}, "not inside symbol"),
        ({"expected": [_label("big.py", "Big", 1, 155)]}, "not inside symbol"),
        ({"expected": [_label(start=2, end=1)]}, "start <= end"),
        ({"expected": [_label(), _label()]}, "duplicate label"),
        ({"expected": []}, "non-empty list"),
        ({"difficulty": "trivial"}, "difficulty must be"),
        ({"difficulty": "cross-file"}, "at least two files"),
        ({"extra": 1}, "exactly the keys"),
    ],
)
def test_bad_records_are_reported(
    tmp_path: Path, upstream: tuple[Path, str], changes: dict[str, Any], message: str
) -> None:
    errors = _check(tmp_path, upstream, _record(**changes))
    assert len(errors) == 1 and message in errors[0], errors


def test_duplicate_ids_and_queries_are_reported(tmp_path: Path, upstream: tuple[Path, str]) -> None:
    errors = _check(tmp_path, upstream, _record(), _record(query="Find  ALPHA"))
    assert [error.split(": ", 1)[1] for error in errors] == [
        "duplicate id 'repo-01'",
        "duplicate query",
    ]


def test_manifest_is_checked(tmp_path: Path, upstream: tuple[Path, str]) -> None:
    errors = _check(
        tmp_path, upstream, _record(), license="GPL-3.0-only", license_file="NONE", split="train"
    )
    assert "not in the permissive list" in errors[0]
    assert "split must be one of" in errors[1]
    assert "license file missing" in errors[2]


def test_labels_are_read_from_the_commit_not_the_worktree(
    tmp_path: Path, upstream: tuple[Path, str]
) -> None:
    assert _check(tmp_path, upstream, _record()) == []
    (tmp_path / "cache" / "repo" / "a.py").write_text("", encoding="utf-8")
    assert validate(tmp_path / "repos.json", tmp_path / "cache") == []


def test_fetch_is_repeatable_and_refuses_local_changes(
    tmp_path: Path, upstream: tuple[Path, str]
) -> None:
    source, commit = upstream
    checkout = tmp_path / "checkout"
    fetch(str(source), commit, checkout)
    fetch(str(source), commit, checkout)
    assert _git(checkout, "rev-parse", "HEAD") == commit
    (checkout / "a.py").write_text("changed\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="local changes"):
        fetch(str(source), commit, checkout)


def test_committed_query_sets_are_well_formed() -> None:
    assert validate(schema_only=True) == []
    repos = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert len(repos) >= 3
    for repo in repos:
        queries = _load_queries(MANIFEST.parent / repo["queries"])
        assert 15 <= len(queries) <= 20, repo["name"]


def test_no_repository_is_in_both_splits() -> None:
    repos = json.loads(MANIFEST.read_text(encoding="utf-8"))
    # Compared by URL, so the same source under a second name is still caught.
    urls = {
        split: {
            repo["url"].casefold().removesuffix(".git") for repo in repos if repo["split"] == split
        }
        for split in ("test", "dev")
    }
    assert urls["test"] and urls["dev"]
    assert not urls["test"] & urls["dev"]


def test_committed_labels_exist_at_the_pinned_commits() -> None:
    repos = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if not all((DEFAULT_CACHE / repo["name"] / ".git").is_dir() for repo in repos):
        pytest.skip("run benchmarks/fetch_repos.py to check the labels against the repositories")
    assert validate() == []
