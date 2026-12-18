"""
Versions of the api.

The api has its own version, separate from Lute's: the version of the
contract (paths, parameters, schemas, status codes) that clients are
built against.  It follows semantic versioning (see docs/api.md):

- patch: docs and fixes that don't change the contract;
- minor: compatible additions (endpoints, optional inputs, response
  fields, enum values);
- major: anything else.  A new major gets a new base path (/api/v2)
  and is served alongside the old one for a while.

GET /api/versions is outside every major, so that a client can find
out what a Lute serves before it calls anything else.  Its shape must
never change incompatibly.
"""

from flask import jsonify, request

from lute import __version__

API_VERSION = "1.0.0"

# Until the api ships in a Lute release, v1 is a draft: it may still
# change incompatibly without a new major.  Set to False at that
# release; CI then fails on breaking changes (see docs/api.md).
API_DRAFT = True

API_V1_PREFIX = "/api/v1"

VERSION_HEADER = "Lute-API-Version"


def _served():
    "The majors this Lute serves, newest first."
    return [
        {
            "major": 1,
            "version": API_VERSION,
            "basePath": API_V1_PREFIX,
            "openapi": f"{API_V1_PREFIX}/openapi.json",
            "deprecated": False,
            "sunset": None,
        },
    ]


def get_versions():
    "GET /api/versions: Lute's version and the api majors it serves."
    return jsonify({"lute": __version__, "apis": _served()})


def add_version_header(response):
    """
    Lute-API-Version on responses under a major's base path: the full
    version of that major's contract.
    """
    path = request.path
    for served in _served():
        base = served["basePath"]
        if path == base or path.startswith(base + "/"):
            response.headers[VERSION_HEADER] = served["version"]
            break
    return response
