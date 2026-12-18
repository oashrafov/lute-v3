"Book endpoints."

import os
import json
import tempfile

from flask import Response, current_app, send_file
from flask_smorest import abort

from lute.db import db
from lute.models.repositories import BookRepository, BookTagRepository
from lute.book.model import Book as BookDomain
from lute.book.service import (
    Service as BookService,
    BookImportException,
    FileTextExtraction,
)
from lute.book.forms import ALLOWED_AUDIO_EXTENSIONS
from lute.book.stats import Service as StatsService
from lute.read.service import Service as ReadService
from lute.read.render.service import Service as RenderService
from lute.term_parent_map.service import Service as TermParentMapService
from lute.api.blueprint import api_blueprint
from lute.api.languages.routes import get_language_or_404
from lute.api.schemas.common import text_direction
from lute.api.books.queries import book_page
from lute.api.books.schemas import (
    AudioFileIn,
    BookCreateIn,
    BookListArgsIn,
    BookOut,
    BookPageOut,
    BookUpdateIn,
    ImportedBookOut,
    ImportedTextOut,
    ImportFileIn,
    ImportUrlIn,
    MarkPageReadIn,
    PageCreateIn,
    PageOut,
    PageUpdateIn,
    StatusCountOut,
)

bp = api_blueprint("Books", __name__, url_prefix="/books")

_BINARY = {"type": "string", "format": "binary"}


## Helpers


def get_book_or_404(book_id):
    "The book, or abort with 404."
    book = BookRepository(db.session).find(book_id)
    if book is None:
        abort(404, message=f"No book with id {book_id}.")
    return book


def _text_or_404(book, page_num):
    "The book's page, or abort with 404."
    if page_num > book.page_count:
        abort(404, message=f"Book {book.id} has {book.page_count} pages.")
    return book.texts[page_num - 1]


def _supported_or_409(book):
    if not book.is_supported:
        abort(409, message=f"The {book.language.parser_type} parser isn't available.")


def _current_page(book):
    "Page number of the book's current text, or 1."
    if book.current_tx_id:
        for text in book.texts:
            if text.id == book.current_tx_id:
                return text.order
    return 1


def _bookmarks(raw):
    "Audio bookmarks are stored as 'seconds;seconds;...'."
    ret = []
    for s in (raw or "").split(";"):
        try:
            ret.append(float(s))
        except ValueError:
            pass
    return ret


def book_detail(book):
    "BookOut data for a book model."
    audio = None
    if book.audio_filename:
        audio = {
            "filename": book.audio_filename,
            "position": float(book.audio_current_pos or 0),
            "bookmarks": _bookmarks(book.audio_bookmarks),
        }
    return {
        "id": book.id,
        "title": book.title,
        "language_id": book.language_id,
        "language_name": book.language.name,
        "text_direction": text_direction(book.language),
        "source_uri": book.source_uri or None,
        "page_count": book.page_count,
        "current_page": _current_page(book),
        "tags": sorted(t.text for t in book.book_tags),
        "archived": bool(book.archived),
        "audio": audio,
    }


def _clear_audio(book):
    "Remove the book's audio file name, position and bookmarks."
    book.audio_filename = None
    book.audio_current_pos = None
    book.audio_bookmarks = None


def _check_audio_file(audio_file):
    "Abort with 422 unless the upload is a supported audio file."
    _, ext = os.path.splitext(audio_file.filename or "")
    if ext.lower().lstrip(".") not in ALLOWED_AUDIO_EXTENSIONS:
        message = f"Must be one of: {', '.join(ALLOWED_AUDIO_EXTENSIONS)}."
        abort(422, errors={"multipart": {"audioFile": [message]}})


def _text_item(ti):
    word = None
    if ti.is_word:
        word = {"id": ti.wo_id, "status": ti.wo_status or 0, "language_id": ti.lang_id}
    return {
        "id": ti.span_id,
        "display_text": ti.html_display_text,
        "text": ti.text,
        "paragraph_id": ti.paragraph_number,
        "sentence_id": ti.sentence_number,
        "order": ti.index,
        "is_overlapped": ti.is_overlapped,
        "is_sentence_start": ti.is_sentence_start,
        "is_sentence_end": ti.is_sentence_end,
        "word": word,
    }


def _page(text, paragraphs):
    return {
        "page_num": text.order,
        "text": text.text,
        "paragraphs": [
            [[_text_item(ti) for ti in sentence] for sentence in paragraph]
            for paragraph in paragraphs
        ],
    }


## Books


@bp.route("", methods=["GET"])
@bp.arguments(BookListArgsIn, location="query")
@bp.response(200, BookPageOut)
def list_books(args):
    "Books on a shelf, filtered, sorted and paged."
    return book_page(args)


@bp.route("", methods=["POST"])
@bp.arguments(BookCreateIn, location="multipart")
@bp.response(201, BookOut)
@bp.alt_response(404, response="NOT_FOUND")
def create_book(form):
    "Add a book; its text is split into pages."
    get_language_or_404(form["language_id"])

    book = BookDomain()
    book.title = form["title"]
    book.text = form["text"]
    book.language_id = form["language_id"]
    book.source_uri = form.get("source_uri")
    book.book_tags = form.get("tags", [])
    book.threshold_page_tokens = form["words_per_page"]
    book.split_by = form["split_by"]

    audio_file = form.get("audio_file")
    if audio_file is not None:
        _check_audio_file(audio_file)
        book.audio_stream = audio_file.stream
        book.audio_stream_filename = audio_file.filename

    try:
        dbbook = BookService().import_book(book, db.session)
    except BookImportException as e:
        abort(422, message=e.message)
    return book_detail(dbbook)


@bp.route("/<id:bookId>", methods=["GET"])
@bp.response(200, BookOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_book(book_id):
    "A book."
    return book_detail(get_book_or_404(book_id))


@bp.route("/<id:bookId>", methods=["PATCH"])
@bp.arguments(BookUpdateIn, required=False)
@bp.response(200, BookOut)
@bp.alt_response(404, response="NOT_FOUND")
def update_book(changes, book_id):
    "Change a book's details, shelf or audio position."
    book = get_book_or_404(book_id)
    if "title" in changes:
        book.title = changes["title"]
    if "source_uri" in changes:
        book.source_uri = changes["source_uri"]
    if "tags" in changes:
        repo = BookTagRepository(db.session)
        book.remove_all_book_tags()
        for tag in changes["tags"]:
            book.add_book_tag(repo.find_or_create_by_text(tag))
    if "archived" in changes:
        book.archived = changes["archived"]
    if "audio_position" in changes:
        book.audio_current_pos = changes["audio_position"]
    if "audio_bookmarks" in changes:
        book.audio_bookmarks = ";".join(str(b) for b in changes["audio_bookmarks"])
    db.session.add(book)
    db.session.commit()
    return book_detail(book)


@bp.route("/<id:bookId>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_book(book_id):
    "Delete a book."
    db.session.delete(get_book_or_404(book_id))
    db.session.commit()


@bp.route("/<id:bookId>/stats", methods=["GET"])
@bp.response(200, StatusCountOut(many=True))
@bp.alt_response(404, response="NOT_FOUND")
def get_book_stats(book_id):
    "Term status distribution, calculated from a sample of pages."
    book = get_book_or_404(book_id)
    stats = StatsService(db.session).get_stats(book)
    counts = {int(k): v for k, v in json.loads(stats.status_distribution).items()}
    counts[99] = counts.get(99, 0) + counts.pop(98, 0)
    total = sum(counts.values())
    if total == 0:
        return []
    return [
        {"status": status, "word_count": n, "percentage": n / total * 100}
        for status, n in sorted(counts.items())
    ]


@bp.route("/<id:bookId>/unknown-terms", methods=["GET"])
@bp.response(200, {"type": "string"}, content_type="text/plain")
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def export_unknown_terms(book_id):
    "The book's words that aren't saved terms, lowercase, sorted, one per line."
    book = get_book_or_404(book_id)
    _supported_or_409(book)
    temppath = current_app.env_config.temppath
    os.makedirs(temppath, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=temppath, suffix=".txt", delete=False) as f:
        pass
    try:
        TermParentMapService(db.session).export_unknown_terms(book, f.name)
        with open(f.name, encoding="utf-8") as exported:
            content = exported.read()
    finally:
        os.remove(f.name)
    return Response(
        content,
        mimetype="text/plain",
        headers={"Content-Disposition": "attachment; filename=unknown_terms.txt"},
    )


## Audio


@bp.route("/<id:bookId>/audio", methods=["GET"])
@bp.response(200, _BINARY, content_type="audio/*")
@bp.alt_response(404, response="NOT_FOUND")
def get_audio(book_id):
    "The book's audio file (supports range requests)."
    book = get_book_or_404(book_id)
    if not book.audio_filename:
        abort(404, message=f"Book {book_id} has no audio.")
    path = os.path.join(current_app.env_config.useraudiopath, book.audio_filename)
    if not os.path.isfile(path):
        abort(404, message=f"Audio file {book.audio_filename} not found.")
    return send_file(path, conditional=True, max_age=0)


@bp.route("/<id:bookId>/audio", methods=["PUT"])
@bp.arguments(AudioFileIn, location="multipart")
@bp.response(200, BookOut)
@bp.alt_response(404, response="NOT_FOUND")
def put_audio(files, book_id):
    "Replace the book's audio; resets the position and bookmarks."
    book = get_book_or_404(book_id)
    audio_file = files["audio_file"]
    _check_audio_file(audio_file)
    filename = BookService().save_audio_file(audio_file)
    _clear_audio(book)
    book.audio_filename = filename
    db.session.add(book)
    db.session.commit()
    return book_detail(book)


@bp.route("/<id:bookId>/audio", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def delete_audio(book_id):
    "Remove the audio from the book (the file is kept)."
    book = get_book_or_404(book_id)
    _clear_audio(book)
    db.session.add(book)
    db.session.commit()


## Pages


def _rendered_page(book, text):
    paragraphs = RenderService(db.session).get_paragraphs(text.text, book.language)
    return _page(text, paragraphs)


@bp.route("/<id:bookId>/pages", methods=["POST"])
@bp.arguments(PageCreateIn)
@bp.response(201, PageOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def create_page(args, book_id):
    "Add a page; the pages from its number on move up one."
    book = get_book_or_404(book_id)
    page_num = args["page_num"]
    if page_num > book.page_count + 1:
        message = f"Must be at most {book.page_count + 1}."
        abort(422, errors={"json": {"pageNum": [message]}})
    _supported_or_409(book)
    if page_num <= book.page_count:
        text = book.add_page_before(page_num)
    else:
        text = book.add_page_after(book.page_count)
    # The text is parsed with its book's language, so set the book first.
    text.book = book
    text.text = args["text"]
    db.session.add(book)
    db.session.commit()
    # Reload the pages in order.
    db.session.expire(book, ["texts"])
    StatsService(db.session).mark_stale(book)
    return _rendered_page(book, text)


@bp.route("/<id:bookId>/pages/<id:pageNum>", methods=["GET"])
@bp.response(200, PageOut)
@bp.alt_response(404, response="NOT_FOUND")
def get_page(book_id, page_num):
    "A page, without changing anything (see open)."
    book = get_book_or_404(book_id)
    return _rendered_page(book, _text_or_404(book, page_num))


@bp.route("/<id:bookId>/pages/<id:pageNum>", methods=["PATCH"])
@bp.arguments(PageUpdateIn)
@bp.response(200, PageOut)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def update_page(args, book_id, page_num):
    "Change a page's text."
    book = get_book_or_404(book_id)
    text = _text_or_404(book, page_num)
    _supported_or_409(book)
    text.text = args["text"]
    db.session.add(text)
    db.session.commit()
    StatsService(db.session).mark_stale(book)
    return _rendered_page(book, text)


@bp.route("/<id:bookId>/pages/<id:pageNum>", methods=["DELETE"])
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
@bp.alt_response(409, response="CONFLICT")
def delete_page(book_id, page_num):
    "Delete a page; the pages after it move down one."
    book = get_book_or_404(book_id)
    _text_or_404(book, page_num)
    if book.page_count == 1:
        abort(409, message="A book needs at least one page.")
    book.remove_page(page_num)
    db.session.add(book)
    db.session.commit()
    StatsService(db.session).mark_stale(book)


@bp.route("/<id:bookId>/pages/<id:pageNum>/open", methods=["POST"])
@bp.response(200, PageOut)
@bp.alt_response(404, response="NOT_FOUND")
def open_page(book_id, page_num):
    """
    Start reading a page.

    Makes it the book's current page, records when it was opened, and
    saves its new words as unknown (status 0) terms.
    """
    book = get_book_or_404(book_id)
    text = _text_or_404(book, page_num)
    paragraphs = ReadService(db.session).start_reading(book, page_num)
    return _page(text, paragraphs)


@bp.route("/<id:bookId>/pages/<id:pageNum>/read", methods=["POST"])
@bp.arguments(MarkPageReadIn, required=False)
@bp.response(204)
@bp.alt_response(404, response="NOT_FOUND")
def mark_page_read(args, book_id, page_num):
    "Mark a page as read."
    book = get_book_or_404(book_id)
    _text_or_404(book, page_num)
    ReadService(db.session).mark_page_read(
        book_id, page_num, args["mark_rest_as_known"]
    )
    if args["mark_rest_as_known"]:
        # The new known terms change the stats of the language's books.
        StatsService(db.session).mark_language_stale(book.language_id)


## Import


@bp.route("/import/url", methods=["POST"])
@bp.arguments(ImportUrlIn)
@bp.response(200, ImportedBookOut)
def import_url(args):
    "Title and text of a web page, for a new book."
    try:
        b = BookService().book_data_from_url(args["url"])
    except BookImportException as e:
        abort(422, message=e.message)
    return {"title": b.title, "source_uri": b.source_uri, "text": b.text}


@bp.route("/import/file", methods=["POST"])
@bp.arguments(ImportFileIn, location="multipart")
@bp.response(200, ImportedTextOut)
def import_file(files):
    "Text of a file, for a new book."
    f = files["file"]
    fte = FileTextExtraction()
    filename = f.filename or ""
    try:
        text = fte.extract_text(filename, f.stream)
    except BookImportException as e:
        abort(422, errors={"multipart": {"file": [e.message]}})
    except ValueError as e:
        abort(422, errors={"multipart": {"file": [str(e)]}})
    notice = fte.import_notice(filename)
    return {"text": text, "notice": " ".join(notice.split()) if notice else None}
