"""
The Lute JSON api, mounted at /api.

The api is described by an OpenAPI document generated from the
flask-smorest blueprints and their marshmallow schemas.  It is served
at /api/openapi.json and committed as openapi.json at the repo root
(see lute.api.spec).  Clients generate their types from it.
"""

from apispec.ext.marshmallow import MarshmallowPlugin
from apispec.ext.marshmallow.common import resolve_schema_cls
from flask import request
from flask_cors import CORS
from flask_smorest.spec.plugins import FlaskPlugin
from werkzeug.routing import IntegerConverter

from lute.api.errors import (
    API_PREFIX,
    LuteApi,
    is_api_request,
    problem_response,
)
from lute.api.schemas.common import SQLITE_MAX_INT
from lute.api.settings.routes import bp as settings_bp
from lute.api.languages.routes import bp as languages_bp
from lute.api.books.routes import bp as books_bp
from lute.api.terms.routes import bp as terms_bp, images_bp

# Version of the api contract.  Bump the major version on breaking changes.
API_VERSION = "1.0.0"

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
    "Document paths relative to the spec's /api server url."

    def path_helper(self, rule, operations, parameters, **kwargs):
        path = super().path_helper(rule, operations, parameters, **kwargs)
        if path.startswith(API_PREFIX + "/"):
            path = path[len(API_PREFIX) :]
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
    return [settings_bp, languages_bp, books_bp, terms_bp, images_bp]


def _configure(app):
    "flask-smorest configuration."
    app.config.update(
        {
            "API_TITLE": "Lute",
            "API_VERSION": API_VERSION,
            "OPENAPI_VERSION": "3.0.3",
            "OPENAPI_URL_PREFIX": API_PREFIX,
            "OPENAPI_JSON_PATH": "openapi.json",
            "API_SPEC_OPTIONS": {
                "servers": [{"url": API_PREFIX}],
                "info": {
                    "description": (
                        "Lute (Learning Using Texts) api. "
                        "Errors are application/problem+json (RFC 9457)."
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


def _init_cross_origin(app, allowed_origins):
    """
    Restrict cross-origin access to the api.

    CORS is only enabled for the given origins (e.g. a frontend dev
    server).

    Browsers send some cross-site requests without asking first (form
    posts, multipart uploads), so a CORS policy alone doesn't stop
    another site from changing data.  Writes from other sites are
    rejected using the Sec-Fetch-Site header, which browsers always
    set; non-browser clients don't send it and are not affected.
    """
    if allowed_origins:
        CORS(
            app,
            resources={f"{API_PREFIX}/*": {"origins": allowed_origins}},
            always_send=False,
        )

    @app.before_request
    def _reject_cross_site_writes():
        if request.method in _SAFE_METHODS or not is_api_request():
            return None
        if request.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none"):
            return None
        if request.headers.get("Origin") in allowed_origins:
            return None
        return problem_response(
            403, "Cross-site requests can't change data through the api."
        )


def init_api(app, cors_origins=None):
    """
    Add the api to the app.

    cors_origins: origins (e.g. "http://localhost:5173") allowed to
    call the api from another origin.
    """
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
    api.register_converter(IdConverter, _id_param_schema)
    for blp in _blueprints():
        api.register_blueprint(blp)
    _init_cross_origin(app, list(cors_origins or []))
    return api
