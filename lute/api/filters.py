"""
Building blocks for list filters.

Values are always bound parameters.  Column names come from the
code, never from the request.
"""

TEXT_MODES = ["contains", "startsWith", "endsWith", "equals"]


def escape_like(value):
    r"Escape LIKE wildcards, for use with ESCAPE '\'."
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def text_condition(column, value, mode="contains"):
    "column matches value (case-insensitive for ASCII, as LIKE is in SQLite)."
    e = escape_like(value)
    patterns = {
        "contains": f"%{e}%",
        "startsWith": f"{e}%",
        "endsWith": f"%{e}",
        "equals": e,
    }
    return column.like(patterns[mode], escape="\\")


def range_conditions(column, low=None, high=None):
    "column between low and high, inclusive; either bound may be None."
    conditions = []
    if low is not None:
        conditions.append(column >= low)
    if high is not None:
        conditions.append(column <= high)
    return conditions
