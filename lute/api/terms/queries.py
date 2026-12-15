"Term list query."

from datetime import datetime, time, timezone

from sqlalchemy import String, and_, column, func, or_, select, table
from sqlalchemy.sql import functions as sqlf

from lute.db import db
from lute.models.language import Language
from lute.models.term import TermImage, TermTag, wordparents, wordtags
from lute.parse.registry import supported_parser_types
from lute.api.filters import range_conditions, text_condition

# Separates values in concatenated lists; can't be typed in a term.
_SEPARATOR = "\x1f"

# WoCreated isn't mapped by the Term model.  It holds UTC times.
_words = table(
    "words",
    column("WoID"),
    column("WoLgID"),
    column("WoText"),
    column("WoTextLC"),
    column("WoStatus"),
    column("WoTranslation"),
    column("WoRomanization"),
    column("WoSyncStatus"),
    column("WoCreated", String),
)
_tags = TermTag.__table__
_images = TermImage.__table__


def image_url(language_id, image):
    "Url of a term image."
    return None if not image else f"/api/userimages/{language_id}/{image}"


def _parent_lists():
    "Per term: its parents' texts, concatenated."
    parent = _words.alias("parent")
    return (
        select(
            wordparents.c.WpWoID.label("term_id"),
            func.group_concat(parent.c.WoText, _SEPARATOR).label("parents"),
        )
        .select_from(
            wordparents.join(parent, parent.c.WoID == wordparents.c.WpParentWoID)
        )
        .group_by(wordparents.c.WpWoID)
        .subquery("parent_lists")
    )


def _tag_lists():
    "Per term: its tags, concatenated."
    return (
        select(
            wordtags.c.WtWoID.label("term_id"),
            func.group_concat(_tags.c.TgText, _SEPARATOR).label("tags"),
        )
        .select_from(wordtags.join(_tags, _tags.c.TgID == wordtags.c.WtTgID))
        .group_by(wordtags.c.WtWoID)
        .subquery("tag_lists")
    )


def _has_parent(value, mode):
    parent = _words.alias("p")
    return (
        select(wordparents.c.WpWoID)
        .select_from(
            wordparents.join(parent, parent.c.WoID == wordparents.c.WpParentWoID)
        )
        .where(
            wordparents.c.WpWoID == _words.c.WoID,
            text_condition(parent.c.WoText, value, mode),
        )
        .exists()
    )


def _has_tag(value, mode):
    return (
        select(wordtags.c.WtWoID)
        .select_from(wordtags.join(_tags, _tags.c.TgID == wordtags.c.WtTgID))
        .where(
            wordtags.c.WtWoID == _words.c.WoID,
            text_condition(_tags.c.TgText, value, mode),
        )
        .exists()
    )


def _utc(d, t):
    "The local date and time d t, as a UTC 'YYYY-MM-DD HH:MM:SS' string."
    if d is None:
        return None
    utc = datetime.combine(d, t).astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%d %H:%M:%S")


class TermListQuery:
    "The term list, with whitelisted filters and sorts."

    def __init__(self):
        parents = _parent_lists()
        tags = _tag_lists()
        first_image = (
            select(_images.c.WiSource)
            .where(_images.c.WiWoID == _words.c.WoID)
            .order_by(_images.c.WiID)
            .limit(1)
            .scalar_subquery()
        )
        self.columns = {
            "text": _words.c.WoTextLC,
            "parents": parents.c.parents,
            "translation": _words.c.WoTranslation,
            "languageName": Language.name,
            "status": _words.c.WoStatus,
            "createdAt": _words.c.WoCreated,
            "tags": tags.c.tags,
        }
        self.base = (
            select(
                _words.c.WoID.label("id"),
                _words.c.WoText.label("text"),
                _words.c.WoLgID.label("language_id"),
                Language.name.label("language_name"),
                Language.right_to_left,
                parents.c.parents,
                _words.c.WoTranslation.label("translation"),
                _words.c.WoRomanization.label("pronunciation"),
                _words.c.WoStatus.label("status"),
                _words.c.WoSyncStatus.label("sync_status"),
                tags.c.tags,
                first_image.label("image"),
                _words.c.WoCreated.label("created"),
            )
            .select_from(_words)
            .join(Language, Language.id == _words.c.WoLgID)
            .outerjoin(parents, parents.c.term_id == _words.c.WoID)
            .outerjoin(tags, tags.c.term_id == _words.c.WoID)
            .where(Language.parser_type.in_(supported_parser_types()))
        )

    def conditions(self, args):
        "Where conditions for the filter arguments."
        conds = []
        if args.get("q"):
            q = args["q"]
            conds.append(
                or_(
                    text_condition(_words.c.WoText, q),
                    text_condition(_words.c.WoTranslation, q),
                    text_condition(Language.name, q),
                    _has_parent(q, "contains"),
                )
            )
        if "text" in args:
            conds.append(
                text_condition(_words.c.WoText, args["text"], args["text_mode"])
            )
        if "translation" in args:
            conds.append(
                text_condition(
                    _words.c.WoTranslation,
                    args["translation"],
                    args["translation_mode"],
                )
            )
        if "parents" in args:
            conds.append(_has_parent(args["parents"], args["parents_mode"]))
        if "tags" in args:
            conds.append(_has_tag(args["tags"], args["tags_mode"]))
        if "language_id" in args:
            conds.append(_words.c.WoLgID == args["language_id"])
        if "status" in args:
            conds.append(_words.c.WoStatus.in_(args["status"]))
        if args["parents_only"]:
            conds.append(
                ~select(wordparents.c.WpWoID)
                .where(wordparents.c.WpWoID == _words.c.WoID)
                .exists()
            )
        if "ids" in args:
            ids = args["ids"]
            parents_of_ids = select(wordparents.c.WpParentWoID).where(
                wordparents.c.WpWoID.in_(ids)
            )
            conds.append(or_(_words.c.WoID.in_(ids), _words.c.WoID.in_(parents_of_ids)))
        conds += range_conditions(
            _words.c.WoCreated,
            _utc(args.get("created_from"), time.min),
            _utc(args.get("created_to"), time.max),
        )
        return conds

    def order_by(self, sorts):
        "Order by clauses for the field:direction sorts, then id."
        clauses = []
        for s in sorts or ["createdAt:desc"]:
            field, direction = s.split(":")
            column_ = self.columns[field]
            clauses.append(column_.desc() if direction == "desc" else column_.asc())
        clauses.append(_words.c.WoID)
        return clauses

    def filtered(self, args):
        "The sorted list, filtered."
        return self.base.where(and_(True, *self.conditions(args))).order_by(
            *self.order_by(args["sort"])
        )


def _split(s):
    return s.split(_SEPARATOR) if s else []


def _created_at(s):
    "WoCreated (UTC, 'YYYY-MM-DD HH:MM:SS') as an aware datetime."
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def row_to_item(row):
    "A list query row as TermListItemOut data."
    return {
        "id": row.id,
        "text": row.text,
        "language_id": row.language_id,
        "language_name": row.language_name,
        "text_direction": "rtl" if row.right_to_left else "ltr",
        "parents": sorted(_split(row.parents)),
        "translation": row.translation or "",
        "pronunciation": row.pronunciation or "",
        "status": row.status,
        "tags": sorted(_split(row.tags)),
        "image_url": image_url(row.language_id, row.image),
        "created_at": _created_at(row.created),
        "sync_status": bool(row.sync_status),
    }


def _count(query):
    return db.session.scalar(select(sqlf.count()).select_from(query.subquery()))


def term_page(args):
    "One page of the term list, and the counts."
    q = TermListQuery()
    filtered = q.filtered(args)
    size = args["page_size"]
    rows = db.session.execute(
        filtered.limit(size).offset((args["page"] - 1) * size)
    ).all()
    return {
        "data": [row_to_item(r) for r in rows],
        "total_count": _count(q.base),
        "filtered_count": _count(filtered.order_by(None)),
    }


def term_rows(args):
    "All rows of the filtered, sorted list."
    return [row_to_item(r) for r in db.session.execute(TermListQuery().filtered(args))]


def term_tags():
    "All term tags, with how many terms have each."
    counts = (
        select(wordtags.c.WtTgID.label("tag_id"), sqlf.count().label("n"))
        .group_by(wordtags.c.WtTgID)
        .subquery()
    )
    query = (
        select(
            _tags.c.TgID,
            _tags.c.TgText,
            _tags.c.TgComment,
            sqlf.coalesce(counts.c.n, 0).label("n"),
        )
        .outerjoin(counts, counts.c.tag_id == _tags.c.TgID)
        .order_by(_tags.c.TgText, _tags.c.TgID)
    )
    return [
        {
            "id": r.TgID,
            "text": r.TgText,
            "comment": r.TgComment or "",
            "term_count": r.n,
        }
        for r in db.session.execute(query)
    ]
