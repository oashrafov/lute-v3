"""
Helpers for api tests.
"""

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


def problem_fields(response):
    "The (location, field) pairs of a validation problem."
    return {(e["location"], e["field"]) for e in response.json["errors"]}
