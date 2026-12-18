# Lute's JSON api: versions and compatibility

Lute serves a JSON api for frontends that run separately from Lute.
This page says how the api is versioned, what may change within a version, and what a
client has to do to keep working when its users upgrade Lute.

Each user runs their own Lute and upgrades it when they like, so a frontend meets Lute
versions both older and newer than the one it was built against. Versioning is there to
make that safe.

> **Status: draft.** The api hasn't shipped in a Lute release yet. Until it does, v1 may
> still change incompatibly without a new major. It freezes as `1.0.0` in the first Lute
> release that includes it.

## Two version numbers

- **Lute's version** (`3.10.3`): the application. See `GET /api/versions` or
  `GET /api/v1/appinfo`.
- **The api version** (`1.0.0`): the contract, meaning the paths, parameters, request and
  response schemas, and status codes in the OpenAPI document. It follows
  [semantic versioning](https://semver.org/) and changes only when the contract
  changes. It's `API_VERSION` in `lute/api/versions.py` and `info.version` in
  `openapi.json`.

A Lute release says which api version it serves. Clients depend on the api version, not on
Lute's.

## Paths

| Path | What |
| --- | --- |
| `/api/versions` | Which api versions this Lute serves. Outside every major, and never changes incompatibly. |
| `/api/v1/…` | Version 1 of the api. |
| `/api/v1/openapi.json` | The v1 OpenAPI document. It's also committed as `openapi.json` at the repo root, so each release tag has the document that release serves. |

Every response under `/api/v1` has a `Lute-API-Version` header with the full version it
serves (`Lute-API-Version: 1.0.0`).

### `GET /api/versions`

```json
{
  "lute": "3.10.3",
  "apis": [
    {
      "major": 1,
      "version": "1.0.0",
      "basePath": "/api/v1",
      "openapi": "/api/v1/openapi.json",
      "deprecated": false,
      "sunset": null
    }
  ]
}
```

- `apis` has one entry for each major this Lute serves. More than one appears only while
  an old major is being phased out.
- `deprecated`: the major will be removed.
- `sunset`: when it will be removed (an ISO 8601 date), or `null`.

A Lute from before the api existed answers `/api/versions` with a 404.

## What changes the version

| Change | Version |
| --- | --- |
| Docs or a fix that doesn't change what clients can send or get | patch (`1.0.0` → `1.0.1`) |
| New endpoint, new optional request field or parameter, new response field, new enum value | minor (`1.0.0` → `1.1.0`) |
| Anything else (see below) | major: a new `/api/v2` |

**Breaking changes need a new major.** These include:

- removing or renaming an endpoint, a parameter or a field;
- changing a field's type or format, or making it nullable;
- making an optional input required, or accepting fewer values (tighter validation);
- changing a status code, a default, or what a field means.

A new major is served next to the old one, with its own base path and OpenAPI document. The
old major is marked deprecated and stays for at least **two Lute minor releases and six
months**. Its responses carry:

- `Deprecation` ([RFC 9745](https://www.rfc-editor.org/rfc/rfc9745)): the major is
  deprecated.
- `Sunset` ([RFC 8594](https://www.rfc-editor.org/rfc/rfc8594)): when it will be removed.

Single endpoints or fields can be deprecated within a major the same way, with
`deprecated: true` in the OpenAPI document. They are removed only in the next major.

## What clients must do

To keep working across Lute upgrades within a major:

1. **Call `GET /api/versions` at startup.** Use the major you were built for if it's
   listed. If its minor is lower than the one you were built for, some endpoints or
   fields you use may be missing, so tell the user to update Lute. If your major isn't
   listed, or the call is a 404, you can't use this Lute.
2. **Ignore response fields you don't know.** New fields come in minor versions. Response
   schemas don't say `additionalProperties: false`, so validating clients accept them
   too.
3. **Accept enum values you don't know.** Fall back to something sensible instead of
   failing.
4. **Send only the fields you know.** Request bodies reject unknown fields (422).
5. **Watch for `Deprecation` and `Sunset` headers**, and for `deprecated` in
   `/api/versions`.

Requests and errors work the same in every version. Errors are
[RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem details
(`application/problem+json`). The api is same-origin, so a frontend reaches it through a
proxy (see the OpenAPI document's description).

## How Lute keeps to this

The api CI job (`.github/workflows/api.yml`) compares `openapi.json` with the version
before the change:

- `scripts/api_version_check.py` fails if the contract changed but `API_VERSION` didn't go
  up within the same major.
- [oasdiff](https://github.com/oasdiff/oasdiff) `breaking` fails on breaking changes.

While the api is a draft (`API_DRAFT = True` in `lute/api/versions.py`), both only report.
At the first release with the api, `API_DRAFT` becomes `False` and they start failing.

### Making a change

1. Change the api and run `inv openapi`.
2. If `openapi.json` changed, bump `API_VERSION` (minor for additions, patch otherwise),
   run `inv openapi` again, and add an entry below.
3. For a breaking change, add a new major instead. Don't change v1.
4. Run the api tests (`pytest tests/api`). Then run
   [schemathesis](https://schemathesis.readthedocs.io/) against a running Lute, to check
   that the api does what `openapi.json` says:

   ```sh
   python -m lute.main --local --port 5001   # with a test config
   schemathesis run http://localhost:5001/api/v1/openapi.json --checks all --max-examples 20 --seed 1
   ```

   The api CI job runs both on every push and pull request.

## Changelog

### 1.0.0 (draft)

- First version.
