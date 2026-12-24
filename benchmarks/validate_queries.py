"""Check the labelled query sets against the pinned repository commits.

Run `benchmarks/fetch_repos.py` first. Files are read from git objects at the
pinned commit, so local edits in a checkout cannot make a label pass.
"""

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fetch_repos import DEFAULT_CACHE, MANIFEST

from contextprune.chunking import chunk_file
from contextprune.indexer import _IGNORED_DIRS, _MAX_BYTES

DIFFICULTIES = ("easy", "cross-file", "hard")
SPLITS = ("test", "dev")
PERMISSIVE_LICENSES = {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC"}
_RECORD_KEYS = {"id", "difficulty", "query", "expected", "rationale"}
_LABEL_KEYS = {"path", "symbol", "lines"}


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _schema_errors(record: object) -> list[str]:
    if not isinstance(record, dict) or set(record) != _RECORD_KEYS:
        return [f"record must be an object with exactly the keys {sorted(_RECORD_KEYS)}"]
    errors = [
        f"{key} must be a non-empty string"
        for key in ("id", "query", "rationale")
        if not _text(record[key])
    ]
    if record["difficulty"] not in DIFFICULTIES:
        errors.append(f"difficulty must be one of {DIFFICULTIES}")
    expected = record["expected"]
    if not isinstance(expected, list) or not expected:
        return [*errors, "expected must be a non-empty list"]
    for label in expected:
        if not isinstance(label, dict) or set(label) != _LABEL_KEYS:
            return [*errors, f"each label must have exactly the keys {sorted(_LABEL_KEYS)}"]
        lines = label["lines"]
        if not _text(label["path"]):
            return [*errors, "label path must be a non-empty string"]
        if label["symbol"] is not None and not _text(label["symbol"]):
            return [*errors, "label symbol must be a non-empty string or null"]
        if not (
            isinstance(lines, list)
            and len(lines) == 2
            and all(type(n) is int for n in lines)
            and 1 <= lines[0] <= lines[1]
        ):
            return [*errors, "label lines must be [start, end] with 1 <= start <= end"]
    # A symbol names one target; a path-only label is told apart by its range.
    keys = [(e["path"], e["symbol"], None if e["symbol"] else tuple(e["lines"])) for e in expected]
    if len(set(keys)) != len(keys):
        errors.append("duplicate label")
    if record["difficulty"] == "cross-file" and len({e["path"] for e in expected}) < 2:
        errors.append("a cross-file query needs labels in at least two files")
    return errors


def _git(checkout: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(checkout), *args], check=True, capture_output=True
    ).stdout


def _file_at(checkout: Path, commit: str, path: str) -> str:
    """Return the text of an indexable regular file at `commit`."""
    entry = _git(checkout, "--literal-pathspecs", "ls-tree", "--full-tree", commit, "--", path)
    if not entry.startswith((b"100644 ", b"100755 ")):
        raise ValueError(f"{path}: not a regular file at {commit[:12]}")
    if _IGNORED_DIRS.intersection(Path(path).parts[:-1]):
        raise ValueError(f"{path}: the indexer skips this directory")
    data = _git(checkout, "cat-file", "blob", f"{commit}:{path}")
    if len(data) > _MAX_BYTES or b"\0" in data:
        raise ValueError(f"{path}: the indexer skips large and binary files")
    return data.decode("utf-8")


def _label_error(label: dict[str, Any], text: str) -> str | None:
    path, symbol, (start, end) = label["path"], label["symbol"], label["lines"]
    if end > len(text.splitlines()):
        return f"{path}: lines {start}-{end} run past the end of the file"
    if symbol is None:
        return None
    chunks = chunk_file(path, text)
    own = [chunk for chunk in chunks if chunk.symbol == symbol]
    if not own:
        return f"{path}: the chunker emits no symbol {symbol!r}"
    if any(chunk.kind == "class" for chunk in own):
        # The methods of a long class are only in their own chunks, but still inside the class.
        own += [chunk for chunk in chunks if chunk.symbol.startswith(f"{symbol}.")]
    covered = {line for chunk in own for line in range(chunk.start_line, chunk.end_line + 1)}
    # The chunker drops lines between methods that hold only brackets or nothing.
    if any(
        number not in covered and any(char.isalnum() for char in line)
        for number, line in enumerate(text.splitlines()[start - 1 : end], start)
    ):
        return f"{path}: lines {start}-{end} are not inside symbol {symbol!r}"
    return None


def validate(
    manifest: Path = MANIFEST, cache: Path = DEFAULT_CACHE, *, schema_only: bool = False
) -> list[str]:
    """Return every problem found; an empty list means the query sets are valid.

    `schema_only` skips the checks that need the repositories checked out.
    """
    errors: list[str] = []
    names: set[str] = set()
    ids: set[str] = set()
    queries: set[str] = set()
    for repo in json.loads(manifest.read_text(encoding="utf-8")):
        name, commit = repo["name"], repo["commit"]
        if name in names:
            errors.append(f"{name}: duplicate repository name")
        names.add(name)
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            errors.append(f"{name}: commit must be a full 40-character hash")
        if repo["license"] not in PERMISSIVE_LICENSES:
            errors.append(f"{name}: license {repo['license']!r} is not in the permissive list")
        if repo["split"] not in SPLITS:
            errors.append(f"{name}: split must be one of {SPLITS}")
        checkout = cache / name
        if not schema_only:
            try:
                _git(checkout, "cat-file", "-e", f"{commit}^{{commit}}")
                _file_at(checkout, commit, repo["license_file"])
            except (OSError, ValueError, subprocess.CalledProcessError):
                errors.append(
                    f"{name}: pinned commit or license file missing; run benchmarks/fetch_repos.py"
                )
                continue
        query_file = manifest.parent / repo["queries"]
        for number, line in enumerate(query_file.read_text(encoding="utf-8").splitlines(), 1):
            where = f"{query_file.name}:{number}"
            try:
                record = json.loads(line)
            except ValueError as exc:
                errors.append(f"{where}: invalid JSON: {exc}")
                continue
            problems = _schema_errors(record)
            if problems:
                errors.extend(f"{where}: {problem}" for problem in problems)
                continue
            if record["id"] in ids:
                errors.append(f"{where}: duplicate id {record['id']!r}")
            ids.add(record["id"])
            normalised = " ".join(record["query"].casefold().split())
            if normalised in queries:
                errors.append(f"{where}: duplicate query")
            queries.add(normalised)
            if schema_only:
                continue
            for label in record["expected"]:
                try:
                    problem = _label_error(label, _file_at(checkout, commit, label["path"]))
                except (ValueError, subprocess.CalledProcessError) as exc:
                    problem = str(exc)
                if problem:
                    errors.append(f"{where}: {problem}")
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--schema-only", action="store_true", help="no checkouts needed")
    args = parser.parse_args(argv)
    errors = validate(cache=args.cache_dir, schema_only=args.schema_only)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        print(f"{len(errors)} problem(s)", file=sys.stderr)
        return 1
    print("query sets are valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
