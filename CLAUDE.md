# Lute v3

Flask app for learning languages by reading. The server-rendered UI
lives in `lute/` (blueprints registered in `lute/app_factory.py`). The
JSON api, for separate frontends, lives in `lute/api/` and is mounted
at `/api/v1`.

## Working rules

- **Commit messages** are conventional commits that describe only the
  change. Never mention plan phases or plan finding IDs ("Phase 2",
  "B13", "S1"), even when the work follows a plan document. Status codes
  and RFC numbers are fine.
- **No AI attribution:** no `Co-Authored-By: Claude …` trailer in
  commits, and no "Generated with Claude Code" footer in PRs.
- **Author identity:** commits are authored as the user. If
  `git config user.name` is empty (as in a sandbox), take the name and
  email from the user's own recent commits
  (`git log -1 --format='%an <%ae>'`), or ask the user. Pass them for
  that commit only, with `git -c user.name=… -c user.email=… commit …`.
  Never commit as a sandbox default such as "agent", and don't edit the
  repo's git config.
- **Don't bump versions just to bump them.** Change `requires-python`,
  the CI matrices or the dependency pins when a change actually needs
  it (a feature, a fix, a dependency that requires it), and say why.
  Don't change them because a plan or habit suggests it.
- Code must run on the oldest Python that `requires-python` allows.
  Before adding a dependency, check that it resolves on that version
  (`uv pip compile --python-version <oldest>`).
- **Never add linter suppressions** (`# pylint: disable`, `# noqa`,
  `# type: ignore`). Fix the code instead:
  - rename, or prefix an unused argument with `_`;
  - map camelCase URL params to snake_case before the view (the api
    blueprint already does);
  - move imports to the top level;
  - use a factory function instead of a deep subclass;
  - use `@pytest.mark.usefixtures(...)` for fixtures needed only for
    their side effects;
  - use `sqlalchemy.sql.functions.count`/`coalesce` instead of
    `func.count`.
  
  Leave existing disables in code you didn't write alone.
- Format with black (the pre-commit hook) and lint with pylint
  (`inv lint`). New code must get 10/10.
- Working-tree files may have CRLF line endings (Windows checkout).
  Keep them when you edit a file, so the diff shows only your change.

## Tests

- `tests/conftest.py` reads `lute/config/config.yml` and refuses to run
  unless `DBNAME` starts with `test_` and `DATAPATH` is set.
  `config.yml` may be the user's real config: never edit it. Run tests
  in a copy of the repo that has a test config (the api CI job writes
  one: `ENV: dev`, `DATAPATH`, `DBNAME: test_lute.db`).
- Japanese tests need `MECAB_PATH` (e.g.
  `/lib/x86_64-linux-gnu/libmecab.so.2`).
- `inv test` runs everything except acceptance tests. pytest-bdd 7
  doesn't work with pytest 9, so use pytest 8.

## Api

The JSON api's notes (layout, contract, versions, spec and checks)
are in `lute/api/CLAUDE.md`. Read them before changing `lute/api/`,
`tests/api/`, `openapi.json`, `schemathesis.toml` or the api CI job.
