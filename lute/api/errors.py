"""
Error handling for the api: every error is an RFC 9457 Problem Details
document (application/problem+json), and never contains a traceback.
"""

import http
from flask import jsonify, request
from flask_smorest import Api
from flask_smorest.utils import prepare_response
from werkzeug.exceptions import HTTPException

from lute.api.schemas.common import ProblemOut

API_PREFIX = "/api"
PROBLEM_CONTENT_TYPE = "application/problem+json"

# webargs location names to the names used in errors[].location.
_LOCATIONS = {"querystring": "query", "view_args": "path", "multipart": "form"}


def is_api_request():
    "True if the current request is for the api."
    return request.path == API_PREFIX or request.path.startswith(API_PREFIX + "/")


def problem_response(status, detail=None, errors=None, headers=None):
    "A problem details response."
    body = {
        "type": "about:blank",
        "title": http.HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        "errors": errors or [],
    }
    response = jsonify(body)
    response.status_code = status
    response.mimetype = PROBLEM_CONTENT_TYPE
    for k, v in (headers or {}).items():
        response.headers[k] = v
    return response


def _flatten(messages, location, path=None):
    """
    Flatten marshmallow messages into errors[] entries.

    Messages are lists of strings, keyed by field name, and nested
    for nested fields and list items.
    """
    ret = []
    if isinstance(messages, dict):
        for key, value in messages.items():
            subpath = path
            if key != "_schema":
                subpath = str(key) if path is None else f"{path}.{key}"
            ret.extend(_flatten(value, location, subpath))
    elif isinstance(messages, (list, tuple)):
        for m in messages:
            ret.extend(_flatten(m, location, path))
    else:
        ret.append({"field": path, "location": location, "message": str(messages)})
    return ret


def validation_errors(messages):
    """
    errors[] from webargs messages, which are keyed by location:
    {"json": {"title": ["Missing data for required field."]}}
    """
    ret = []
    for location, location_messages in messages.items():
        loc = _LOCATIONS.get(location, location)
        ret.extend(_flatten(location_messages, loc))
    return ret


def problem_from_http_exception(error):
    "Problem response for an HTTPException raised while handling an api request."
    status = error.code or 500
    data = getattr(error, "data", None) or {}

    errors = None
    messages = data.get("errors") or data.get("messages")
    if isinstance(messages, dict):
        errors = validation_errors(messages)

    if status >= 500:
        # Don't leak anything about server errors.
        detail = data.get("message")
    elif errors:
        detail = data.get("message") or "The request is invalid."
    else:
        detail = data.get("message") or error.description

    headers = dict(data.get("headers") or {})
    valid_methods = getattr(error, "valid_methods", None)
    if valid_methods:
        headers["Allow"] = ", ".join(valid_methods)

    return problem_response(status, detail, errors, headers)


class LuteApi(Api):
    """
    flask-smorest Api with problem details errors.

    flask-smorest registers its error handler for every HTTPException
    in the app.  Only api requests get problem details: the rest of
    Lute keeps its HTML error pages.
    """

    ERROR_SCHEMA = ProblemOut

    def handle_http_exception(self, error):
        if not is_api_request():
            return error
        return problem_from_http_exception(error)

    def _register_pagination_header(self):
        "Not used: list responses carry their counts in the body."

    def _register_responses(self):
        """
        Register the reusable error responses (NOT_FOUND etc.), as in
        the base class, but with the problem+json content type.
        """
        for status in http.HTTPStatus:
            response = {"description": status.phrase}
            if not 100 <= status < 200 and status not in (204, 304):
                response["schema"] = self.ERROR_SCHEMA
            prepare_response(response, self.spec, PROBLEM_CONTENT_TYPE)
            self.spec.components.response(status.name, response, lazy=True)

        response = {"description": "Error", "schema": self.ERROR_SCHEMA}
        prepare_response(response, self.spec, PROBLEM_CONTENT_TYPE)
        self.spec.components.response(
            self.DEFAULT_ERROR_RESPONSE_NAME, response, lazy=True
        )


def handle_api_error(error):
    """
    Problem response for error handlers registered by status code.

    Lute registers HTML handlers for 404 and 500; those take precedence
    over the Api's HTTPException handler, so they delegate here for
    api requests.  Unhandled exceptions reach the 500 handler after
    Flask has logged them.
    """
    if isinstance(error, HTTPException):
        return problem_from_http_exception(error)
    return problem_response(500)
