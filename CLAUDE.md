# Lute v3

Flask app for learning languages by reading. The server-rendered UI
lives in `lute/` (blueprints registered in `lute/app_factory.py`). The
JSON api used by the separate React frontend (`lute-v3-frontend`) lives
in `lute/api/` and is mounted at `/api`.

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

## Api layer (`lute/api/`)

### Layout

- One package per resource: `lute/api/<resource>/routes.py` (blueprint
  and views), `schemas.py` (marshmallow), `queries.py` (SQL for lists
  and filters).
- Shared code:
  - `blueprint.py`: `api_blueprint`;
  - `errors.py`: problem details;
  - `schemas/common.py`: base schemas and fields;
  - `filters.py`: LIKE and range conditions;
  - `queries.py`: list query helpers (counts, paging, sorts,
    concatenated lists);
  - `spec.py`: the app that writes the spec.
- Create blueprints with
  `api_blueprint("Terms", __name__, url_prefix="/terms")`. The name is
  the OpenAPI tag, and `/api` is prepended to the prefix. Register the
  blueprint in `_blueprints()` in `lute/api/__init__.py`, not in
  `app_factory.py`.
- Views call the existing domain code (`lute/term/model.py`
  `Repository`, `lute/read/service.py`, `lute/book/…`) instead of
  re-implementing it. When the domain relies on input the old UI
  guarantees, normalize the input in the api layer.

### Contract

- JSON keys are camelCase and Python names are snake_case. Every schema
  extends `CamelSchema`, which sets `data_key` for you.
- Path params are camelCase in the URL and snake_case in the view:
  `@bp.route("/<id:termId>")` calls `def get_term(term_id)`. Use the
  `id` converter for ids: it allows 1..2^63-1, so an out-of-range id
  is a 404 instead of a 500.
- **Inputs:**
  - Query strings and multipart forms use `InSchema`, with
    `location="query"` or `location="multipart"`. File uploads are
    `Upload` fields in the same multipart schema.
  - JSON bodies use `JsonInSchema`. It doesn't coerce: `"1"` isn't
    `1`, and `0` isn't `false`.
  - Unknown fields are errors.
  - PATCH uses `@bp.arguments(Schema, required=False)` and changes only
    the fields that are given.
- **Outputs:**
  - `OutSchema` makes every field required, so a field is always
    present. Use `allow_none=True` for nulls and never omit a field.
  - Lists use `page_of(ItemOut)`: `{data, totalCount, filteredCount}`,
    with the counts in the body.
  - Use `id_field()` and `count_field()` for ids and counts.
  - Use `LocalDateTime` for naive local times. Give UTC values
    `tzinfo=timezone.utc`.
- **Errors** are RFC 9457 `application/problem+json`:
  `{type, title, status, detail, errors: [{field, location, message}]}`.
  - Raise them with `flask_smorest.abort(404, message="…")`, or for
    field errors `abort(422, errors={"json": {"field": ["…"]}})`.
  - Document them with
    `@bp.alt_response(404, response="NOT_FOUND")` (or `"CONFLICT"`).
- **Status codes:**

  | Status | When |
  | --- | --- |
  | 400 | invalid query, path or header parameter |
  | 422 | invalid body |
  | 404 | missing resource, including one referenced in the query or body (e.g. `languageId`) |
  | 409 | conflict (already exists, parser unavailable) |
  | 201 | create; returns the new resource |
  | 204 | no content |

- GET never changes data.
- **SQL:**
  - Write it with SQLAlchemy Core `select()`.
  - Sort and filter columns come from a whitelist dict, and values are
    bound parameters. Never format user input into SQL.
  - LIKE values go through `escape_like` or `text_condition`.
  - Escape user text that goes into a regex with `re.escape`.
- The api is same-origin only: frontends reach it through a proxy (the
  Vite dev server, nginx in production). It sends no CORS headers, and
  writes whose `Sec-Fetch-Site` is cross-site or same-site get 403.
  Don't add CORS back.

### Spec and checks

- After any api change, run `inv openapi` (that is,
  `flask --app lute.api.spec openapi write openapi.json`) and commit
  `openapi.json`. The api CI job (`.github/workflows/api.yml`) fails
  when it's stale.
- Api tests are in `tests/api/` and use the Flask test client, with the
  helpers in `tests/api/utils.py` (`assert_problem`, `problem_fields`).
  Run them with `pytest tests/api`.
- schemathesis fuzzes the running api against the spec. It isn't a
  project dependency: CI runs it with pipx.
  1. Start `python -m lute.main --local --port 5001` with a test
     config.
  2. Run
     `schemathesis run http://localhost:5001/api/openapi.json --checks all --max-examples 20 --seed 1`.
     Use a few seeds locally.
- Fix the server errors and spec mismatches that schemathesis finds.
  Add an exception to `schemathesis.toml` only for expected behaviour,
  as one `[[operations]]` entry per operation, with
  `include-name = "METHOD /path"` and a comment saying why. Separate
  `include-path`/`include-method` keys are OR-ed together, so they
  select more operations than you mean.
