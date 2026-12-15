"""
Api foundation: problem details errors, the OpenAPI document,
cross-origin rules.
"""

import pytest
from flask import Flask
from marshmallow import fields
from werkzeug.exceptions import BadRequest

from lute.api.blueprint import api_blueprint
from lute.api.errors import LuteApi, validation_errors
from lute.api.schemas.common import InSchema


PROBLEM = "application/problem+json"


def assert_problem(response, status):
    "Response is a problem details document with the given status."
    assert response.status_code == status, response.get_data(as_text=True)
    assert response.mimetype == PROBLEM
    body = response.json
    assert body["status"] == status
    assert body["type"] == "about:blank"
    assert set(body.keys()) == {"type", "title", "status", "detail", "errors"}
    return body


## Errors


def test_unknown_api_route_is_problem_404(client):
    "Unknown api route is problem 404."
    assert_problem(client.get("/api/no/such/thing"), 404)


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
    assert client.get("/api/test/query?count=1").status_code == 204
    assert_problem(client.get("/api/test/query?count=x"), 400)
    assert_problem(client.post("/api/test/body", json={"count": "x"}), 422)

    paths = api.spec.to_dict()["paths"]
    query_responses = paths["/api/test/query"]["get"]["responses"]
    assert "400" in query_responses and "422" not in query_responses
    body_responses = paths["/api/test/body"]["post"]["responses"]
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
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    return response.json


def test_spec_has_only_api_schemas(spec):
    "No unused flask-smorest schemas (e.g. header pagination) leak in."
    assert "PaginationMetadata" not in spec["components"]["schemas"]


def test_spec_paths_are_relative_to_the_api_server(spec):
    "Clients use /api as the base url."
    assert spec["openapi"] == "3.0.3"
    assert spec["servers"] == [{"url": "/api"}]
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
        for operation in path.values():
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


def test_errors_are_documented_as_problem_details(spec):
    "The error responses reference the Problem schema."
    if not spec["paths"]:
        pytest.skip("Error responses are only documented once routes use them.")
    responses = spec["components"]["responses"]
    problem = {"$ref": "#/components/schemas/Problem"}
    assert responses["DEFAULT_ERROR"]["content"] == {PROBLEM: {"schema": problem}}


## Cross-origin


ALLOWED = "http://localhost:5173"


def test_cors_preflight_allowed_for_configured_origin(client):
    "The dev frontend origin is allowed."
    response = client.options(
        "/api/openapi.json",
        headers={"Origin": ALLOWED, "Access-Control-Request-Method": "GET"},
    )
    assert response.headers.get("Access-Control-Allow-Origin") == ALLOWED


def test_cors_not_allowed_for_other_origins(client):
    "Other origins get no CORS headers."
    response = client.options(
        "/api/openapi.json",
        headers={"Origin": "https://evil.test", "Access-Control-Request-Method": "GET"},
    )
    assert "Access-Control-Allow-Origin" not in response.headers


def test_no_cors_headers_without_origin(client):
    "No cors headers without origin."
    response = client.get("/api/openapi.json")
    assert "Access-Control-Allow-Origin" not in response.headers


@pytest.mark.parametrize(
    "headers,blocked",
    [
        ({}, False),
        ({"Sec-Fetch-Site": "same-origin"}, False),
        ({"Sec-Fetch-Site": "none"}, False),
        ({"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.test"}, True),
        ({"Sec-Fetch-Site": "same-site", "Origin": "http://localhost:8000"}, True),
        ({"Sec-Fetch-Site": "same-site", "Origin": ALLOWED}, False),
    ],
)
def test_cross_site_writes_are_rejected(client, headers, blocked):
    "Writes from other sites are rejected, unless the origin is allowed."
    response = client.post("/api/no/such/thing", headers=headers)
    if blocked:
        body = assert_problem(response, 403)
        assert "Cross-site" in body["detail"]
    else:
        assert response.status_code == 404


def test_cross_site_reads_are_not_rejected(client):
    "Cross site reads are not rejected."
    headers = {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.test"}
    assert client.get("/api/openapi.json", headers=headers).status_code == 200
