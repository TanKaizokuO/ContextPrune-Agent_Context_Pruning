# ContextPrune

ContextPrune finds and prunes repository context for coding agents: it indexes code locally, retrieves relevant chunks, and fits search results into a token budget. It exposes these operations to MCP clients.

## Install

Python 3.11 or later is required. **The first PyPI release is not out yet**, so the two commands below do not work until it is. The distribution is named `contextprune-mcp`:

```sh
uvx contextprune-mcp --help      # run without installing
pip install contextprune-mcp     # or install it
```

Installing provides the `contextprune-mcp` command and its shorter alias `contextprune`; both take the same arguments. After the release, an MCP client can run the server with `"command": "uvx"` and `"args": ["contextprune-mcp", "serve", "/absolute/path/to/repo"]` (index the repository first).

The [`contextprune`](https://pypi.org/project/contextprune/) package on PyPI is a different, unrelated project. It installs into the same `contextprune` import folder, so do not install both in one environment.

For a checkout today, install [uv](https://docs.astral.sh/uv/) and run:

```sh
uv sync --locked
uv run contextprune --help
```

## Quickstart

From this checkout, index the repository you want to search:

```sh
uv run contextprune index /absolute/path/to/repo
uv run contextprune serve /absolute/path/to/repo
```

The second command starts an MCP server over stdio. Configure an MCP client with an absolute checkout path and repository path; for example, a client that accepts an `mcpServers` JSON configuration can use:

```json
{
  "mcpServers": {
    "contextprune": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/contextprune", "contextprune", "serve", "/absolute/path/to/repo"]
    }
  }
}
```

Ask the client to call `search_code` with, for example, `{"query": "how is the cache evicted?", "budget": 2000, "k": 10}`. The server searches, reranks and prunes the returned code to that budget. Use `get_symbol` for a known symbol or `related_files` for a repository-relative path. There is no standalone query or prune CLI command.

The default embedder is deterministic `hashing`; use `--embedder fastembed` on **both** index and serve to use the local FastEmbed model instead. The first FastEmbed use may download model files. The default index is `REPO/.contextprune/index.sqlite3`.

## CLI reference

All commands accept `-h`/`--help`.

| Command | Arguments and options |
| --- | --- |
| `contextprune index REPO` | `--db PATH` selects the index; `--embedder hashing\|fastembed` selects embeddings (default `hashing`). |
| `contextprune serve REPO` | `--db PATH`, `--embedder hashing\|fastembed`, `--transport stdio\|http` (default `stdio`), `--host` (default `127.0.0.1`), `--port` (default `8000`). Requires an existing index. |
| `contextprune bench REPO QUERIES` | `--configs` followed by one or more of `naive`, `hybrid`, `hybrid_rerank` (default all three); `--k` (default `5`); `--budget` (default `2000`); `--embedder hashing\|fastembed` (default `hashing`). |

All three also accept `--threads N`, which caps the CPU threads used by the `fastembed` embedder. On Linux it also pins the process to N CPUs.

For local checkout commands, prefix these with `uv run`. Benchmark input and methodology are described in [benchmarks/README.md](https://github.com/TanKaizokuO/ContextPrune-Agent_Context_Pruning/blob/main/benchmarks/README.md).

## MCP tools

Paths are repository-relative. `search_code` and `get_symbol` return arrays of objects with `path`, `symbol`, `kind`, `start_line`, `end_line`, `score`, and `text`. Line numbers are one-based; `symbol` can be an empty string.

| Tool | Input | Output and behavior |
| --- | --- | --- |
| `search_code` | `query: string` (required), `budget: integer = 2000`, `k: integer = 10` | Ranked code objects after lexical reranking and token-budget pruning. Nonpositive `budget` or `k` returns an empty array. |
| `get_symbol` | `name: string` (required) | Code objects matching the exact qualified symbol or its suffix; these are not budget-pruned. |
| `related_files` | `path: string` (required) | Objects with `path: string`, `reason: string` (`imports`, `imported_by`, or `co_retrieved`), and `score: number`. A path can appear with different reasons. |

## Architecture

```mermaid
flowchart LR
    repo[Repository files] --> chunker[Syntax-aware chunker]
    chunker --> embeddings[Embeddings]
    chunker --> store[SQLite store and FTS5]
    embeddings --> store
    store --> retrieval[Hybrid retrieval: BM25 + vector + RRF]
    retrieval --> rerank[Lexical reranker]
    rerank --> pruner[Pruner: token budget]
    pruner --> client[MCP client]
    repo --> imports[Import extraction and resolution]
    imports --> store
    store --> related[Related files: import graph and co-retrieval]
    related --> client
```

Python, TypeScript/JavaScript and Go files are chunked with tree-sitter. Other text files and files that cannot be parsed use overlapping line windows. SQLite stores chunks, vectors, full-text search data and resolved imports; vector search scans the stored vectors. The server uses a deterministic lexical reranker, not the optional cross-encoder available in the Python implementation. Test and documentation files get half their score unless the query mentions tests or docs. The pruner counts chunk text, removes contained spans, skips chunks that do not fit and may trim one of them to fill the budget; metadata and transport overhead are not included in its token budget.

## Incremental indexing and limits

Run `index` again after changes: SHA-256 hashes skip unchanged files, changed files are reindexed, removed files are deleted from the index, and import resolutions are refreshed. Indexing is not automatic. Binary files, symlinks, unreadable or non-UTF-8 files, files over 1,000,000 bytes, and selected directories such as `.git`, `.venv`, `node_modules`, `build`, `dist`, and `.contextprune` are skipped.

| Failure mode | Behavior / action |
| --- | --- |
| Offline or model download unavailable | Default `hashing` embeddings need no model download. FastEmbed may need to download its model on first use; use a compatible cached model or rebuild an index with `hashing`. The token counter uses `tiktoken` when available and falls back to an approximation if its encoding cannot be loaded. |
| Huge files | Files over 1,000,000 bytes are skipped, so their content cannot be retrieved. |
| Unsupported language or parse error | UTF-8 text falls back to overlapping line chunks rather than syntax-aware symbols. |
| Stale index | The server reads the existing index; rerun `index` after repository changes. |
| Index from an older version | Refused with a message, because chunks are cut differently now. Delete the index file and run `index` again. |
| Embedding model mismatch | Use the same embedder for indexing and serving. Stored model identity is not checked; mismatched dimensions cause an error and equal dimensions do not guarantee compatible vectors. To change models, create a fresh index at a new `--db` path and use that path for serving. |

Import resolution is approximate: for example, `from pkg import name` resolves the `pkg` module, not a possible `pkg.name` submodule. External and Go imports are not resolved into repository graph edges. Co-retrieval is similarity-based and is not proof of a dependency. **Measured on three real repositories,** hit@5 was 0.55 to 0.68 with the server's ranking and 0.50 to 0.68 with plain vector search, using FastEmbed, not the default hashing embedder. The labels were not checked by a human. See [benchmark results](https://github.com/TanKaizokuO/ContextPrune-Agent_Context_Pruning/blob/main/benchmarks/RESULTS.md).

## Development

```sh
uv sync --locked
uv run ruff check .
uv run mypy src
uv run pytest
```
