"Book schemas."

from flask_smorest.fields import Upload
from marshmallow import fields, validate

from lute.book.forms import ALLOWED_AUDIO_EXTENSIONS
from lute.api.filters import TEXT_MODES
from lute.api.schemas.common import (
    NOT_BLANK,
    InSchema,
    JsonInSchema,
    LocalDateTime,
    OutSchema,
    count_field,
    id_field,
    page_of,
    status_field,
    text_direction_field,
)

SHELVES = ["active", "archived", "all"]
SPLIT_BY = ["paragraphs", "sentences"]
SORT_FIELDS = [
    "title",
    "languageName",
    "tags",
    "wordCount",
    "pageCount",
    "unknownPercent",
    "lastRead",
]
SORTS = [f"{f}:{d}" for f in SORT_FIELDS for d in ("asc", "desc")]

# Big enough for any library, small enough that offsets fit in SQLite.
MAX_PAGE = 1_000_000
MAX_PAGE_SIZE = 500


def _text_mode_field():
    return fields.String(
        load_default="contains",
        validate=validate.OneOf(TEXT_MODES),
        metadata={"description": "How the filter value is matched."},
    )


## Lists


class BookListArgsIn(InSchema):
    "Query parameters of the book list."

    shelf = fields.String(load_default="active", validate=validate.OneOf(SHELVES))
    page = fields.Integer(
        load_default=1,
        validate=validate.Range(min=1, max=MAX_PAGE),
        metadata={"description": "Ignored without pageSize."},
    )
    page_size = fields.Integer(
        validate=validate.Range(min=1, max=MAX_PAGE_SIZE),
        metadata={"description": "Omit for all the books."},
    )
    sort = fields.List(
        fields.String(validate=validate.OneOf(SORTS)),
        load_default=list,
        metadata={
            "description": "field:direction, repeated for secondary sorts.  "
            "Ties are broken by id."
        },
    )
    q = fields.String(
        metadata={"description": "Text in the title, language name or a tag."}
    )
    title = fields.String()
    title_mode = _text_mode_field()
    tags = fields.String(metadata={"description": "Books with a matching tag."})
    tags_mode = _text_mode_field()
    language_id = id_field()
    word_count_min = count_field()
    word_count_max = count_field()
    unknown_percent_min = fields.Integer(validate=validate.Range(min=0, max=100))
    unknown_percent_max = fields.Integer(validate=validate.Range(min=0, max=100))
    last_read_from = fields.Date(metadata={"description": "Inclusive."})
    last_read_to = fields.Date(metadata={"description": "Inclusive."})
    ids = fields.List(
        id_field(),
        metadata={
            "description": "Only these books.  Combined with the other filters: "
            "use shelf=all to get them wherever they are."
        },
    )


class BookListItemOut(OutSchema):
    "A book in the book list."

    id = fields.Integer()
    title = fields.String()
    language_id = fields.Integer()
    language_name = fields.String()
    text_direction = text_direction_field()
    source_uri = fields.String(allow_none=True)
    audio_filename = fields.String(allow_none=True)
    word_count = fields.Integer()
    page_count = fields.Integer()
    current_page = fields.Integer()
    tags = fields.List(fields.String())
    archived = fields.Boolean()
    completed = fields.Boolean(metadata={"description": "The last page was read."})
    unknown_percent = fields.Integer(
        allow_none=True,
        metadata={"description": "Null until the book's stats are calculated."},
    )
    last_read = LocalDateTime(allow_none=True)


class BookPageOut(page_of(BookListItemOut)):
    "One page of the book list, with the shelf sizes."

    active_count = fields.Integer()
    archived_count = fields.Integer()


## A book


class BookAudioOut(OutSchema):
    "A book's audio."

    filename = fields.String()
    position = fields.Float(metadata={"description": "Seconds."})
    bookmarks = fields.List(fields.Float(), metadata={"description": "Seconds."})


class BookOut(OutSchema):
    "A book."

    id = fields.Integer()
    title = fields.String()
    language_id = fields.Integer()
    language_name = fields.String()
    text_direction = text_direction_field()
    source_uri = fields.String(allow_none=True)
    page_count = fields.Integer()
    current_page = fields.Integer()
    tags = fields.List(fields.String())
    archived = fields.Boolean()
    audio = fields.Nested(BookAudioOut, allow_none=True)


class BookCreateIn(InSchema):
    "A new book."

    title = fields.String(required=True, validate=validate.Length(min=1, max=255))
    text = fields.String(required=True, validate=validate.Length(min=1))
    language_id = id_field(required=True)
    source_uri = fields.String(validate=validate.Length(max=1000))
    tags = fields.List(fields.String(validate=validate.Length(min=1)))
    words_per_page = fields.Integer(
        load_default=250, validate=validate.Range(min=1, max=1500)
    )
    split_by = fields.String(
        load_default="paragraphs", validate=validate.OneOf(SPLIT_BY)
    )
    audio_file = Upload(
        metadata={"description": f"One of: {', '.join(ALLOWED_AUDIO_EXTENSIONS)}."}
    )


class AudioFileIn(InSchema):
    "An audio file."

    audio_file = Upload(
        required=True,
        metadata={"description": f"One of: {', '.join(ALLOWED_AUDIO_EXTENSIONS)}."},
    )


class BookUpdateIn(JsonInSchema):
    "Changes to a book; absent fields are unchanged."

    title = fields.String(validate=validate.Length(min=1, max=255))
    source_uri = fields.String(allow_none=True, validate=validate.Length(max=1000))
    tags = fields.List(fields.String(validate=validate.Length(min=1)))
    archived = fields.Boolean()
    audio_position = fields.Float(
        validate=validate.Range(min=0), metadata={"description": "Seconds."}
    )
    audio_bookmarks = fields.List(
        fields.Float(validate=validate.Range(min=0)),
        metadata={"description": "Seconds."},
    )


## Pages


class WordOut(OutSchema):
    "The term of a text item that is a word."

    id = fields.Integer(
        allow_none=True, metadata={"description": "Null if not saved yet."}
    )
    status = status_field()
    language_id = fields.Integer()


class TextItemOut(OutSchema):
    "A word, a multiword term, or the text between them."

    id = fields.String(metadata={"description": "Unique in the page."})
    display_text = fields.String()
    text = fields.String()
    paragraph_id = fields.Integer()
    sentence_id = fields.Integer()
    order = fields.Integer()
    is_overlapped = fields.Boolean()
    is_sentence_start = fields.Boolean()
    is_sentence_end = fields.Boolean()
    word = fields.Nested(
        WordOut, allow_none=True, metadata={"description": "Null if not a word."}
    )


class PageOut(OutSchema):
    "A page of a book, as paragraphs of sentences of text items."

    page_num = fields.Integer()
    text = fields.String()
    paragraphs = fields.List(fields.List(fields.List(fields.Nested(TextItemOut))))


def _page_text_field(**kwargs):
    return fields.String(validate=[validate.Length(min=1), NOT_BLANK], **kwargs)


class PageUpdateIn(JsonInSchema):
    "A page's new text."

    text = _page_text_field(required=True)


class PageCreateIn(JsonInSchema):
    "A new page."

    page_num = fields.Integer(
        required=True,
        validate=validate.Range(min=1, max=MAX_PAGE),
        metadata={
            "description": "The new page's number: the pages from it on move up "
            "one.  At most the page count + 1."
        },
    )
    text = _page_text_field(required=True)


class MarkPageReadIn(JsonInSchema):
    "Marking a page as read."

    mark_rest_as_known = fields.Boolean(
        load_default=False,
        metadata={"description": "Set the page's unknown terms to well known."},
    )


class StatusCountOut(OutSchema):
    "Number of distinct terms with a status, in a sample of the book's pages."

    status = status_field(
        metadata={"description": "Ignored terms (98) are counted as well known."}
    )
    word_count = fields.Integer()
    percentage = fields.Float()


## Import


class ImportUrlIn(JsonInSchema):
    "A web page to import."

    url = fields.Url(
        required=True,
        schemes={"http", "https"},
        metadata={"format": "uri", "pattern": "^https?://"},
    )


class ImportedBookOut(OutSchema):
    "Book fields taken from a web page."

    title = fields.String()
    source_uri = fields.String()
    text = fields.String()


class ImportFileIn(InSchema):
    "A file to take a book's text from."

    file = Upload(
        required=True, metadata={"description": ".txt, .epub, .pdf, .srt or .vtt."}
    )


class ImportedTextOut(OutSchema):
    "Text taken from a file."

    text = fields.String()
    notice = fields.String(
        allow_none=True,
        metadata={"description": "Something to show the user, e.g. for pdfs."},
    )
