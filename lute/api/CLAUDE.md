# Lute api (`lute/api/`)

The JSON api for frontends that run separately from Lute, mounted at
`/api/v1`. The repo-wide rules in the root `CLAUDE.md` (commits,
linting, running tests) apply here too. Versioning and compatibility
rules for clients are in `docs/api.md`.

## Layout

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
  - `spec.py`: the app that writes the spec;
  - `versions.py`: `API_VERSION`, `API_DRAFT`, `GET /api/versions`
    and the `Lute-API-Version` header.
- Create blueprints with
  `api_blueprint("Terms", __name__, url_prefix="/terms")`. The name is
  the OpenAPI tag, and `/api/v1` is prepended to the prefix. Register the
  blueprint in `_blueprints()` in `lute/api/__init__.py`, not in
  `app_factory.py`.
- Views call the existing domain code (`lute/term/model.py`
  `Repository`, `lute/read/service.py`, `lute/book/…`) instead of
  re-implementing it. When the domain relies on input the old UI
  guarantees, normalize the input in the api layer.

## Contract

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
- The api is same-origin only: frontends reach it through a proxy (a
  dev server's proxy, or nginx in production). It sends no CORS
  headers, and writes whose `Sec-Fetch-Site` is cross-site or
  same-site get 403. Don't add CORS back.

## Versions

Rules for clients are in `docs/api.md`. `lute/api/versions.py` has
`API_VERSION`, `API_DRAFT`, `GET /api/versions` (outside every major)
and the `Lute-API-Version` header.

- When `openapi.json` changes, bump `API_VERSION`: the minor for
  additions, the patch for changes that don't change what clients can
  send or get. Then run `inv openapi` again and add an entry to the
  changelog in `docs/api.md`. Never break v1: removing, renaming,
  retyping, newly required inputs or tighter validation need a new
  major (`/api/v2`) served next to v1. While `API_DRAFT` is `True`
  (until the api ships in a Lute release), v1 may still change and
  CI only reports. After that, CI fails on breaking changes (oasdiff)
  and on a missing bump (`scripts/api_version_check.py`).
- Response schemas (`OutSchema`) don't document
  `additionalProperties: false`, so new response fields are
  compatible. Keep it that way. Request schemas stay closed.

## Spec and checks

After any api change, do all of these before committing. The api CI
job (`.github/workflows/api.yml`) runs the same checks on every push
and pull request:

1. `inv openapi` (that is,
   `flask --app lute.api.spec openapi write openapi.json`), and commit
   `openapi.json`. CI fails when it's stale.
2. The version bump, if `openapi.json` changed (see Versions).
3. `pytest tests/api`.
4. schemathesis against the running api (below).

Details:

- Api tests are in `tests/api/` and use the Flask test client, with the
  helpers in `tests/api/utils.py` (`assert_problem`, `problem_fields`).
  Run them with `pytest tests/api`.
- schemathesis fuzzes the running api against the spec, so it finds
  mismatches between the code and `openapi.json` that the tests
  don't. It isn't a project dependency: CI runs it with pipx (locally,
  `pipx run --spec 'schemathesis>=4,<5' schemathesis …` or `uvx`).
  1. Start `python -m lute.main --local --port 5001` with a test
     config.
  2. Run
     `schemathesis run http://localhost:5001/api/v1/openapi.json --checks all --max-examples 20 --seed 1`.
     Use a few seeds locally.
- Fix the server errors and spec mismatches that schemathesis finds.
  Add an exception to `schemathesis.toml` only for expected behaviour,
  as one `[[operations]]` entry per operation, with
  `include-name = "METHOD /path"` and a comment saying why. Separate
  `include-path`/`include-method` keys are OR-ed together, so they
  select more operations than you mean.
- CI runs with `--checks all`, which overrides a check's `enabled =
  false` in an operation entry. To allow a response a check rejects,
  list it in that check's `expected-statuses` instead (e.g.
  `checks.negative_data_rejection.expected-statuses` with the default
  statuses plus the one to allow).
