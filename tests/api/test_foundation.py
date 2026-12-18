"""
Api foundation: problem details errors, the OpenAPI document,
cross-origin rules.
"""

import re

import pytest
from flask import Flask
from marshmallow import ValidationError, fields
from werkzeug.exceptions import BadRequest

from lute.api.blueprint import api_blueprint
from lute.api.errors import LuteApi, validation_errors
from lute.api.schemas.common import HTTP_URL_PATTERN, InSchema, validate_http_url
from tests.api.utils import PROBLEM, assert_problem


## Errors


@pytest.mark.parametrize(
    "path", ["/api/no/such/thing", "/api/v1/no/such/thing", "/api/v9/books"]
)
def test_unknown_api_route_is_problem_404(client, path):
    "Unknown api route, or major, is problem 404."
    assert_problem(client.get(path), 404)


def test_unversioned_paths_are_not_served(client):
    "Resources are only under a major's base path."
    assert_problem(client.get("/api/books"), 404)
    assert_problem(client.get("/api/openapi.json"), 404)


def test_non_api_404_is_still_html(client):
    "Non api 404 is still html."
    response = client.get("/no/such/thing")
    assert response.status_code == 404
    assert response.mimetype == "text/html"


def test_wrong_method_is_problem_405_with_allow_header(app):
    "405s say which methods are allowed."

    @app.route("/api/test-only", methods=["GET"])
    def _test_only():
        return {}

    response = app.test_client().delete("/api/test-only")
    assert_problem(response, 405)
    assert "GET" in response.headers["Allow"]


def test_unhandled_exception_is_problem_500_without_details(app):
    "No traceback or exception message leaks out."

    @app.route("/api/test-boom")
    def _boom():
        raise RuntimeError("secret internals")

    app.config["PROPAGATE_EXCEPTIONS"] = False
    response = app.test_client().get("/api/test-boom")
    body = assert_problem(response, 500)
    text = response.get_data(as_text=True)
    assert "secret internals" not in text
    assert "Traceback" not in text
    assert body["detail"] is None


def test_abort_message_is_the_detail(app):
    "abort() descriptions are returned."

    @app.route("/api/test-abort")
    def _abort():
        raise BadRequest(description="That's not right.")

    body = assert_problem(app.test_client().get("/api/test-abort"), 400)
    assert body["detail"] == "That's not right."


class _CountIn(InSchema):
    "Test arguments."

    count = fields.Integer(required=True)


def test_invalid_parameters_are_400_and_invalid_bodies_422():
    "As served and as documented."
    app = Flask(__name__)
    app.config.update(API_TITLE="t", API_VERSION="1", OPENAPI_VERSION="3.0.3")
    api = LuteApi(app)
    blp = api_blueprint("Test", __name__, url_prefix="/test")

    @blp.route("/query")
    @blp.arguments(_CountIn, location="query")
    @blp.response(204)
    def _query(_args):
        return None

    @blp.route("/body", methods=["POST"])
    @blp.arguments(_CountIn)
    @blp.response(204)
    def _body(_args):
        return None

    api.register_blueprint(blp)
    client = app.test_client()
    assert client.get("/api/v1/test/query?count=1").status_code == 204
    assert_problem(client.get("/api/v1/test/query?count=x"), 400)
    assert_problem(client.post("/api/v1/test/body", json={"count": "x"}), 422)

    paths = api.spec.to_dict()["paths"]
    query_responses = paths["/api/v1/test/query"]["get"]["responses"]
    assert "400" in query_responses and "422" not in query_responses
    body_responses = paths["/api/v1/test/body"]["post"]["responses"]
    assert "422" in body_responses and "400" not in body_responses


def test_validation_messages_are_flattened_by_location():
    "webargs messages become errors[] entries."
    messages = {
        "json": {
            "title": ["Missing data for required field."],
            "tags": {"1": ["Not a valid string."]},
            "_schema": ["Bad combination."],
        },
        "querystring": {"page": ["Must be greater than or equal to 1."]},
    }
    assert validation_errors(messages) == [
        {
            "field": "title",
            "location": "json",
            "message": "Missing data for required field.",
        },
        {"field": "tags.1", "location": "json", "message": "Not a valid string."},
        {"field": None, "location": "json", "message": "Bad combination."},
        {
            "field": "page",
            "location": "query",
            "message": "Must be greater than or equal to 1.",
        },
    ]


## OpenAPI document


@pytest.fixture(name="spec")
def fixture_spec(client):
    "The served OpenAPI document."
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    return response.json


def test_spec_has_only_api_schemas(spec):
    "No unused flask-smorest schemas (e.g. header pagination) leak in."
    assert "PaginationMetadata" not in spec["components"]["schemas"]


def test_out_of_range_ids_are_404(client):
    "Ids beyond SQLite's integer range don't reach the database."
    for bad in ["0", "9223372036854775808", "-1"]:
        assert_problem(client.get(f"/api/v1/languages/{bad}"), 404)


def test_spec_paths_are_relative_to_the_api_server(spec):
    "Clients use /api/v1 as the base url."
    assert spec["openapi"] == "3.0.3"
    assert spec["servers"] == [{"url": "/api/v1"}]
    for path in spec["paths"]:
        assert not path.startswith("/api/"), path


def _response_schema_refs(spec):
    "Names of the component schemas used in success responses, with nested ones."
    schemas = spec["components"]["schemas"]
    found = set()

    def visit(node):
        if isinstance(node, dict):
            ref = node.get("$ref", "")
            if ref.startswith("#/components/schemas/"):
                name = ref.split("/")[-1]
                if name not in found:
                    found.add(name)
                    visit(schemas[name])
            for v in node.values():
                visit(v)
        elif isinstance(node, list):
            for v in node:
                visit(v)

    for path in spec["paths"].values():
        operations = [v for k, v in path.items() if k != "parameters"]
        for operation in operations:
            for status, response in operation.get("responses", {}).items():
                if str(status).startswith("2"):
                    visit(response)
    visit(spec["components"]["schemas"]["Problem"])
    return found


def test_response_properties_are_all_required(spec):
    "Generated clients get non-optional response types."
    schemas = spec["components"]["schemas"]
    for name in _response_schema_refs(spec):
        schema = schemas[name]
        props = set(schema.get("properties", {}).keys())
        assert props == set(schema.get("required", [])), name


def test_length_keywords_fit_the_type(spec):
    "Objects have minProperties/maxProperties, not string lengths."
    found = []

    def visit(node, path):
        if isinstance(node, dict):
            if node.get("type") == "object" and (
                "minLength" in node or "maxLength" in node
            ):
                found.append(path)
            for k, v in node.items():
                visit(v, f"{path}/{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                visit(v, f"{path}/{i}")

    visit(spec, "")
    assert not found
    mapping = spec["components"]["schemas"]["AnkiSpecCreate"]["properties"][
        "fieldMapping"
    ]
    assert mapping["minProperties"] == 1


@pytest.mark.parametrize(
    "url,ok",
    [
        ("http://localhost:5001/api/v1", True),
        ("https://127.0.0.1:8765", True),
        ("http://lute.example.com/a%20b?c=d#e", True),
        ("http://", False),
        ("http://localhost#", False),
        ("https://\u00cf", False),
        ("http://a b", False),
        ("http://localhost/\n", False),
        ("ftp://localhost", False),
    ],
)
def test_http_urls_are_checked_as_documented(url, ok):
    "The api accepts exactly the urls that match the documented pattern."
    matches = re.fullmatch(HTTP_URL_PATTERN, url) is not None
    assert matches == ok
    try:
        validate_http_url(url)
        accepted = True
    except ValidationError:
        accepted = False
    assert accepted == ok


def test_errors_are_documented_as_problem_details(spec):
    "The error responses reference the Problem schema."
    if not spec["paths"]:
        pytest.skip("Error responses are only documented once routes use them.")
    responses = spec["components"]["responses"]
    problem = {"$ref": "#/components/schemas/Problem"}
    assert responses["DEFAULT_ERROR"]["content"] == {PROBLEM: {"schema": problem}}


## Cross-origin


@pytest.mark.parametrize("origin", ["http://localhost:5173", "https://evil.test"])
def test_no_cors_headers(client, origin):
    "The api is same-origin only: no origin may read it from another."
    preflight = client.options(
        "/api/v1/openapi.json",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
    )
    response = client.get("/api/v1/openapi.json", headers={"Origin": origin})
    for r in (preflight, response):
        assert not [h for h in r.headers.keys() if h.startswith("Access-Control-")]


@pytest.mark.parametrize(
    "headers,blocked",
    [
        ({}, False),
        ({"Sec-Fetch-Site": "same-origin"}, False),
        ({"Sec-Fetch-Site": "none"}, False),
        ({"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.test"}, True),
        ({"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:5173"}, True),
    ],
)
def test_cross_site_writes_are_rejected(client, headers, blocked):
    "Writes from other sites (and other ports) are rejected."
    response = client.post("/api/no/such/thing", headers=headers)
    if blocked:
        body = assert_problem(response, 403)
        assert "Cross-site" in body["detail"]
    else:
        assert response.status_code == 404


def test_cross_site_reads_are_not_rejected(client):
    "Cross site reads are not rejected."
    headers = {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.test"}
    assert client.get("/api/v1/openapi.json", headers=headers).status_code == 200
