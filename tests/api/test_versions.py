"""
Api versions: GET /api/versions and the Lute-API-Version header.

GET /api/versions is the one endpoint outside every major.  Clients
call it first, whatever version they were built for, so its shape
must not change incompatibly.
"""

import pytest

from lute import __version__
from lute.api.versions import API_VERSION
from scripts.api_version_check import problems
from tests.api.utils import assert_problem


def test_versions_lists_lute_and_the_served_majors(client):
    "The shape is frozen: clients of every major read it."
    response = client.get("/api/versions")
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert response.json == {
        "lute": __version__,
        "apis": [
            {
                "major": 1,
                "version": API_VERSION,
                "basePath": "/api/v1",
                "openapi": "/api/v1/openapi.json",
                "deprecated": False,
                "sunset": None,
            }
        ],
    }


def test_api_version_is_semver():
    "MAJOR.MINOR.PATCH, and the major matches the base path."
    parts = API_VERSION.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)
    assert parts[0] == "1"


def test_served_majors_point_at_their_spec(client):
    "Each major's openapi url serves a spec of that version."
    for served in client.get("/api/versions").json["apis"]:
        spec = client.get(served["openapi"]).json
        assert spec["info"]["version"] == served["version"]
        assert spec["servers"] == [{"url": served["basePath"]}]


@pytest.mark.parametrize("path", ["/api/v1/settings", "/api/v1/openapi.json"])
def test_responses_carry_the_version_header(client, path):
    "Responses under /api/v1 say which v1 they are."
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["Lute-API-Version"] == API_VERSION


def test_errors_carry_the_version_header(client):
    "Problem responses under /api/v1 have it too."
    response = client.get("/api/v1/books/99999")
    assert_problem(response, 404)
    assert response.headers["Lute-API-Version"] == API_VERSION


@pytest.mark.parametrize("path", ["/api/versions", "/api/v9/books", "/settings"])
def test_other_responses_have_no_version_header(client, path):
    "Only a served major's responses have a version."
    assert "Lute-API-Version" not in client.get(path).headers


## CI check of version bumps (scripts/api_version_check.py)


def _spec(version, paths=None):
    return {
        "info": {"version": version},
        "servers": [{"url": "/api/v1"}],
        "paths": paths or {},
        "components": {},
    }


@pytest.mark.parametrize(
    "base,head,ok",
    [
        (_spec("1.0.0"), _spec("1.0.0"), True),
        (_spec("1.0.0"), _spec("1.0.1"), True),
        (_spec("1.0.0"), _spec("1.1.0", {"/new": {}}), True),
        (_spec("1.0.0"), _spec("1.0.0", {"/new": {}}), False),
        (_spec("1.2.0"), _spec("1.1.9", {"/new": {}}), False),
        (_spec("1.2.0"), _spec("1.1.0"), False),
        (_spec("1.2.0"), _spec("2.0.0", {"/new": {}}), False),
    ],
)
def test_contract_changes_need_a_version_bump(base, head, ok):
    "A changed contract needs a greater version of the same major."
    assert (not problems(base, head)) == ok
