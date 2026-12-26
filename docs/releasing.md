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
Merge to `main`, check that `version` in `pyproject.toml` is what you want, then:

    git switch main && git pull
    git tag v0.1.0 && git push origin v0.1.0

## Check
    gh run watch "$(gh run list --workflow release.yml -L 1 --json databaseId -q '.[0].databaseId')"
    uvx --refresh contextprune-mcp --help

See also <https://pypi.org/project/contextprune-mcp/>. A version cannot be uploaded to PyPI twice.
