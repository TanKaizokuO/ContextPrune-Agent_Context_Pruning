# How the real-repository labels were made

**These queries and labels were written by an AI model (Claude Sonnet 5.6). No
human has checked them yet.** Treat any result computed from them as provisional
until someone has reviewed them.

## Test and development sets

Each entry in [`repos.json`](repos.json) has a `split`. No repository is in both.

- `test` (httpx, age, hono) is run only to report results. Do not tune on it: no
  choosing of parameters, chunking or ranking rules by looking at its scores or
  its misses.
- `dev` (click, cobra, ky) is the only set that tuning may use. It was written by
  an AI model (Claude Sonnet 5.6) and is **not human-checked**.

## Method

- Six permissively licensed repositories of different kinds, each pinned to the
  commit of a release tag in [`repos.json`](repos.json).
- The model read the source at that commit, wrote a task or question an agent
  might be given, and listed the definitions needed to answer it.
- No ContextPrune retrieval output and no embedder ranking was used to choose or
  revise labels. They were fixed before the harness was first run on them.
- ContextPrune's chunker was used for one thing: to get the exact symbol name and
  line range of a definition already chosen by reading the code, because the
  harness compares symbol names literally.

| Set | Split | Repository | Queries | Easy | Cross-file | Hard |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `queries/httpx.jsonl` | test | encode/httpx (Python HTTP client) | 19 | 6 | 6 | 7 |
| `queries/age.jsonl` | test | FiloSottile/age (Go encryption CLI) | 19 | 6 | 6 | 7 |
| `queries/hono.jsonl` | test | honojs/hono (TypeScript web framework) | 20 | 6 | 6 | 8 |
| `queries/dev/click.jsonl` | dev | pallets/click (Python CLI library) | 15 | 5 | 5 | 5 |
| `queries/dev/cobra.jsonl` | dev | spf13/cobra (Go CLI framework) | 15 | 5 | 5 | 5 |
| `queries/dev/ky.jsonl` | dev | sindresorhus/ky (TypeScript HTTP client) | 15 | 5 | 5 | 5 |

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
  path. It is used where the chunker gave the target no symbol when the labels were
  written: TypeScript arrow-function exports (named since, but the labels are
  unchanged), definitions in files that fail to parse (such as
  hono's `context.ts`), Go package variables, TypeScript module-level helpers,
  and one Python module-level dict. In the test set, 15 of the 20 hono queries
  have such a label, against 1 in httpx and none in age. In the dev set, 9 of the
  15 ky queries have one, against 2 in cobra and none in click. hono and ky are
  therefore scored more leniently. Do not compare repositories directly.
- **Symbols match exactly.** A label naming a method is not satisfied by a chunk
  of the enclosing class, even when that chunk contains the method.
- The queries are model-written rather than taken from real issues, and may be
  easier or differently worded than what users ask.
