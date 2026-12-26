# Releasing to PyPI
`release.yml` publishes with PyPI trusted publishing, so no token is stored.

## Once, before the first release
On PyPI: Account settings, Publishing, "Add a new pending publisher" (GitHub):
- PyPI project name: `contextprune-mcp`
- Owner: `TanKaizokuO`
- Repository name: `ContextPrune-Agent_Context_Pruning`
- Workflow name: `release.yml`
- Environment name: `pypi`

A pending publisher does not reserve the name, so release soon after adding it.
## Release
The first PyPI release is 0.1.1, because tag `v0.1.0` (2026-12-06) holds older code. For a later one,
set the version in `pyproject.toml` and `__init__.py`, run `uv lock` and merge to `main`. Then:

    git switch main && git pull
    git tag v0.1.1 && git push origin v0.1.1

## Check
    gh run watch "$(gh run list --workflow release.yml -L 1 --json databaseId -q '.[0].databaseId')"
    uvx --refresh contextprune-mcp --help

See also <https://pypi.org/project/contextprune-mcp/>. A version cannot be uploaded to PyPI twice.
