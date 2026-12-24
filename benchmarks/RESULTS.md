# Benchmark results

## After the retrieval changes, 24 December 2026

`hybrid_rerank`, the ranking the MCP server uses, now does at least as well as plain vector search
on every repository, with fewer tokens. On httpx it finds an expected chunk equally often
and ranks it higher. Each set has only 19 or 20 queries, so one query moves hit@5 by about
0.05, and the small gaps are not evidence of a difference.

The queries and labels were written by an AI model and **no human has checked them**; read
[LABELS.md](LABELS.md) first.

| Repository | Configuration | Queries | Hit@5 | MRR | Avg tokens | Reduction vs naive |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| httpx | naive | 19 | 0.684 | 0.504 | 1179.7 | 0.0% |
| httpx | hybrid | 19 | 0.684 | 0.623 | 954.1 | 19.1% |
| httpx | hybrid_rerank | 19 | 0.684 | 0.623 | 954.1 | 19.1% |
| age | naive | 19 | 0.526 | 0.300 | 1926.1 | 0.0% |
| age | hybrid | 19 | 0.632 | 0.458 | 1463.9 | 24.0% |
| age | hybrid_rerank | 19 | 0.632 | 0.458 | 1478.1 | 23.3% |
| hono | naive | 20 | 0.500 | 0.408 | 3241.7 | 0.0% |
| hono | hybrid | 20 | 0.550 | 0.458 | 1536.2 | 52.6% |
| hono | hybrid_rerank | 20 | 0.550 | 0.458 | 1536.2 | 52.6% |

### What changed

- Doc comments are part of the chunk they describe, arrow functions have names, and a long
  class is split into its methods and the rest. This also raised plain vector search.
- Tests and docs count half in the ranking, unless the query asks about them.
- Words are weighted by how rare they are, so common words no longer decide the ranking.
- The pruner skips a chunk that does not fit and tries the next one.

### How far to trust this

- The changes were tuned on click, cobra and ky, and this set was run once with the final
  code. It is not fully unseen: the baseline below was diagnosed by looking at the httpx and
  age results, and that led to some of the changes.
- No label points to a test or a documentation file, which favours counting those half.
- The lexical reranker no longer changes the result: its scores equal `hybrid`, except for
  the token count on age.

| Development repository | Naive hit@5 | Hybrid hit@5 | Naive MRR | Hybrid MRR |
| --- | ---: | ---: | ---: | ---: |
| click | 0.533 | 0.800 | 0.406 | 0.539 |
| cobra | 0.533 | 0.667 | 0.347 | 0.530 |
| ky | 0.533 | 0.933 | 0.319 | 0.733 |

### Setup

- **Code:** ContextPrune at `78dd158`. Repositories, settings and machine as for the baseline.
- The process was pinned to four low-power cores and other programs were running. Wall time:
  httpx 5:41, age 3:27, hono 15:56.

## Baseline, 24 December 2026

**Retrieval quality is weak.** Plain vector search scored as well as or better than
the hybrid configurations on hit@5 in every repository, and no configuration found an
expected chunk for any query in age. The token savings below were bought at lower or
zero hit rates, so they are not evidence of useful pruning.

The queries and labels were written by an AI model and **no human has checked them**;
read [LABELS.md](LABELS.md) first. Do not compare repositories with each other: 15 of
the 20 hono queries accept any chunk of a whole file, against 1 in httpx and none in age.

| Repository | Configuration | Queries | Hit@5 | MRR | Avg tokens | Reduction vs naive |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| httpx | naive | 19 | 0.579 | 0.392 | 1544.5 | 0.0% |
| httpx | hybrid | 19 | 0.421 | 0.298 | 1535.6 | 0.6% |
| httpx | hybrid_rerank | 19 | 0.053 | 0.053 | 1789.9 | -15.9% |
| age | naive | 19 | 0.000 | 0.000 | 2921.4 | 0.0% |
| age | hybrid | 19 | 0.000 | 0.000 | 1785.3 | 38.9% |
| age | hybrid_rerank | 19 | 0.000 | 0.000 | 1892.3 | 35.2% |
| hono | naive | 20 | 0.350 | 0.212 | 3683.8 | 0.0% |
| hono | hybrid | 20 | 0.250 | 0.217 | 1783.6 | 51.6% |
| hono | hybrid_rerank | 20 | 0.250 | 0.225 | 1906.2 | 48.3% |

### Setup

- **Code:** ContextPrune at `8c60549`. Repositories at the commits in [repos.json](repos.json).
- **Settings:** `--k 5 --budget 2000 --embedder fastembed` (BAAI/bge-small-en-v1.5).
- **Machine:** Intel Core Ultra 9 285H, 16 CPUs, 30 GB RAM, no GPU. Other programs were
  running. Wall time: httpx 5:40, age 4:10, hono 17:50.
- One run per repository. The command is in [README.md](README.md).

### Why the scores are low

From inspecting the httpx and age results; hono was not analysed.

- The lexical reranker, which the MCP server uses by default, counts how many query words
  a chunk contains. It gives "the" the same weight as a symbol name, so long chunks win.
- BM25 also searches for common words.
- On age, the embedding model ranked the expected chunks between 13th and 366th of 809.
