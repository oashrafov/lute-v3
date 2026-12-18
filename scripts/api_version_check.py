"""
Check the api version in openapi.json against an earlier openapi.json:

    python -m scripts.api_version_check BASE_SPEC HEAD_SPEC

When the contract (servers, paths, components) changed, info.version
(API_VERSION in lute/api/versions.py) must be greater, with the same
major: minor for additions, patch for changes that don't change what
clients can send or get (descriptions, fixes).  Breaking changes are
checked separately, with oasdiff (see .github/workflows/api.yml).

While the api is a draft (API_DRAFT), problems are only reported.
"""

import json
import sys

from lute.api.versions import API_DRAFT

_CONTRACT_KEYS = ("servers", "paths", "components")


def _version(spec):
    return tuple(int(part) for part in spec["info"]["version"].split("."))


def problems(base, head):
    "What's wrong with head's version, given base: a list of messages."
    base_version, head_version = _version(base), _version(head)
    shown = f"{base['info']['version']} -> {head['info']['version']}"
    ret = []
    if head_version[0] != base_version[0]:
        ret.append(
            f"The major changed ({shown}). openapi.json is the "
            f"v{base_version[0]} contract: a new major is a new document "
            "served at its own base path, next to this one."
        )
    elif head_version < base_version:
        ret.append(f"The version went down ({shown}).")
    changed = any(base.get(k) != head.get(k) for k in _CONTRACT_KEYS)
    if changed and head_version <= base_version:
        ret.append(
            f"The contract changed but the version didn't ({shown}). Bump "
            "API_VERSION in lute/api/versions.py: the minor for additions, "
            "the patch for changes that don't change what clients can "
            "send or get."
        )
    return ret


def main(base_path, head_path):
    "Exit code: 1 if there are problems and the api isn't a draft."
    with open(base_path, encoding="utf-8") as f:
        base = json.load(f)
    with open(head_path, encoding="utf-8") as f:
        head = json.load(f)
    found = problems(base, head)
    for message in found:
        print(("warning: " if API_DRAFT else "error: ") + message)
    if found and API_DRAFT:
        print("The api is a draft (API_DRAFT), so this doesn't fail.")
    if not found:
        print(f"api version ok: {head['info']['version']}")
    return 1 if found and not API_DRAFT else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
