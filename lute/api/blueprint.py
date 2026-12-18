"""
Blueprints for api resources.
"""

import re
import flask_smorest
from webargs.flaskparser import FlaskParser
from webargs.multidictproxy import MultiDictProxy

from lute.api.versions import API_V1_PREFIX

# Invalid query, path or header parameters are a bad request (400).
# Invalid bodies are 422, flask-smorest's default.
_PARAMETER_LOCATIONS = ("query", "querystring", "path", "view_args", "headers")


def snake_case(s):
    "camelCase to snake_case."
    return re.sub(r"(?<!^)(?=[A-Z])", "_", s).lower()


class _Parser(FlaskParser):
    """
    Adds the "multipart" location: form fields and files together.

    flask-smorest documents one request body per operation, so a
    multipart body (fields and files) is one schema in one location.
    """

    __location_map__ = {"multipart": "load_multipart", **FlaskParser.__location_map__}

    def load_multipart(self, req, schema):
        "Form fields and files."
        data = req.form.copy()
        data.update(req.files)
        return MultiDictProxy(data, schema)


_PARSER = _Parser()

_CONTENT_TYPES = dict(
    flask_smorest.Blueprint.DEFAULT_LOCATION_CONTENT_TYPE_MAPPING,
    multipart="multipart/form-data",
)


def _snake_case_view_args(_endpoint, values):
    "Rename the path parameters passed to views to snake_case."
    if values:
        for key in list(values.keys()):
            values[snake_case(key)] = values.pop(key)


def _parameter_errors_are_400(arguments):
    "Wrap Blueprint.arguments so invalid parameters are 400s."

    def wrapped(schema, *, location="json", **kwargs):
        if location in _PARAMETER_LOCATIONS:
            kwargs.setdefault("error_status_code", 400)
        return arguments(schema, location=location, **kwargs)

    return wrapped


def api_blueprint(name, import_name, url_prefix, **kwargs):
    """
    flask-smorest Blueprint mounted under /api/v1.

    Routes are documented relative to /api/v1 (the spec's server url).

    The name is the OpenAPI tag.  Capitalize it ("Books"): Lute's html
    blueprints use the lowercase names.

    Path parameters are camelCase in the route, like the rest of the
    api, and snake_case in the view: @bp.route("/<id:bookId>") calls
    view(book_id=...).

    Invalid query, path or header parameters are 400s, invalid bodies
    422s.

    Besides webargs' locations, arguments can be in "multipart": a
    multipart/form-data body of fields and files.
    """
    blp = flask_smorest.Blueprint(
        name, import_name, url_prefix=f"{API_V1_PREFIX}{url_prefix}", **kwargs
    )
    blp.ARGUMENTS_PARSER = _PARSER
    blp.DEFAULT_LOCATION_CONTENT_TYPE_MAPPING = _CONTENT_TYPES
    blp.url_value_preprocessor(_snake_case_view_args)
    blp.arguments = _parameter_errors_are_400(blp.arguments)
    return blp
