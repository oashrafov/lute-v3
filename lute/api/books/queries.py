"Book list query."

from datetime import datetime, time

from sqlalchemy import and_, func, or_, select
from sqlalchemy.sql import functions as sqlf

from lute.db import db
from lute.models.book import Book, BookStats, BookTag, Text, booktags
from lute.models.language import Language
from lute.parse.registry import supported_parser_types
from lute.api.filters import range_conditions, text_condition

# Separates tags in the concatenated tag list; can't be typed in a tag.
_TAG_SEPARATOR = "\x1f"

_texts = Text.__table__
_tags = BookTag.__table__


def _page_stats():
    "Per book: page count, word count, last opened, last page number."
    return (
        select(
            _texts.c.TxBkID.label("book_id"),
            sqlf.count(_texts.c.TxID).label("page_count"),
            sqlf.sum(_texts.c.TxWordCount).label("word_count"),
            sqlf.max(_texts.c.TxStartDate).label("last_read"),
            sqlf.max(_texts.c.TxOrder).label("last_page"),
        )
        .group_by(_texts.c.TxBkID)
        .subquery("page_stats")
    )


def _tag_lists():
    "Per book: its tags, concatenated."
    return (
        select(
            booktags.c.BtBkID.label("book_id"),
            func.group_concat(_tags.c.T2Text, _TAG_SEPARATOR).label("tags"),
        )
        .select_from(booktags.join(_tags, _tags.c.T2ID == booktags.c.BtT2ID))
        .group_by(booktags.c.BtBkID)
        .subquery("tag_lists")
    )


def _has_tag(value, mode):
    "The book has a tag matching value."
    return (
        select(booktags.c.BtBkID)
        .select_from(booktags.join(_tags, _tags.c.T2ID == booktags.c.BtT2ID))
        .where(
            booktags.c.BtBkID == Book.id, text_condition(_tags.c.T2Text, value, mode)
        )
        .exists()
    )


class BookListQuery:
    "The book list, with whitelisted filters and sorts."

    def __init__(self):
        pages = _page_stats()
        tag_lists = _tag_lists()
        current = _texts.alias("current_text")
        last_page_read = (
            select(_texts.c.TxID)
            .where(
                _texts.c.TxBkID == Book.id,
                _texts.c.TxOrder == pages.c.last_page,
                _texts.c.TxReadDate.is_not(None),
            )
            .exists()
        )

        self.columns = {
            "title": Book.title,
            "languageName": Language.name,
            "tags": tag_lists.c.tags,
            "wordCount": sqlf.coalesce(pages.c.word_count, 0),
            "pageCount": pages.c.page_count,
            "unknownPercent": BookStats.unknownpercent,
            "lastRead": pages.c.last_read,
        }
        c = self.columns
        self.base = (
            select(
                Book.id,
                Book.title,
                Book.language_id,
                Language.name.label("language_name"),
                Language.right_to_left,
                Book.source_uri,
                Book.audio_filename,
                Book.archived,
                c["wordCount"].label("word_count"),
                c["pageCount"].label("page_count"),
                sqlf.coalesce(current.c.TxOrder, 1).label("current_page"),
                c["lastRead"].label("last_read"),
                c["unknownPercent"].label("unknown_percent"),
                c["tags"].label("tags"),
                last_page_read.label("completed"),
            )
            .join(Language, Language.id == Book.language_id)
            .join(pages, pages.c.book_id == Book.id)
            .outerjoin(current, current.c.TxID == Book.current_tx_id)
            .outerjoin(BookStats, BookStats.BkID == Book.id)
            .outerjoin(tag_lists, tag_lists.c.book_id == Book.id)
            .where(Language.parser_type.in_(supported_parser_types()))
        )

    def conditions(self, args):
        "Where conditions for the list arguments."
        c = self.columns
        shelf = {
            "active": Book.archived.is_not(True),
            "archived": Book.archived.is_(True),
        }
        conds = []
        if args["shelf"] in shelf:
            conds.append(shelf[args["shelf"]])
        if args.get("q"):
            q = args["q"]
            conds.append(
                or_(
                    text_condition(Book.title, q),
                    text_condition(Language.name, q),
                    _has_tag(q, "contains"),
                )
            )
        if "title" in args:
            conds.append(text_condition(Book.title, args["title"], args["title_mode"]))
        if "tags" in args:
            conds.append(_has_tag(args["tags"], args["tags_mode"]))
        if "language_id" in args:
            conds.append(Book.language_id == args["language_id"])
        if "ids" in args:
            conds.append(Book.id.in_(args["ids"]))
        conds += range_conditions(
            c["wordCount"], args.get("word_count_min"), args.get("word_count_max")
        )
        conds += range_conditions(
            c["unknownPercent"],
            args.get("unknown_percent_min"),
            args.get("unknown_percent_max"),
        )
        conds += range_conditions(
            c["lastRead"],
            _start_of(args.get("last_read_from")),
            _end_of(args.get("last_read_to")),
        )
        return conds

    def order_by(self, sorts):
        "Order by clauses for the field:direction sorts, then id."
        clauses = []
        for s in sorts:
            field, direction = s.split(":")
            column = self.columns[field]
            clauses.append(column.desc() if direction == "desc" else column.asc())
        clauses.append(Book.id)
        return clauses


def _start_of(d):
    return None if d is None else datetime.combine(d, time.min)


def _end_of(d):
    return None if d is None else datetime.combine(d, time.max)


def _count(query):
    return db.session.scalar(select(sqlf.count()).select_from(query.subquery()))


def _row_to_item(row):
    return {
        "id": row.id,
        "title": row.title,
        "language_id": row.language_id,
        "language_name": row.language_name,
        "text_direction": "rtl" if row.right_to_left else "ltr",
        "source_uri": row.source_uri or None,
        "audio_filename": row.audio_filename or None,
        "word_count": row.word_count,
        "page_count": row.page_count,
        "current_page": row.current_page,
        "tags": sorted(row.tags.split(_TAG_SEPARATOR)) if row.tags else [],
        "archived": bool(row.archived),
        "completed": bool(row.completed),
        "unknown_percent": row.unknown_percent,
        "last_read": row.last_read,
    }


def book_page(args):
    "One page of the book list (all of it without a page size), and the counts."
    q = BookListQuery()
    filtered = q.base.where(and_(True, *q.conditions(args)))
    query = filtered.order_by(*q.order_by(args["sort"]))
    size = args.get("page_size")
    if size is not None:
        query = query.limit(size).offset((args["page"] - 1) * size)
    rows = db.session.execute(query).all()
    archived = q.base.where(Book.archived.is_(True))
    total_count = _count(q.base)
    archived_count = _count(archived)
    return {
        "data": [_row_to_item(r) for r in rows],
        "total_count": total_count,
        "filtered_count": _count(filtered),
        "active_count": total_count - archived_count,
        "archived_count": archived_count,
    }
