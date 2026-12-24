# Retrieval benchmark

The bundled `queries/sample.jsonl` is an author-written **smoke set** for this
repository, not a representative evaluation or a published effectiveness claim.
Run from the repository root:

```sh
uv run contextprune bench . benchmarks/queries/sample.jsonl
```

## Real-repository query sets

Six labelled sets cover pinned commits, split in [repos.json](repos.json): httpx,
age and hono are the **test** set, run only to report; click, cobra and ky (under
`queries/dev/`) are the **development** set, the only one to tune on. All were
labelled by an AI model and are **not yet human-checked**; read
[LABELS.md](LABELS.md) before using any number from them. From the repository root:

```sh
uv run python benchmarks/fetch_repos.py       # into .contextprune/bench-repos (git-ignored)
uv run python benchmarks/validate_queries.py  # every label exists at its pinned commit
for repo in httpx age hono; do
  FASTEMBED_CACHE_PATH="$PWD/.contextprune/fastembed-cache" uv run contextprune bench \
    ".contextprune/bench-repos/$repo" "benchmarks/queries/$repo.jsonl" \
    --k 5 --budget 2000 --embedder fastembed --threads 4
done
```

That loop reports on the test set. While tuning, loop over `click cobra ky` and
use `benchmarks/queries/dev/$repo.jsonl` instead.

The checkouts are third-party source to be indexed, not run. The first FastEmbed
use downloads the model into the cache directory above. `--threads N` caps
FastEmbed's CPU threads; without it, it can use most cores even under `taskset`.
On Linux it also pins the process to the first N CPUs it may use, so two runs at
the same time share those CPUs unless `taskset` gives each its own.

## What the configurations do

All configurations search the same chunks:

- A function, method, class or type is one chunk, split when it is over 120 lines.
  Comments directly above it are part of its chunk.
- In TypeScript and JavaScript, `const name = () => ...` is a chunk named `name`.
- A class over 120 lines keeps only its parts outside methods. Each method is
  always its own chunk.

`naive` returns the top k chunks by vector similarity, unpruned.

`hybrid` takes the best 200 chunks from BM25 and from vector search and merges
them by reciprocal rank. It then halves the score of test and documentation
files, which it recognises by path. The penalty is off when the query contains
one of these whole words: test, tests, testing, doc, docs, documentation, readme,
changelog. The top k are pruned to the token budget: a chunk that does not fit is
skipped and the next one is tried. If a quarter of the budget is still free, the
best skipped chunk is trimmed to fit.

`hybrid_rerank` reorders the merged list with the lexical reranker before taking
the top k.

**The development set favours the test and documentation penalty.** Every
development label is a source file, so the penalty can never push down an expected
answer there. A set with labels in tests or docs would show a smaller gain, or a
loss. `naive` has no penalty, so part of any gap between it and `hybrid` comes from
this rule and not from combining BM25 with vectors.

## Add a repository and query set

Check out the repository at a known revision. Create a UTF-8 JSONL file with one
labelled query per line, for example:

```json
{"query":"find the cache eviction policy","expected":[{"path":"src/cache.py","symbol":"Cache.evict"},{"path":"src/eviction.py","symbol":null}]}
```

Paths are relative to the indexed repository, using forward slashes. A null or
omitted symbol matches any chunk in that path; otherwise the qualified symbol
must match exactly. List all acceptable answers, including alternate files when
appropriate.

Build the set before inspecting retrieval results: collect realistic information
needs, including queries derived from public issues, and independently inspect
the pinned checkout to label each relevant path and, where useful, its exact
qualified symbol. Record the source of each query separately from the JSONL,
review ambiguous or multiple acceptable answers, and keep the labels fixed
across configurations. Avoid copying function names into every query; include
natural descriptions as well as precise symbol lookups. Split or annotate
author-written and issue-derived queries so their results can be interpreted
separately.

Then run:

```sh
uv run contextprune bench /path/to/repo /path/to/queries.jsonl --k 5 --budget 2000 --embedder hashing
```

Record the repository revision, query-set provenance, model, configuration,
query count, and command alongside any reported results. To use a learned
embedding model, pass `--embedder fastembed`; its first use may download model
files. The reranked configuration uses the deterministic lexical reranker, not
a cross-encoder.

## Interpretation and limits

The benchmark indexes a fresh in-memory store each run. Hit@5 and MRR score the
chunks actually returned to the client: the naive vector top-k is unpruned;
hybrid configurations are pruned to the token budget. MRR uses the rank among
all returned chunks, while hit@5 only examines the first five. Token counts sum
chunk-text tokens using the pruner's counter; metadata and transport overhead
are excluded. Reduction compares average tokens with naive, at the same k, not
at equal hit@5. It can be negative; a zero-token baseline is reported as zero
reduction. Comparisons should not imply equivalent retrieval quality unless
hit@5 has actually been controlled.

Author-written queries can flatter the tool. Include independently sourced,
issue-derived queries and assess the labels before making claims. The hashing
embedder is deterministic and convenient offline but is not representative of
a real embedding model. The smoke set is too small and self-referential to
support generalization; evaluate multiple real repositories and report their
revisions and query counts. Unsupported languages fall back to line chunks.
