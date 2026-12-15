"Book endpoints"

import os
import json
from datetime import datetime

from flask import Blueprint, abort, send_file, current_app, request
from sqlalchemy import text as SQLText

from lute.db import db
from lute.models.book import Text, Book as BookModel
from lute.models.language import Language
from lute.models.repositories import BookRepository
from lute.book.model import Book, Repository
from lute.book.service import (
    Service as BookService,
    BookImportException,
    FileTextExtraction,
)
from lute.read.service import Service as ReadService
from lute.read.render.service import Service as RenderService
from lute.book.stats import Service as StatsService
from lute.utils.data_tables import supported_parser_type_criteria
from lute.api.utils.utils import (
    SqlConditions,
    add_filter,
    escape_like,
    in_clause,
    order_by_sql,
    parse_id_list,
    parse_url_params,
)
from lute.api.sql.book import books as base_sql


bp = Blueprint("api_books", __name__, url_prefix="/api/books")


@bp.route("/", methods=["GET", "POST"])
def books():
    "get books list or create a new book"
    if request.method == "POST":
        return create_book()

    return get_books()


def create_book():
    """
    create new book
    """
    data = _form_data()
    files_dict = request.files.to_dict()

    book = Book()

    try:
        book_service = BookService()

        book.title = data.get("title")
        book.text = data.get("text")
        book.language_id = _int_or_400(data.get("languageId"), "languageId")
        book.source_uri = data.get("source")
        book.book_tags = _form_tags()
        book.threshold_page_tokens = _int_or_400(
            data.get("wordsPerPage") or 250, "wordsPerPage"
        )
        book.split_by = data.get("splitBy") or "paragraphs"
        if not book.title or not book.text:
            abort(400, description="title and text are required.")
        if book.split_by not in ("paragraphs", "sentences"):
            abort(400, description="splitBy must be paragraphs or sentences.")
        if db.session.get(Language, book.language_id) is None:
            abort(400, description=f"No language with id {book.language_id}.")

        audio_file = files_dict.get("audioFile", None)
        if audio_file:
            if audio_file.filename is None:
                raise BookImportException("Must set audio name")
            new_name = book_service.unique_fname(audio_file.filename)
            fp = os.path.join(current_app.env_config.useraudiopath, new_name)
            with open(fp, mode="wb") as fcopy:  # Use "wb" to write in binary mode
                while chunk := audio_file.stream.read(
                    8192
                ):  # Read the stream in chunks (e.g., 8 KB)
                    fcopy.write(chunk)
            book.audio_filename = new_name

        repo = Repository(db.session)

        dbbook = repo.add(book)
        repo.commit()

        return {
            "id": dbbook.id,
            "title": dbbook.title,
            "languageId": dbbook.language.id,
        }, 201

    except BookImportException as e:
        abort(400, description=e.message)


def get_books():
    "Get all books applying filters and sorting"

    start, size, filters, filter_modes, global_filter, sorting = parse_url_params(
        request
    )

    conds = SqlConditions()
    conds.add(f"LgParserType in ({ supported_parser_type_criteria() })")
    shelf = request.args.get("shelf", "active")
    if shelf == "active":
        conds.add("BkArchived != TRUE")
    elif shelf == "archived":
        conds.add("BkArchived = TRUE")

    fields = {
        "title": {"num": False, "column": "BkTitle"},
        "languageName": {"num": False, "column": "LgName"},
        "tags": {"num": False, "column": "TagList"},
        "wordCount": {"num": True, "column": "WordCount"},
        "status": {"num": True, "column": "UnknownPercent"},
        "lastRead": {"num": False, "column": "LastOpenedDate"},
    }

    # Apply Filters
    for flt in filters:
        field = flt.get("id")
        if field not in fields:
            abort(400, description=f"Unknown filter field: {field}")
        value = str(flt.get("value", "")).strip()
        mode = filter_modes.get(field, "contains")
        add_filter(conds, mode, fields[field]["column"], value, fields[field]["num"])

    # Apply Global Filter
    if global_filter:
        pattern = conds.param(f"%{escape_like(global_filter)}%")
        clauses = [
            f"BkTitle LIKE {pattern} ESCAPE '\\'",
            f"LgName LIKE {pattern} ESCAPE '\\'",
        ]
        if global_filter.isdigit():
            num = conds.param(int(global_filter))
            clauses += [f"WordCount = {num}", f"UnknownPercent = {num}"]
        conds.add(" OR ".join(clauses))

    # Apply Sorting
    columns = {k: v["column"] for k, v in fields.items()}
    order_by = order_by_sql(sorting, columns)

    # Apply Pagination
    limit = ""
    if size != -1:
        limit = f" LIMIT {conds.param(size)} OFFSET {conds.param(start)}"

    where_sql = conds.where_sql()
    filtered = f"SELECT COUNT(*) FROM ({base_sql}) realbase {where_sql}"
    archived = """
                SELECT COUNT(*) AS ArchivedBookCount
                FROM books
                WHERE BkArchived = 1
                """
    total = """
            SELECT COUNT(*) AS TotalBookCount
            FROM books
            """

    filtered_count = db.session.execute(SQLText(filtered), conds.params).scalar()
    archived_count = db.session.execute(SQLText(archived)).scalar() or 0
    total_count = db.session.execute(SQLText(total)).scalar()
    active_count = total_count - archived_count

    final_query = f"SELECT * FROM ({base_sql}) realbase {where_sql} {order_by} {limit}"
    results = db.session.execute(SQLText(final_query), conds.params).fetchall()

    books_list = []
    for row in results:
        books_list.append(_book_row_to_dict(row))

    try:
        pinned = json.loads(request.args.get("pinned", '{"top": [], "bottom": []}'))
    except ValueError:
        abort(400, description="pinned must be json.")
    if not isinstance(pinned, dict):
        abort(400, description="pinned must be a json object.")
    pinned_ids = parse_id_list(
        json.dumps(pinned.get("top", []) + pinned.get("bottom", [])), "pinned"
    )
    pinned_books = _get_pinned_books(pinned_ids)

    books_list.extend(pinned_books)

    return {
        "data": books_list,
        "totalCount": total_count,
        "filteredCount": filtered_count,
        "activeCount": active_count,
        "archivedCount": archived_count,
    }


@bp.route("/<int:bookid>", methods=["GET"])
def get_book(bookid):
    "get book"

    book = _get_book_or_404(bookid)

    page_num = 1
    text = book.texts[0]
    if book.current_tx_id:
        text = db.session.get(Text, book.current_tx_id)
        page_num = text.order

    book_dict = {
        "id": book.id,
        "title": book.title,
        "source": book.source_uri or None,
        "pageCount": book.page_count,
        "currentPage": page_num,
        "languageId": book.language.id,
        "textDirection": "rtl" if book.language.right_to_left else "ltr",
        "audio": (
            {
                "id": book.id,
                "name": book.audio_filename,
                "position": (
                    float(book.audio_current_pos) if book.audio_current_pos else 0
                ),
                "bookmarks": (
                    [float(x) for x in book.audio_bookmarks.split(";")]
                    if book.audio_bookmarks
                    else []
                ),
            }
            if book.audio_filename
            else None
        ),
        # Sentence bookmarks are not implemented in the backend yet.
        "bookmarks": [],
    }

    return book_dict


@bp.route("/<int:bookid>", methods=["PATCH"])
def edit_book(bookid):
    "Edit a book"

    data = _form_data()

    action = data.get("action")
    if action in ("archive", "unarchive"):
        book = _get_book_or_404(bookid)
        book.archived = action == "archive"

        db.session.add(book)
        db.session.commit()
        archived_count = (
            db.session.query(BookModel).filter(BookModel.archived == 1).count()
        )

        response = {"id": book.id, "title": book.title}
        response["archivedCount"] = archived_count
        return response, 200

    if action == "edit":
        _get_book_or_404(bookid)
        repo = Repository(db.session)
        book = repo.load(bookid)

        if "title" in data:
            if not data["title"]:
                abort(400, description="title is required.")
            book.title = data["title"]
        if "source" in data:
            book.source_uri = data["source"]
        if "tags" in request.form:
            book.book_tags = _form_tags()

        audio_file = request.files.get("audioFile")
        if audio_file:
            book.audio_stream = audio_file.stream
            book.audio_stream_filename = audio_file.filename
            book.audio_bookmarks = None
            book.audio_current_pos = None

        svc = BookService()
        try:
            svc.import_book(book, db.session)
        except BookImportException as e:
            abort(400, description=e.message)

        return {"id": book.id, "title": book.title}, 200

    if action == "updateAudioData":
        book = _get_book_or_404(bookid)
        position = data.get("position")
        bookmarks = data.get("bookmarks")

        if position is not None:
            try:
                book.audio_current_pos = float(position)
            except ValueError:
                abort(400, description="position must be a number.")
        if bookmarks is not None:
            book.audio_bookmarks = bookmarks

        if position is not None or bookmarks is not None:
            db.session.add(book)
            db.session.commit()

        return {"id": book.id, "title": book.title}, 200

    if action == "markPageAsRead":
        book = _get_book_or_404(bookid)
        pagenum = _int_or_400(data.get("pageNum"), "pageNum")
        mark_rest_as_known = str(data.get("markRestAsKnown", "")).lower() == "true"

        service = ReadService(db.session)
        service.mark_page_read(bookid, pagenum, mark_rest_as_known)

        return {"id": book.id, "title": book.title}, 200

    abort(400, description=f"Unknown action: {action}")


@bp.route("/<int:bookid>", methods=["DELETE"])
def delete_book(bookid):
    "delete a book."

    b = _get_book_or_404(bookid)

    db.session.delete(b)
    db.session.commit()

    return {"title": b.title}, 200


@bp.route("/parse/url", methods=["POST"])
def parse_content_from_url():
    "Get data for a new book, or flash an error if can't parse."
    service = BookService()
    url = request.data.decode("utf-8")
    try:
        b = service.book_data_from_url(url)
    except BookImportException as e:
        abort(400, description=e.message)

    return {"title": b.title, "source": b.source_uri, "text": b.text}


@bp.route("/parse/file", methods=["POST"])
def parse_file_contents():
    "parse file"

    files_dict = request.files.to_dict()
    fte = FileTextExtraction()

    file = files_dict.get("file", None)
    text = ""
    if file:
        try:
            text = fte.get_file_content(file.filename, file.stream)
        except (BookImportException, ValueError) as e:
            abort(400, description=str(e))

    return {"text": text}


@bp.route("/<int:bookid>/pages/<int:pagenum>", methods=["GET"])
def get_page_content(bookid, pagenum):
    "get page content"
    book = _get_book_or_404(bookid)

    text, paragraphs = _load_page_content(book, pagenum)

    return {"text": text.text, "paragraphs": _paragraphs_to_dict_array(paragraphs)}


@bp.route("/<int:bookid>/pages/<int:pagenum>", methods=["POST"])
def commit_page(bookid, pagenum):
    "commit page to db"

    book = _get_book_or_404(bookid)

    text = book.text_at_page(pagenum)

    should_track = (request.get_json(silent=True) or {}).get("shouldTrack", True)
    _commit_session(book, text, should_track)

    _, paragraphs = _load_page_content(book, pagenum)
    read_service = ReadService(db.session)
    read_service._save_new_status_0_terms(paragraphs)  # pylint: disable=W0212

    return {"id": book.id}, 200


@bp.route("<int:bookid>/audio", methods=["GET"])
def get_audio(bookid):
    "Serve the audio, no caching."
    dirname = current_app.env_config.useraudiopath
    book = _get_book_or_404(bookid)
    if not book.audio_filename:
        abort(404, description="Book has no audio.")
    fname = os.path.join(dirname, book.audio_filename)
    if not os.path.isfile(fname):
        abort(404, description="Audio file not found.")
    return send_file(fname, as_attachment=True, max_age=0)


@bp.route("/<int:bookid>/stats", methods=["GET"])
def get_stats(bookid):
    "Calc stats for the book using the status distribution."
    book = _get_book_or_404(bookid)
    svc = StatsService(db.session)
    status_distribution = svc.calc_status_distribution(book)

    sum_words = sum(status_distribution.values())
    if sum_words == 0:
        return []

    status_distribution[99] = status_distribution.get(98, 0) + status_distribution.get(
        99, 0
    )
    status_distribution.pop(98, "")

    return [
        {
            "status": status,
            "wordCount": words,
            "percentage": words / sum_words * 100,
        }
        for status, words in status_distribution.items()
    ]


@bp.route("/form", methods=["GET"])
def get_new_book_form():
    return {
        "title": "",
        "text": "",
        "languageId": None,
        "importUrl": "",
        "textFile": None,
        "audioFile": None,
        "wordsPerPage": 250,
        "splitBy": "paragraphs",
        "source": "",
        "tags": [],
    }


def _find_book(bookid):
    "Find book from db."
    br = BookRepository(db.session)
    return br.find(bookid)


def _get_book_or_404(bookid):
    "Find book from db, or abort with 404."
    book = _find_book(bookid)
    if book is None:
        abort(404, description=f"No book with id {bookid}.")
    return book


def _form_data():
    """
    request.form as a dict.

    The frontend used to send JavaScript null/undefined as strings.
    """
    return {
        k: None if v in ("undefined", "null") else v for k, v in request.form.items()
    }


def _form_tags():
    """
    Tags from the form: either one "tags" field per tag, or one
    comma-separated "tags" field (the older frontend format).
    """
    tags = []
    for raw in request.form.getlist("tags"):
        if raw in ("undefined", "null"):
            continue
        tags.extend(t.strip() for t in raw.split(","))
    return [t for t in tags if t != ""]


def _int_or_400(value, name):
    "Convert to int, or abort with 400."
    try:
        return int(value)
    except (TypeError, ValueError):
        abort(400, description=f"{name} must be an integer.")
    return None  # unreachable, for pylint


def _commit_session(dbbook, text, track_page_open=False):
    "commit current page"

    if track_page_open:
        text.start_date = datetime.now()
        dbbook.current_tx_id = text.id

    db.session.add(dbbook)
    db.session.add(text)
    db.session.commit()


def _load_page_content(dbbook, pagenum):
    "get raw text and paragraphs"

    text = dbbook.text_at_page(pagenum)
    text.load_sentences()
    lang = text.book.language
    rs = RenderService(db.session)
    paragraphs = rs.get_paragraphs(text.text, lang)

    return text, paragraphs


def _get_pinned_books(ids):
    books_list = []
    if ids:
        conds = SqlConditions()
        query = f"{base_sql} WHERE books.BkID IN ({in_clause(conds, ids)})"
        result = db.session.execute(SQLText(query), conds.params).fetchall()

        for row in result:
            books_list.append(_book_row_to_dict(row))

    return books_list


def _book_row_to_dict(row):
    return {
        "id": row.BkID,
        "languageName": row.LgName,
        "languageId": row.BkLgID,
        "textDirection": "rtl" if row.LgRightToLeft == 1 else "ltr",
        "source": row.BkSourceURI or None,
        "audioName": row.BkAudioFilename or None,
        "title": row.BkTitle,
        "wordCount": row.WordCount,
        "pageCount": row.PageCount,
        "currentPage": row.PageNum,
        "tags": row.TagList.split(", ") if row.TagList else [],
        "isCompleted": row.IsCompleted == 1,
        "unknownPercent": row.UnknownPercent,
        "isArchived": row.BkArchived == 1,
        "lastRead": row.LastOpenedDate,
    }


def _paragraphs_to_dict_array(paragraphs):
    return [
        [
            [
                {
                    "id": textitem.span_id,
                    "displayText": textitem.html_display_text,
                    "languageId": getattr(textitem, "lang_id", None),
                    "paragraphId": textitem.paragraph_number,
                    "sentenceId": textitem.sentence_number,
                    "text": textitem.text,
                    "order": textitem.index,
                    "wordId": textitem.wo_id,
                    "isWord": textitem.is_word,
                    "status": textitem.wo_status,
                    "isOverlapped": textitem.is_overlapped,
                    "isSentenceStart": textitem.is_sentence_start,
                    "isSentenceEnd": textitem.is_sentence_end,
                }
                for textitem in sentence
            ]
            for sentence in paragraph
        ]
        for paragraph in paragraphs
    ]
