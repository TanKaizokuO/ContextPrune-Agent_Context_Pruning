# Benchmark results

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

These three query sets are kept as the test set. Retrieval changes are tuned on other
repositories, so a later table can be compared with this one.
