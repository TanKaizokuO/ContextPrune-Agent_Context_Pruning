"""Check out the benchmark repositories at their pinned commits.

The checkouts are third-party source: they are data to index, never code to run.
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

BENCHMARKS = Path(__file__).resolve().parent
MANIFEST = BENCHMARKS / "repos.json"
# `.contextprune/` is ignored by both git and the indexer, so indexing this project
# never picks up the third-party checkouts.
DEFAULT_CACHE = BENCHMARKS.parent / ".contextprune" / "bench-repos"


def _git(directory: Path, *args: str) -> str:
    # No hooks, no line-ending rewrites (labels are line numbers), no LFS downloads.
    command = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false"]
    result = subprocess.run(
        [*command, "-C", str(directory), *args],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"},
    )
    return result.stdout.strip()


def fetch(url: str, commit: str, destination: Path) -> None:
    """Make `destination` a clean checkout of `commit`, fetching only if needed."""
    if not (destination / ".git").is_dir():
        destination.mkdir(parents=True, exist_ok=True)
        _git(destination, "init", "--quiet")
    elif _git(destination, "status", "--porcelain"):
        raise RuntimeError(f"{destination} has local changes; delete it and fetch again")
    try:
        _git(destination, "cat-file", "-e", f"{commit}^{{commit}}")
    except subprocess.CalledProcessError:
        _git(destination, "fetch", "--quiet", "--depth", "1", url, commit)
    _git(destination, "checkout", "--quiet", "--detach", commit)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args(argv)
    for repo in json.loads(MANIFEST.read_text(encoding="utf-8")):
        destination = args.cache_dir / repo["name"]
        try:
            fetch(repo["url"], repo["commit"], destination)
        except subprocess.CalledProcessError as exc:
            print(f"{repo['name']}: {exc.stderr.strip()}", file=sys.stderr)
            return 1
        except RuntimeError as exc:
            print(f"{repo['name']}: {exc}", file=sys.stderr)
            return 1
        print(f"{repo['name']} {repo['commit']} -> {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
