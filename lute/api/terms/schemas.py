"Term schemas."

from marshmallow import fields, validate

from lute.api.filters import TEXT_MODES
from lute.api.schemas.common import (
    USER_STATUSES,
    InSchema,
    JsonInSchema,
    LocalDateTime,
    OutSchema,
    id_field,
    page_of,
    status_field,
    text_direction_field,
)

SORT_FIELDS = [
    "text",
    "parents",
    "translation",
    "languageName",
    "status",
    "createdAt",
    "tags",
]
SORTS = [f"{f}:{d}" for f in SORT_FIELDS for d in ("asc", "desc")]

MAX_PAGE = 1_000_000
MAX_PAGE_SIZE = 500

# What Lute's parsing removes from a term's text: whitespace (as
# python's str.isspace), zero-width spaces and paragraph marks.  An
# explicit class, so that clients' regex engines agree.
_BLANK = (
    r"\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f"
    r"\u3000\u00b6"
)
_NOT_BLANK = validate.Regexp(f"^[{_BLANK}]*[^{_BLANK}]", error="Must not be blank.")


def _text_mode_field():
    return fields.String(
        load_default="contains",
        validate=validate.OneOf(TEXT_MODES),
        metadata={"description": "How the filter value is matched."},
    )


def _user_status_field(**kwargs):
    return fields.Integer(validate=validate.OneOf(USER_STATUSES), **kwargs)


## Lists


class TermFilterArgsIn(InSchema):
    "Filters and sorting of the term list."

    sort = fields.List(
        fields.String(validate=validate.OneOf(SORTS)),
        load_default=list,
        metadata={
            "description": "field:direction, repeated for secondary sorts.  "
            "Default: createdAt:desc.  Ties are broken by id."
        },
    )
    q = fields.String(
        metadata={
            "description": "Text in the term, a parent, the translation or the "
            "language name."
        }
    )
    text = fields.String()
    text_mode = _text_mode_field()
    parents = fields.String(metadata={"description": "Terms with a matching parent."})
    parents_mode = _text_mode_field()
    translation = fields.String()
    translation_mode = _text_mode_field()
    tags = fields.String(metadata={"description": "Terms with a matching tag."})
    tags_mode = _text_mode_field()
    language_id = id_field()
    status = fields.List(
        status_field(), metadata={"description": "Terms with any of these statuses."}
    )
    created_from = fields.Date(metadata={"description": "Inclusive, local date."})
    created_to = fields.Date(metadata={"description": "Inclusive, local date."})
    parents_only = fields.Boolean(
        load_default=False,
        metadata={"description": "Only terms that have no parent."},
    )
    ids = fields.List(
        id_field(),
        metadata={
            "description": "Only these terms and their parents.  Combined with "
            "the other filters."
        },
    )


class TermListArgsIn(TermFilterArgsIn):
    "Query parameters of the term list."

    page = fields.Integer(load_default=1, validate=validate.Range(min=1, max=MAX_PAGE))
    page_size = fields.Integer(
        load_default=25, validate=validate.Range(min=1, max=MAX_PAGE_SIZE)
    )


class TermListItemOut(OutSchema):
    "A term in the term list."

    id = fields.Integer()
    text = fields.String()
    language_id = fields.Integer()
    language_name = fields.String()
    text_direction = text_direction_field()
    parents = fields.List(fields.String())
    translation = fields.String()
    pronunciation = fields.String()
    status = status_field()
    tags = fields.List(fields.String())
    image_url = fields.String(allow_none=True)
    created_at = LocalDateTime()


TermPageOut = page_of(TermListItemOut)


## A term


class TermOut(OutSchema):
    "A term."

    id = fields.Integer(
        allow_none=True,
        metadata={"description": "Null for a term that isn't saved (see lookup)."},
    )
    language_id = fields.Integer()
    text = fields.String()
    status = status_field()
    translation = fields.String()
    pronunciation = fields.String()
    tags = fields.List(fields.String())
    parents = fields.List(fields.String())
    sync_status = fields.Boolean(
        metadata={"description": "Status follows the parent's (one parent only)."}
    )
    image = fields.String(
        allow_none=True,
        metadata={"description": "Filename in the language's user images."},
    )
    image_url = fields.String(allow_none=True)


class TermLookupArgsIn(InSchema):
    "A term by its text."

    language_id = id_field(required=True)
    text = fields.String(
        required=True, validate=[validate.Length(min=1, max=250), _NOT_BLANK]
    )


class _TermFieldsIn(JsonInSchema):
    "Fields set by the user."

    status = _user_status_field()
    translation = fields.String(allow_none=True, validate=validate.Length(max=500))
    pronunciation = fields.String(allow_none=True, validate=validate.Length(max=100))
    tags = fields.List(fields.String(validate=[validate.Length(min=1), _NOT_BLANK]))
    parents = fields.List(
        fields.String(validate=[validate.Length(min=1, max=250), _NOT_BLANK])
    )
    sync_status = fields.Boolean()
    image = fields.String(allow_none=True, validate=validate.Length(max=500))


class TermCreateIn(_TermFieldsIn):
    "A new term."

    language_id = id_field(required=True)
    text = fields.String(
        required=True, validate=[validate.Length(min=1, max=250), _NOT_BLANK]
    )


class TermUpdateIn(_TermFieldsIn):
    "Changes to a term; absent fields are unchanged."

    text = fields.String(
        validate=[validate.Length(min=1, max=250), _NOT_BLANK],
        metadata={"description": "Only the case of the text can change."},
    )


class StatusChangeIn(JsonInSchema):
    "The changes of a bulk update."

    status = status_field(
        required=True,
        metadata={"description": "0 makes the terms unknown again."},
    )


class BulkUpdateIn(JsonInSchema):
    "The same changes to many terms."

    ids = fields.List(id_field(), required=True, validate=validate.Length(min=1))
    changes = fields.Nested(StatusChangeIn, required=True)


## Lookups


class ReferenceOut(OutSchema):
    "A sentence using the term."

    sentence = fields.String(metadata={"description": "HTML, the term in <b>."})
    book_id = fields.Integer()
    book_title = fields.String()
    page_number = fields.Integer()
    sentence_id = fields.Integer()


class InflectionOut(OutSchema):
    "References of the term, its children or one of its parents."

    inflection = fields.String()
    references = fields.List(fields.Nested(ReferenceOut))


class ReferencesOut(OutSchema):
    "Sentences, in read pages, using a term and its family."

    text = fields.String()
    inflections = fields.List(
        fields.Nested(InflectionOut), metadata={"description": "Empty if none."}
    )


class TermSearchArgsIn(InSchema):
    "A search for terms."

    language_id = id_field(required=True)
    q = fields.String(required=True, validate=validate.Length(min=1, max=250))
    limit = fields.Integer(load_default=50, validate=validate.Range(min=1, max=200))


class TermMatchOut(OutSchema):
    "A term matching a search."

    id = fields.Integer()
    text = fields.String()
    translation = fields.String()
    status = status_field()


## Popup


class PopupTermOut(OutSchema):
    "A parent or component term in a popup."

    text = fields.String()
    translation = fields.String(metadata={"description": "<br /> for newlines."})
    pronunciation = fields.String()
    tags = fields.List(fields.String())


class PopupImageOut(OutSchema):
    "An image in a popup."

    url = fields.String()
    terms = fields.List(fields.String())


class TermPopupOut(OutSchema):
    "What to show when hovering a term."

    text = fields.String(metadata={"description": "The term, and its parents."})
    translation = fields.String(metadata={"description": "<br /> for newlines."})
    pronunciation = fields.String()
    tags = fields.List(fields.String())
    parents = fields.List(fields.Nested(PopupTermOut))
    components = fields.List(fields.Nested(PopupTermOut))
    images = fields.List(fields.Nested(PopupImageOut))


## Tags


class TermTagOut(OutSchema):
    "A term tag."

    id = fields.Integer()
    text = fields.String()
    comment = fields.String()
    term_count = fields.Integer()
