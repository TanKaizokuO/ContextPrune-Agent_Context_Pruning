# Build log

One entry per phase. Newest last.

## PyPI package as `contextprune-mcp` (2026-12-26)

The owner chose this name because `contextprune` on PyPI is another project. Nothing was published,
pushed or tagged. Steps for the first release: `docs/releasing.md`.

Checks:
- `uv run ruff check .` and `uv run mypy src` (13 files): clean. `uv run pytest`: 120 passed, 2
  Authlib deprecation warnings from dependencies.
- `uv build`, then `twine check`: wheel and sdist passed. The wheel holds only `contextprune/` and
  its metadata; the sdist holds source, tests, query sets and benchmark documents.
- Wheel in a new environment: both commands answer `--help`; a 3-file folder indexed; the stdio
  server listed `search_code`, `get_symbol`, `related_files` and answered one search.
- The tag check of `release.yml`, run locally: `v0.1.0` passes, `v0.2.0` fails. The workflow itself
  has not run.

Choices:
- `hatchling>=1.27`, for the SPDX `license` field.
- The sdist lists its contents, so `.contextprune/` and agent files cannot slip in.
- `download-artifact` is pinned by SHA too, because its job can request the publishing token.
- `uv lock` (0.11.5) also added a marker to `librt`; it was reverted, so only the name changed.

Known limits:
- Tag `v0.1.0` and its GitHub release already exist, at commit `511bf7f`. The version stays 0.1.0
  as asked, so this branch cannot be released until the owner picks a new version.
- The other `contextprune` wheel (0.1.1) installs into the same `contextprune/` folder. Seen from
  its file list; it was not installed or run.
- PyPI does not draw Mermaid, so the README diagram shows there as text.
- `PLAN.md` still says `uvx contextprune`; it was left as the original plan.
- Afterwards the lead set the version to 0.1.1, so that the existing `v0.1.0` release stays as it is.
