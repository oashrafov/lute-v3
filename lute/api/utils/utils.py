"""
Helpers for the table (list) endpoints.

Every value that comes from the client is passed to the database as a
bound parameter.  Column names never come from the client: they are
looked up in whitelists defined by the callers.
"""

import json
from flask import abort


def parse_url_params(request):
    """
    Parse the table url params, aborting with 400 if they are malformed.
    """
    try:
        # Pagination
        start = int(request.args.get("start", 0))
        size = int(request.args.get("size", -1))
        # [{"id": "title", "value": "Book"}]
        filters = json.loads(request.args.get("filters", "[]"))
        # {"title": "contains"}
        filter_modes = json.loads(request.args.get("filterModes", "{}"))
        # [{"id": "WordCount", "desc": True}]
        sorting = json.loads(request.args.get("sorting", "[]"))
    except (TypeError, ValueError):
        abort(400, description="Malformed table parameters.")

    global_filter = request.args.get("globalFilter", "").strip()

    valid = (
        start >= 0
        and size >= -1
        and isinstance(filters, list)
        and all(isinstance(f, dict) for f in filters)
        and isinstance(filter_modes, dict)
        and isinstance(sorting, list)
        and all(isinstance(s, dict) for s in sorting)
    )
    if not valid:
        abort(400, description="Malformed table parameters.")

    return start, size, filters, filter_modes, global_filter, sorting


def escape_like(value):
    "Escape the LIKE wildcards in value; use with ESCAPE '\\'."
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SqlConditions:
    """
    WHERE conditions plus their bound parameters.

    Conditions are joined with AND.
    """

    def __init__(self):
        self.clauses = []
        self.params = {}

    def param(self, value):
        "Register a bound parameter, returning its placeholder."
        name = f"p{len(self.params)}"
        self.params[name] = value
        return f":{name}"

    def add(self, clause):
        "Add a condition (SQL built from placeholders and whitelisted columns)."
        self.clauses.append(f"({clause})")

    def where_sql(self):
        "The full WHERE clause, or empty string."
        if not self.clauses:
            return ""
        return "WHERE " + " AND ".join(self.clauses)


def add_filter(conds, mode, column, value, num=False):
    """
    Add a column filter to conds.

    column must come from a whitelist, never from the client.
    """
    if num:
        try:
            value = int(value)
        except (TypeError, ValueError):
            abort(400, description=f"Filter value must be a number: {value}")
        if mode == "equals":
            mode = "equalsNum"
    else:
        value = str(value)
        if mode == "equals":
            mode = "equalsStr"

    def like(pattern):
        return f"{column} LIKE {conds.param(pattern)} ESCAPE '\\'"

    esc = escape_like(str(value))
    builders = {
        "contains": lambda: like(f"%{esc}%"),
        "startsWith": lambda: like(f"{esc}%"),
        "endsWith": lambda: like(f"%{esc}"),
        "equalsStr": lambda: f"{column} = {conds.param(value)}",
        "equalsNum": lambda: f"{column} = {conds.param(value)}",
        "greaterThan": lambda: f"{column} > {conds.param(value)}",
        "lessThan": lambda: f"{column} < {conds.param(value)}",
        "notEquals": lambda: f"{column} != {conds.param(value)}",
    }
    if mode not in builders:
        abort(400, description=f"Unknown filter mode: {mode}")
    conds.add(builders[mode]())


def parse_id_list(raw, name):
    "Parse a json list of ints, aborting with 400 if it isn't one."
    try:
        ids = json.loads(raw)
    except (TypeError, ValueError):
        abort(400, description=f"{name} must be a json list of ids.")
    if not isinstance(ids, list) or not all(
        isinstance(i, int) and not isinstance(i, bool) for i in ids
    ):
        abort(400, description=f"{name} must be a json list of ids.")
    return ids


def in_clause(conds, ids):
    "Placeholder list for an IN clause; ids must be non-empty."
    return ", ".join(conds.param(i) for i in ids)


def order_by_sql(sorting, columns):
    """
    ORDER BY clause from the client's sorting spec.

    columns maps client field names to whitelisted SQL columns.
    """
    clauses = []
    for sort in sorting:
        field = sort.get("id")
        if field not in columns:
            abort(400, description=f"Unknown sort field: {field}")
        direction = "DESC" if sort.get("desc", False) else "ASC"
        clauses.append(f"{columns[field]} {direction} NULLS LAST")
    if not clauses:
        return ""
    return " ORDER BY " + ", ".join(clauses)
