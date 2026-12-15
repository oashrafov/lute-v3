"""
Building blocks for list queries: counts, paging, sorting, and lists
concatenated into one column.
"""

from sqlalchemy import func, select
from sqlalchemy.sql.functions import count

from lute.db import db

# Separates values in concatenated lists; can't be typed in a tag or term.
LIST_SEPARATOR = "\x1f"


def count_rows(query):
    "Number of rows the query returns."
    return db.session.scalar(select(count()).select_from(query.subquery()))


def paginate(query, page, size):
    "The page of the query (pages start at 1), or all of it if size is None."
    if size is None:
        return query
    return query.limit(size).offset((page - 1) * size)


def sort_clauses(columns, sorts, tiebreak):
    "Order by clauses for 'field:direction' sorts of the columns, then tiebreak."
    clauses = []
    for s in sorts:
        field, direction = s.split(":")
        col = columns[field]
        clauses.append(col.desc() if direction == "desc" else col.asc())
    clauses.append(tiebreak)
    return clauses


def concat_list(column):
    "Aggregate: the column's values, concatenated (see split_list)."
    return func.group_concat(column, LIST_SEPARATOR)


def split_list(s):
    "The values of a concat_list column."
    return s.split(LIST_SEPARATOR) if s else []
