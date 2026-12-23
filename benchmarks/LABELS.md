# How the real-repository labels were made

**These queries and labels were written by an AI model (Claude Sonnet 5.6). No
human has checked them yet.** Treat any result computed from them as provisional
until someone has reviewed them.

## Method

- Three permissively licensed repositories of different kinds, each pinned to the
  commit of a release tag in [`repos.json`](repos.json).
- The model read the source at that commit, wrote a task or question an agent
  might be given, and listed the definitions needed to answer it.
- No ContextPrune retrieval output and no embedder ranking was used to choose or
  revise labels. They were fixed before the harness was first run on them.
- ContextPrune's chunker was used for one thing: to get the exact symbol name and
  line range of a definition already chosen by reading the code, because the
  harness compares symbol names literally.

| Set | Repository | Queries | Easy | Cross-file | Hard |
| --- | --- | ---: | ---: | ---: | ---: |
| `queries/httpx.jsonl` | encode/httpx (Python HTTP client) | 19 | 6 | 6 | 7 |
| `queries/age.jsonl` | FiloSottile/age (Go encryption CLI) | 19 | 6 | 6 | 7 |
| `queries/hono.jsonl` | honojs/hono (TypeScript web framework) | 20 | 6 | 6 | 8 |

`easy` shares words with the target code, `cross-file` needs at least two files,
and `hard` describes a symptom or goal with little word overlap.

Each record holds `id`, `difficulty`, `query`, `expected` and `rationale`. The
harness reads only `query` and `expected[].path`/`symbol`. `lines` records where
the labelled code is, for review and validation.

## What the scores will and will not mean

- **A query counts as a hit when any one expected label is returned.** Where
  several labels are listed, hit@5 and MRR do not show whether all of them were
  retrieved, so `cross-file` scores overstate cross-file coverage.
- **Some labels match a whole file.** A `null` symbol matches any chunk in the
  path. It is used where the chunker gives the target no symbol: TypeScript
  arrow-function exports, definitions in files that fail to parse (such as
  hono's `context.ts`), and one Python module-level dict. 15 of the 20 hono
  queries have such a label, against 1 in httpx and none in age, so hono is
  scored more leniently. Do not compare repositories directly.
- **Symbols match exactly.** A label naming a method is not satisfied by a chunk
  of the enclosing class, even when that chunk contains the method.
- The queries are model-written rather than taken from real issues, and may be
  easier or differently worded than what users ask.
