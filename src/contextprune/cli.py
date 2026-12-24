"""Command-line interface for indexing, serving, and benchmarking repositories."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def _db_path(args: argparse.Namespace) -> Path:
    return args.db or args.repo / ".contextprune" / "index.sqlite3"


def _index(args: argparse.Namespace) -> int:
    from .embeddings import get_embedder
    from .indexer import index_repo
    from .store import Store

    db = _db_path(args)
    db.parent.mkdir(parents=True, exist_ok=True)
    store = Store(db, get_embedder(args.embedder, args.threads))
    try:
        report = index_repo(args.repo, store)
    finally:
        store.close()
    print(
        f"Indexed {report.files_indexed} files; unchanged {report.files_unchanged}; "
        f"removed {report.files_removed}; {report.chunks} chunks, {report.loc} LOC "
        f"in {report.seconds:.2f}s"
    )
    return 0


def _serve(args: argparse.Namespace) -> int:
    db = _db_path(args)
    if not db.is_file():
        print(f"Index not found at {db}; run 'contextprune index' first.", file=sys.stderr)
        return 1

    from .embeddings import get_embedder
    from .server import create_server
    from .store import Store

    store = Store(db, get_embedder(args.embedder, args.threads))
    try:
        server = create_server(store)
        if args.transport == "stdio":
            server.run(transport="stdio")
        else:
            server.run(transport="http", host=args.host, port=args.port)
    finally:
        store.close()
    return 0


def _bench(args: argparse.Namespace) -> int:
    from .benchmark import render_markdown, run_benchmark

    results = run_benchmark(
        args.repo,
        args.queries,
        configs=args.configs,
        k=args.k,
        budget=args.budget,
        embedder=args.embedder,
        threads=args.threads,
    )
    print(render_markdown(results))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local hybrid code search for MCP clients")
    subcommands = parser.add_subparsers(dest="command", required=True)

    index = subcommands.add_parser("index", help="Index a repository")
    index.add_argument("repo", type=Path)
    index.add_argument(
        "--db", type=Path, help="Index path (default: REPO/.contextprune/index.sqlite3)"
    )
    index.add_argument("--embedder", choices=("hashing", "fastembed"), default="hashing")
    index.add_argument(
        "--threads", type=_positive_int, help="Limit FastEmbed CPU threads (default: all cores)"
    )
    index.set_defaults(handler=_index)

    serve = subcommands.add_parser("serve", help="Serve an existing index")
    serve.add_argument("repo", type=Path)
    serve.add_argument(
        "--db", type=Path, help="Index path (default: REPO/.contextprune/index.sqlite3)"
    )
    serve.add_argument("--embedder", choices=("hashing", "fastembed"), default="hashing")
    serve.add_argument("--transport", choices=("stdio", "http"), default="stdio")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument(
        "--threads", type=_positive_int, help="Limit FastEmbed CPU threads (default: all cores)"
    )
    serve.set_defaults(handler=_serve)

    bench = subcommands.add_parser("bench", help="Benchmark retrieval configurations")
    bench.add_argument("repo", type=Path)
    bench.add_argument("queries", type=Path, help="JSONL file of labelled queries")
    bench.add_argument(
        "--configs",
        nargs="+",
        choices=("naive", "hybrid", "hybrid_rerank"),
        default=("naive", "hybrid", "hybrid_rerank"),
    )
    bench.add_argument("--k", type=int, default=5)
    bench.add_argument("--budget", type=int, default=2000)
    bench.add_argument("--embedder", choices=("hashing", "fastembed"), default="hashing")
    bench.add_argument(
        "--threads", type=_positive_int, help="Limit FastEmbed CPU threads (default: all cores)"
    )
    bench.set_defaults(handler=_bench)

    args = parser.parse_args(argv)
    return int(args.handler(args))
