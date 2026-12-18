"""
The Lute JSON api, mounted at /api/v1.

The api is described by an OpenAPI document generated from the
flask-smorest blueprints and their marshmallow schemas.  It is served
at /api/v1/openapi.json and committed as openapi.json at the repo root
(see lute.api.spec).  Clients generate their types from it.

The api is versioned separately from Lute (lute.api.versions, and
docs/api.md for the rules).
"""

from apispec.ext.marshmallow import MarshmallowPlugin
from apispec.ext.marshmallow.common import resolve_schema_cls
from flask import request
from flask_smorest.spec.plugins import FlaskPlugin
from marshmallow import fields
from werkzeug.routing import IntegerConverter

from lute.api.errors import (
    API_ROOT,
    LuteApi,
    is_api_request,
    problem_response,
)
from lute.api.versions import (
    API_V1_PREFIX,
    API_VERSION,
    add_version_header,
    get_versions,
)
from lute.api.schemas.common import SQLITE_MAX_INT
from lute.api.settings.routes import bp as settings_bp
from lute.api.languages.routes import bp as languages_bp
from lute.api.books.routes import bp as books_bp
from lute.api.terms.routes import bp as terms_bp, images_bp
from lute.api.anki.routes import bp as anki_bp
from lute.api.stats.routes import bp as stats_bp

_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


class IdConverter(IntegerConverter):
    """
    Path parameter for ids and page numbers: <id:bookId>.

    Only matches 1 .. 2^63-1, so other values are 404s rather than
    database errors.
    """

    def __init__(self, url_map):
        super().__init__(url_map, min=1, max=SQLITE_MAX_INT)


def _id_param_schema(converter):
    "OpenAPI schema of an IdConverter path parameter."
    return {
        "type": "integer",
        "format": "int64",
        "minimum": converter.min,
        "maximum": converter.max,
    }


class _ApiFlaskPlugin(FlaskPlugin):
    "Document paths relative to the spec's /api/v1 server url."

    def path_helper(self, rule, operations, parameters, **kwargs):
        path = super().path_helper(rule, operations, parameters, **kwargs)
        if path.startswith(API_V1_PREFIX + "/"):
            path = path[len(API_V1_PREFIX) :]
        return path


def _schema_name(schema):
    """
    Component name for a schema: the class name without its
    Out/In/Schema suffix, e.g. BookUpdateIn -> BookUpdate.
    """
    name = resolve_schema_cls(schema).__name__
    for suffix in ("Schema", "Out", "In"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def _dict_length(_converter, field, ret):
    """
    Document a Length validator on a Dict field as minProperties and
    maxProperties: apispec writes minLength and maxLength, which only
    apply to strings.
    """
    if isinstance(field, fields.Dict):
        for string_key, object_key in (
            ("minLength", "minProperties"),
            ("maxLength", "maxProperties"),
        ):
            if string_key in ret:
                ret[object_key] = ret.pop(string_key)
    return {}


def _nullable_ref(_converter, field, ret):
    """
    Document a nullable nested schema as {allOf: [ref], nullable: true}.

    apispec writes anyOf [ref, {type: object, nullable: true}], which
    generated clients type as Ref | {} | null rather than Ref | null.
    """
    any_of = ret.get("anyOf", [])
    refs = [s for s in any_of if "$ref" in s]
    if field.allow_none and len(any_of) == 2 and len(refs) == 1:
        del ret["anyOf"]
        return {"allOf": refs, "nullable": True}
    return {}


def _blueprints():
    "The api resources, in documentation order."
    return [
        settings_bp,
        languages_bp,
        books_bp,
        terms_bp,
        images_bp,
        stats_bp,
        anki_bp,
    ]


def _configure(app):
    "flask-smorest configuration."
    app.config.update(
        {
            "API_TITLE": "Lute",
            "API_VERSION": API_VERSION,
            "OPENAPI_VERSION": "3.0.3",
            "OPENAPI_URL_PREFIX": API_V1_PREFIX,
            "OPENAPI_JSON_PATH": "openapi.json",
            "API_SPEC_OPTIONS": {
                "servers": [{"url": API_V1_PREFIX}],
                "info": {
                    "description": (
                        "Lute (Learning Using Texts) api. "
                        "Errors are application/problem+json (RFC 9457). "
                        "Versioning, compatibility and deprecation rules: "
                        "docs/api.md in https://github.com/LuteOrg/lute-v3."
                    )
                },
            },
        }
    )
    if app.config.get("ENV") == "dev":
        app.config["OPENAPI_SWAGGER_UI_PATH"] = "docs"
        app.config[
            "OPENAPI_SWAGGER_UI_URL"
        ] = "https://cdn.jsdelivr.net/npm/swagger-ui-dist/"


def _reject_cross_site_writes():
    """
    Keep other sites from changing data through the api.

    The api is same-origin only: frontends reach it through a proxy,
    and it sends no CORS headers, so browsers don't let other sites
    read its responses.  But browsers send some cross-site requests
    without asking first (form posts, multipart uploads), so writes
    from other sites are rejected using the Sec-Fetch-Site header,
    which browsers always set.  Non-browser clients don't send it and
    are not affected.
    """
    if request.method in _SAFE_METHODS or not is_api_request():
        return None
    if request.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none"):
        return None
    return problem_response(
        403, "Cross-site requests can't change data through the api."
    )


def init_api(app):
    "Add the api to the app."
    _configure(app)
    app.url_map.converters["id"] = IdConverter
    ma_plugin = MarshmallowPlugin(schema_name_resolver=_schema_name)
    api = LuteApi(
        app,
        spec_kwargs={
            "flask_plugin": _ApiFlaskPlugin(),
            "marshmallow_plugin": ma_plugin,
        },
    )
    ma_plugin.converter.add_attribute_function(_nullable_ref)
    ma_plugin.converter.add_attribute_function(_dict_length)
    api.register_converter(IdConverter, _id_param_schema)
    for blp in _blueprints():
        api.register_blueprint(blp)
    app.add_url_rule(
        f"{API_ROOT}/versions", "api_versions", get_versions, methods=["GET"]
    )
    app.before_request(_reject_cross_site_writes)
    app.after_request(add_version_header)
    return api
